"""The Microflix demo entrance and signed-in directory."""

from datetime import timedelta
from secrets import token_hex
from smtplib import SMTPException
from uuid import UUID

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
from django.db.models import Max
from django.db.models import Q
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

from microflix.films.models import STAR_SCORES
from microflix.films.models import Film
from microflix.films.models import FilmRating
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
    receipt = None
    if request.user.is_authenticated and request.GET.get("receipt"):
        try:
            receipt_id = UUID(request.GET["receipt"])
        except ValueError:
            return HttpResponseNotFound()
        receipt = get_object_or_404(
            ViewingSession.objects.select_related("film"),
            pk=receipt_id,
            offer__user=request.user,
        )
    films = (
        Film.rated_films()
        .prefetch_related("categories")
        .order_by("-is_trending", "-pk")
    )
    if request.user.is_authenticated:
        films = films.annotate(
            viewer_score=Max("ratings__score", filter=Q(ratings__viewer=request.user)),
        )
    return render(
        request,
        "pages/browse.html",
        {
            "films": films,
            "star_scores": STAR_SCORES,
            "receipt": receipt,
            "offer": ViewingOffer.objects.filter(user=request.user).first()
            if request.user.is_authenticated
            else None,
            "selected": _selected_film(request.GET.get("play")),
            "balance": TopUp.balance(request.user)
            if request.user.is_authenticated
            else None,
        },
    )


@never_cache
@require_http_methods(["GET"])
def browse_ratings(request):
    films = Film.rated_films().only("slug", "base_rating").order_by()
    return JsonResponse({f.slug: str(f.rating) for f in films})


@never_cache
@login_required(login_url="home", redirect_field_name=None)
@require_POST
@transaction.atomic
def rate_film(request, slug):
    try:
        score = forms.DecimalField(max_digits=2, decimal_places=1).clean(
            request.POST.get("score"),
        )
    except forms.ValidationError:
        score = None
    if score not in STAR_SCORES:
        return JsonResponse(
            {"error": "Choose a half or whole star between ½ and 5."},
            status=400,
        )
    film = get_object_or_404(
        Film.objects.select_for_update(),
        slug=slug,
        published=True,
    )
    FilmRating.objects.update_or_create(
        film=film,
        viewer=request.user,
        defaults={"score": score},
    )
    if request.headers.get("Accept") == "application/json":
        return JsonResponse({"rating": str(Film.rated_films().get(pk=film.pk).rating)})
    return redirect("browse")


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def film_detail(request, slug):
    film = get_object_or_404(Film, published=True, slug=slug)
    if not request.user.is_authenticated:
        return redirect(reverse("home", query={"watch": film.slug}))
    context = wallet_context(request, "film_detail")
    offer = context["offer"]
    context["start_player"] = not (context["notice"] or context["fund"]) and (
        request.method == "POST"
        or (offer and offer.remaining_ms and not offer.paid_playback)
    )
    if context["start_player"] and request.method == "POST":
        ticket = _playback_ticket(film, offer, context["balance"])
        if "url" in ticket:
            context["initial_ticket"] = ticket
        else:
            context["start_player"] = False
            context["fund"] = ticket.get("top_up", False)
            context["player_error"] = ticket.get("message", "")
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
    payload = _playback_ticket(film, offer, TopUp.balance(request.user) if offer else 0)
    if "url" in payload:
        return JsonResponse(payload)
    if payload.get("top_up"):
        return JsonResponse(payload, status=402)
    if payload.get("exhausted"):
        return JsonResponse({"exhausted": True}, status=403)
    return JsonResponse(payload, status=503)


def _playback_ticket(film, offer, dollars):
    if not offer:
        return {"top_up": True}
    balance = int(dollars * 100)
    session = ViewingSession(
        offer=offer,
        film=film,
        rate_cents=film.cents_per_second,
        balance_after_cents=balance,
    )
    if not session.available_ms(balance):
        return (
            {"top_up": True}
            if offer.paid_playback
            else {
                "exhausted": True,
                "message": "Your viewing time is used.",
            }
        )
    url = player_url(
        playback_id=film.playback_id,
        duration_seconds=film.duration_seconds,
        autoplay=True,
    )
    if not url:
        return {"message": "The player is unavailable. Try again shortly."}
    session.save()
    return {
        "url": url,
        "usage": reverse("viewing_usage", args=[session.pk]),
        "remaining": session.available_ms(balance),
        "free_ms": offer.remaining_ms,
        "receipt": reverse("browse", query={"receipt": session.pk}),
        "session": str(session.pk),
    }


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

    result = _settle_usage(request.user, pk, watched)
    return JsonResponse(result) if result is not None else HttpResponseNotFound()


def _settle_usage(user, pk, watched):
    offer = ViewingOffer.objects.select_for_update().filter(user=user).first()
    session = ViewingSession.objects.filter(pk=pk, offer=offer).first()
    if not session:
        return None
    elapsed = int((timezone.now() - session.started_at).total_seconds() * 1000)
    # The player sends cumulative milliseconds so a retry never counts twice.
    session.offer = offer
    balance = int(TopUp.balance(user) * 100)
    delta = min(
        session.available_ms(balance),
        max(0, min(elapsed, watched) - session.counted_ms),
    )
    if delta:
        balance = session.record(delta, balance)
    return {
        "remaining": session.available_ms(balance),
        "counted": session.counted_ms,
        "free_ms": offer.remaining_ms,
        "charge_cents": session.charged_cents,
        "balance_cents": balance,
    }


@never_cache
@require_POST
@transaction.atomic
def sign_out(request):
    if request.user.is_authenticated and request.POST.get("viewing_session"):
        try:
            pk = UUID(request.POST["viewing_session"])
            watched = int(request.POST.get("watched", ""))
        except ValueError:
            pass
        else:
            if watched >= 0:
                _settle_usage(request.user, pk, watched)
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
