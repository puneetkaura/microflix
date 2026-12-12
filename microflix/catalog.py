"""The Microflix demo entrance and signed-in directory."""

from datetime import timedelta
from secrets import token_hex
from smtplib import SMTPException

from allauth.core import ratelimit
from anymail.exceptions import AnymailError
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth import login
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from django.core.mail import send_mail
from django.db import transaction
from django.http import HttpResponseNotFound
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from django.views.decorators.http import require_POST

from microflix.films.models import Film
from microflix.playback import player_url
from microflix.stripe_billing.models import TopUp
from microflix.stripe_billing.models import ViewingOffer
from microflix.stripe_billing.models import ViewingSession
from microflix.stripe_billing.wallet import wallet_context
from microflix.users.models import ViewerLoginChallenge

DEMO_CODE = "1234"
CODE_LIFETIME = 600
MAX_ATTEMPTS = 5


def _selected_film(slug):
    if slug == "1":  # Preserve previously shared sign-in and browse links.
        slug = "dummy-movie-1"
    return Film.objects.filter(published=True, slug=slug).first() if slug else None


def _digest(challenge, code):
    return salted_hmac(
        "microflix.viewer-code",
        f"{challenge.pk}:{code}",
        algorithm="sha256",
    ).hexdigest()


def _send_code(request, email, previous):
    try:
        email = forms.EmailField(max_length=254).clean(email).lower()
    except forms.ValidationError:
        return "Enter an email address like you@example.com."
    if not ratelimit.consume(request, action="request_login_code", key=email):
        return "Please wait a minute before requesting another code."

    challenge = ViewerLoginChallenge(
        email=email,
        expires_at=timezone.now() + timedelta(seconds=CODE_LIFETIME),
    )
    challenge.code_digest = _digest(challenge, DEMO_CODE)
    try:
        send_mail(
            "Your Microflix sign-in code",
            render_to_string("account/email/viewer_code.txt", {"code": DEMO_CODE}),
            None,
            [email],
        )
    except AnymailError, SMTPException, OSError:
        return "We couldn't send the email. Check the address and try again."

    ViewerLoginChallenge.objects.filter(expires_at__lte=timezone.now()).delete()
    if previous:
        previous.delete()
    challenge.save()
    request.session["viewer_challenge"] = str(challenge.pk)
    return ""


def _verify(request, challenge):
    if timezone.now() >= challenge.expires_at:
        challenge.delete()
        return "Your code expired. Request a new one for the sequel."

    submitted_digest = _digest(challenge, request.POST.get("code", ""))
    if not constant_time_compare(challenge.code_digest, submitted_digest):
        challenge.attempts += 1
        if challenge.attempts >= MAX_ATTEMPTS:
            challenge.delete()
            return "Too many takes. Enter your email to get a fresh code."
        challenge.save(update_fields=["attempts"])
        return "That code is incorrect. Check the four digits and give it another take."

    # A shared demo code cannot establish email ownership. Scope the demo user
    # to this browser and leave its account email empty.
    device = request.session.setdefault("viewer_device", token_hex(24))
    identity = salted_hmac("microflix.demo", f"{device}/{challenge.email}").hexdigest()
    viewer, _ = get_user_model().objects.get_or_create(
        username=f"demo-{identity}",
        defaults={"password": make_password(None)},
    )
    if (
        viewer.is_staff
        or viewer.is_superuser
        or not viewer.is_active
        or viewer.has_usable_password()
    ):
        challenge.delete()
        return "This demo sign-in is unavailable."

    challenge.delete()
    request.session.pop("viewer_challenge", None)
    login(request, viewer, backend="django.contrib.auth.backends.ModelBackend")
    return ""


def _pending_challenge(request):
    pending_id = request.session.get("viewer_challenge")
    if not pending_id:
        return None
    challenges = ViewerLoginChallenge.objects
    if request.method == "POST":
        # ATOMIC_REQUESTS holds this lock through consumption or resend.
        challenges = challenges.select_for_update()
    return challenges.filter(pk=pending_id).first()


def _after_login(user, watch):
    if watch:
        return redirect("film_detail", slug=watch.slug)
    if ViewingOffer.objects.filter(user=user).exists():
        return redirect("browse")
    return redirect("viewer_profile")


@never_cache
@require_http_methods(["GET", "POST"])
def home(request):
    watch = _selected_film(request.GET.get("watch"))
    home_url = reverse("home", query={"watch": watch.slug} if watch else None)
    if request.user.is_authenticated:
        return redirect("film_detail", slug=watch.slug) if watch else redirect("browse")

    challenge = _pending_challenge(request)
    email = challenge.email if challenge else ""
    error = ""
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "change":
            if challenge:
                challenge.delete()
            request.session.pop("viewer_challenge", None)
            return redirect(home_url)
        if action == "verify" and challenge:
            error = _verify(request, challenge)
            if not error:
                return _after_login(request.user, watch)
        elif action == "send":
            email = challenge.email if challenge else request.POST.get("email", "")
            error = _send_code(request, email, challenge)
            if not error:
                return redirect(home_url)
        else:
            error = "Enter your email to request a code."

    return render(
        request,
        "pages/home.html",
        {
            "watch": watch,
            "home_url": home_url,
            "pending": bool(challenge and challenge.pk),
            "email": email,
            "error": error,
        },
    )


@never_cache
def browse(request):
    return render(
        request,
        "pages/browse.html",
        {
            "films": Film.objects.filter(published=True),
            "selected": _selected_film(request.GET.get("play")),
            "balance": TopUp.balance(request.user)
            if request.user.is_authenticated
            else None,
        },
    )


@never_cache
def film_detail(request, slug):
    film = get_object_or_404(Film, published=True, slug=slug)
    if not request.user.is_authenticated:
        return redirect(reverse("home", query={"watch": film.slug}))
    context = wallet_context(request, "film_detail")
    return render(
        request,
        "pages/film_detail.html",
        {"film": film, **context},
    )


@never_cache
@login_required(login_url="home", redirect_field_name=None)
@require_POST
def playback(request, slug):
    film = get_object_or_404(Film, published=True, slug=slug)
    offer = ViewingOffer.objects.filter(user=request.user).first()
    if not offer:
        return JsonResponse({"top_up": True}, status=402)
    if not offer.remaining_ms:
        return JsonResponse({"exhausted": True}, status=403)
    url = player_url(
        playback_id=film.playback_id,
        duration_seconds=film.duration_seconds,
        autoplay=True,
    )
    if not url:
        return JsonResponse(
            {"message": "The player is unavailable. Try again shortly."},
            status=503,
        )
    session = ViewingSession.objects.create(offer=offer, film=film)
    return JsonResponse(
        {
            "url": url,
            "usage": reverse("viewing_usage", args=[session.pk]),
            "remaining": offer.remaining_ms,
        },
    )


@never_cache
@login_required(login_url="home", redirect_field_name=None)
@require_POST
@transaction.atomic
def viewing_usage(request, pk):
    try:
        watched = int(request.POST.get("watched", ""))
    except ValueError:
        return JsonResponse({"error": "Invalid viewing time."}, status=400)
    if watched < 0:
        return JsonResponse({"error": "Invalid viewing time."}, status=400)

    offer = ViewingOffer.objects.select_for_update().filter(user=request.user).first()
    session = ViewingSession.objects.filter(pk=pk, offer=offer).first()
    if not session:
        return HttpResponseNotFound()
    elapsed = int((timezone.now() - session.started_at).total_seconds() * 1000)
    # The player sends cumulative milliseconds so a retry never counts twice.
    delta = min(offer.remaining_ms, max(0, min(elapsed, watched) - session.counted_ms))
    if delta:
        session.counted_ms += delta
        session.save(update_fields=["counted_ms"])
        offer.remaining_ms -= delta
        offer.save(update_fields=["remaining_ms"])
    return JsonResponse(
        {"remaining": offer.remaining_ms, "counted": session.counted_ms},
    )


@never_cache
@require_POST
def sign_out(request):
    device = request.session.get("viewer_device")
    logout(request)
    if device:
        request.session["viewer_device"] = device
    return redirect("home")


@transaction.non_atomic_requests
def manifest(request):
    return render(
        request,
        "manifest.webmanifest",
        content_type="application/manifest+json",
    )


@never_cache
@require_http_methods(["GET", "HEAD"])
def architecture(request):
    user = request.user
    if not (
        user.is_active and user.is_superuser and user.get_username() == "microflix"
    ):
        return HttpResponseNotFound()
    response = render(request, "pages/architecture.html")
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response
