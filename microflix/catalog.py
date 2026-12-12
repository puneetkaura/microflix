"""The Microflix demo entrance and signed-in directory."""

from datetime import timedelta
from http import HTTPStatus
from secrets import token_hex
from smtplib import SMTPException
from uuid import UUID

import requests
import stripe
from allauth.core import ratelimit
from anymail.exceptions import AnymailError
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth import login
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from django.core.management.base import CommandError
from django.core.signing import BadSignature
from django.core.signing import TimestampSigner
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
from microflix.metronome.billing import DEMO_RATE_CENTS
from microflix.metronome.billing import record_increment
from microflix.metronome.provisioning import automatic_billing
from microflix.metronome.provisioning import provision_viewer
from microflix.playback import playback_media
from microflix.stripe_billing.card_setup import enrollment
from microflix.stripe_billing.card_setup import needs_card
from microflix.stripe_billing.card_setup import setup_url
from microflix.stripe_billing.models import ViewerCardSetup
from microflix.stripe_billing.models import ViewingSession
from microflix.transactional_email import sign_in_code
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


def _viewer_name(device, email):
    identity = salted_hmac("microflix.demo", f"{device}/{email}").hexdigest()
    return f"demo-{identity}"


def _receipt_signer():
    return TimestampSigner(salt="microflix.receipt-inbox")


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
    device = request.session.setdefault("viewer_device", token_hex(24))
    token = _receipt_signer().sign(_viewer_name(device, email))
    confirm_path = reverse("confirm_receipt_email", args=[token])
    try:
        sign_in_code(
            recipient=email,
            code=DEMO_CODE,
            receipt_url="https://microflix.site" + confirm_path,
            lifetime_minutes=CODE_LIFETIME // 60,
        ).send()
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
    username = _viewer_name(device, challenge.email)
    viewer, _ = get_user_model().objects.get_or_create(
        username=username,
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

    enrollment(viewer, challenge.email)
    request.session["viewer_receipt_address"] = challenge.email
    if request.session.pop("confirmed_receipt_for", None) == username:
        ViewerCardSetup.objects.filter(viewer=viewer).update(
            verified_receipt_email=challenge.email,
        )
    request.session["confirm_viewing_card"] = True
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


@never_cache
@require_http_methods(["GET", "POST"])
def confirm_receipt_email(request, token):
    try:
        username = _receipt_signer().unsign(token, max_age=CODE_LIFETIME)
    except BadSignature:
        username = ""
    device = request.session.get("viewer_device")
    if request.user.is_authenticated:
        email = request.session.get("viewer_receipt_address", "")
        valid = device and request.user.username == username
    else:
        challenge = _pending_challenge(request)
        email = (
            challenge.email
            if challenge and challenge.expires_at > timezone.now()
            else ""
        )
        valid = device and bool(email)
    valid = valid and _viewer_name(device, email) == username
    done = False
    if valid and request.method == "POST":
        if request.user.is_authenticated:
            ViewerCardSetup.objects.filter(viewer=request.user).update(
                verified_receipt_email=email,
            )
            done = True
        else:
            request.session["confirmed_receipt_for"] = username
            return redirect("home")
    response = render(
        request, "pages/confirm_receipt_email.html",
        {"email": email if valid else "", "done": done},
        status=200 if valid else 400,
    )
    response["Referrer-Policy"] = "no-referrer"
    return response


def after_login(request, watch, *, usage):
    if needs_card(request):
        return redirect(setup_url(watch, usage=usage))
    if usage:
        return redirect("viewer_usage")
    return redirect("film_detail", slug=watch.slug) if watch else redirect("browse")


@never_cache
@require_http_methods(["GET", "POST"])
def home(request):
    watch = _selected_film(request.GET.get("watch"))
    usage = request.GET.get("next") == reverse("viewer_usage")
    query = {"next": reverse("viewer_usage")} if usage else {}
    if watch:
        query["watch"] = watch.slug
    home_url = reverse("home", query=query)
    if request.user.is_authenticated:
        return after_login(request, watch, usage=usage)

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
                return after_login(request, watch, usage=usage)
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
    if request.user.is_authenticated and request.GET.get("receipt"):
        try:
            receipt_id = UUID(request.GET["receipt"])
        except ValueError:
            return HttpResponseNotFound()
        receipt = get_object_or_404(
            ViewingSession.objects.select_related("film"),
            pk=receipt_id,
            viewer=request.user,
        )
        if receipt.film_id:
            return redirect(
                reverse(
                    "film_detail",
                    args=[receipt.film.slug],
                    query={"receipt": receipt.pk},
                ),
            )
    if request.user.is_authenticated and needs_card(request):
        return redirect(setup_url(_selected_film(request.GET.get("play"))))
    films = (
        Film.rated_films()
        .prefetch_related("categories")
        .order_by("-is_trending", "-pk")
    )
    if request.user.is_authenticated:
        films = films.annotate(
            viewer_score=Max("ratings__score", filter=Q(ratings__viewer=request.user)),
        )
    genre = request.GET.get("genre")
    active_genre = genre if genre in Film.Genre.values else ""
    return render(
        request,
        "pages/browse.html",
        {
            "films": films,
            "star_scores": STAR_SCORES,
            "genres": Film.Genre.choices,
            "active_genre": active_genre,
            "genre_has_films": any(
                not active_genre or film.genre == active_genre for film in films
            ),
            "selected": _selected_film(request.GET.get("play")),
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
    if not request.GET.get("receipt") and needs_card(request):
        return redirect(setup_url(film))
    context = {"film": film}
    if receipt_id := request.GET.get("receipt"):
        try:
            receipt_id = UUID(receipt_id)
        except ValueError:
            return HttpResponseNotFound()
        context["receipt"] = get_object_or_404(
            ViewingSession,
            pk=receipt_id,
            viewer=request.user,
            film=film,
        )
    context["start_player"] = request.method == "POST" and "receipt" not in context
    if context["start_player"]:
        payload, status = _playback_ticket(film, request.user)
        if status == HTTPStatus.OK:
            context["initial_ticket"] = payload
        else:
            context.update(start_player=False, player_error=payload["message"])
    return render(
        request,
        "pages/film_detail.html",
        context,
    )


@never_cache
@login_required(login_url="home", redirect_field_name=None)
@require_POST
def playback(request, slug):
    film = get_object_or_404(Film, published=True, slug=slug)
    if needs_card(request):
        return redirect(setup_url(film))
    payload, status = _playback_ticket(film, request.user)
    return JsonResponse(payload, status=status)


def _playback_ticket(film, viewer):
    media = playback_media(
        playback_id=film.playback_id,
        duration_seconds=film.duration_seconds,
    )
    if not media:
        return {"message": "The player is unavailable. Try again shortly."}, 503
    if (
        film.slug == "solar-flare"
        and film.cents_per_second == DEMO_RATE_CENTS
        and automatic_billing()
    ):
        try:
            provision_viewer(viewer)
        except (requests.RequestException, stripe.StripeError, CommandError):
            return {"message": "Billing could not start. Try playing again."}, 503
    session = ViewingSession.objects.create(
        viewer=viewer,
        film=film,
        rate_cents=film.cents_per_second,
    )
    return (
        {
            "media": media,
            "usage": reverse("viewing_usage", args=[session.pk]),
            "receipt": reverse(
                "film_detail",
                args=[film.slug],
                query={"receipt": session.pk},
            ),
            "session": str(session.pk),
        },
        200,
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

    result = _settle_usage(
        request.user,
        pk,
        watched,
        receipt=request.POST.get("finish") == "1",
    )
    return JsonResponse(result) if result is not None else HttpResponseNotFound()


def _settle_usage(user, pk, watched, *, receipt=False):
    session = (
        ViewingSession.objects.select_for_update().filter(pk=pk, viewer=user).first()
    )
    if session is None:
        return None
    elapsed = int((timezone.now() - session.started_at).total_seconds() * 1000)
    delta = min(elapsed, watched) - session.counted_ms
    if delta > 0:
        previous = session.billed_seconds
        session.record(delta)
        record_increment(session, previous)
    result = {"counted": session.counted_ms, "usage_cents": session.usage_cents}
    if receipt:
        result["receipt_html"] = render_to_string(
            "pages/watch_receipt.html",
            {"receipt": session},
        )
    return result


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
