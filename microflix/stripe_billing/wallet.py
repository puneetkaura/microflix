import logging
from uuid import UUID
from uuid import uuid4

import stripe
from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.http import HttpResponseBadRequest
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from django.views.decorators.http import require_http_methods
from django.views.decorators.http import require_POST

from microflix.films.models import Film

from .checkout import reconcile
from .checkout import sandbox_client
from .checkout import start_session
from .models import TopUp
from .models import ViewingOffer

logger = logging.getLogger(__name__)

viewer_required = login_required(login_url="home", redirect_field_name=None)


class NameForm(forms.Form):
    name = forms.CharField(max_length=255, required=False)


def wallet_context(request, destination):
    top_up = None
    notice = ""
    if raw_id := request.GET.get("topup"):
        try:
            pk = UUID(raw_id)
        except ValueError:
            pk = None
        top_up = get_object_or_404(
            TopUp,
            pk=pk,
            user=request.user,
            destination=destination,
        )
        notice = top_up.status
        if notice == TopUp.Status.CANCELED:
            notice = "cancel"
        if notice == TopUp.Status.OPEN:
            notice = "cancel" if request.GET.get("back") else "pending"
    if not notice and request.GET.get("checkout") == "unavailable":
        notice = "unavailable"
    return {
        "balance": TopUp.balance(request.user),
        "offer": ViewingOffer.objects.filter(user=request.user).first(),
        "attempt_id": uuid4(),
        "destination": destination,
        "top_up": top_up,
        "notice": notice,
        "fund": request.GET.get("fund") == "1",
    }


@never_cache
@viewer_required
@require_http_methods(["GET", "POST"])
def profile(request):
    form = NameForm(
        request.POST if request.method == "POST" else None,
        initial={"name": request.user.name},
    )
    if request.method == "POST" and form.is_valid():
        request.user.name = form.cleaned_data["name"]
        request.user.save(update_fields=["name"])
        return redirect(f"{reverse('viewer_profile')}?saved=1")
    context = wallet_context(request, "viewer_profile")
    context.update(
        name_form=form,
        saved=request.GET.get("saved") == "1",
        recent=request.user.top_ups.filter(status=TopUp.Status.PAID).order_by(
            "-paid_at",
        )[:8],
        attempts=request.user.top_ups.exclude(status=TopUp.Status.PAID)[:8],
    )
    return render(request, "pages/profile.html", context)


@transaction.non_atomic_requests
@never_cache
@viewer_required
@require_POST
def checkout_start(request):
    if not settings.STRIPE_PUBLISHABLE_KEY.startswith("pk_test_"):
        return JsonResponse({"error": "Sandbox checkout is unavailable."}, status=503)
    destination = request.POST.get("destination")
    if destination not in {"film_detail", "viewer_profile"} or request.POST.get(
        "amount",
    ) not in {"500", "1000", "1500"}:
        return HttpResponseBadRequest()
    try:
        pk = UUID(request.POST.get("attempt", ""))
    except ValueError:
        return HttpResponseBadRequest()
    film = None
    if destination == "film_detail":
        film = get_object_or_404(
            Film, slug=request.POST.get("film") or "dummy-movie-1", published=True,
        )
    row, _ = TopUp.objects.get_or_create(
        pk=pk,
        defaults={
            "user": request.user,
            "amount_cents": int(request.POST["amount"]),
            "destination": destination,
            "film": film,
            "test_visa": request.POST.get("card") == "demo",
        },
    )
    if (
        row.user_id != request.user.pk
        or row.destination != destination
        or (row.film_id and row.film_id != getattr(film, "pk", None))
        or row.amount_cents != int(request.POST["amount"])
        or row.test_visa != (request.POST.get("card") == "demo")
    ):
        return HttpResponseBadRequest()
    try:
        session = start_session(request, row)
    except (stripe.StripeError, ImproperlyConfigured) as exc:
        logger.warning(
            "Sandbox Checkout unavailable: %s %s",
            type(exc).__name__,
            getattr(exc, "code", ""),
        )
        TopUp.objects.filter(
            pk=row.pk,
            session_id__isnull=True,
            status=TopUp.Status.OPEN,
        ).update(status=TopUp.Status.FAILED)
        return JsonResponse(
            {"error": "Checkout could not open. Please try again."},
            status=503,
        )
    return embedded_response(row, session)


def embedded_response(row, session):
    result = {"check": reverse("checkout_return", args=[row.pk])}
    if session.status == "open":
        if session.ui_mode != "embedded_page" or not session.client_secret:
            return JsonResponse(
                {"error": "Please reopen Add funds to start a fresh checkout."},
                status=409,
            )
        result.update(
            clientSecret=session.client_secret,
            publishableKey=settings.STRIPE_PUBLISHABLE_KEY,
            cancel=reverse("checkout_cancel", args=[row.pk]),
        )
    return JsonResponse(result)


@transaction.non_atomic_requests
@never_cache
@viewer_required
@require_POST
def checkout_cancel(request, pk):
    row = get_object_or_404(TopUp, pk=pk, user=request.user)
    if not row.session_id:
        return HttpResponseBadRequest()
    try:
        sessions = sandbox_client().v1.checkout.sessions
        current = sessions.retrieve(row.session_id)
        if current.status == "open":
            try:
                current = sessions.expire(row.session_id)
            except stripe.InvalidRequestError:
                # Confirmation or expiration can win a race with the close button.
                current = sessions.retrieve(row.session_id)
        reconcile(current.to_dict())
        if current.status == "expired":
            TopUp.objects.filter(pk=pk, status=TopUp.Status.EXPIRED).update(
                status=TopUp.Status.CANCELED,
            )
    except stripe.StripeError, ImproperlyConfigured:
        return JsonResponse(
            {"error": "Could not close checkout. Try again."},
            status=503,
        )
    return JsonResponse({"check": reverse("checkout_return", args=[pk])})


@transaction.non_atomic_requests
@never_cache
@viewer_required
@require_GET
def checkout_return(request, pk):
    row = get_object_or_404(TopUp, pk=pk, user=request.user)
    if row.session_id and row.status != TopUp.Status.PAID:
        try:
            session = sandbox_client().v1.checkout.sessions.retrieve(row.session_id)
        except stripe.StripeError, ImproperlyConfigured:
            pass  # The signed webhook can still confirm this payment.
        else:
            reconcile(session.to_dict())
            if request.GET.get("back") and session.status == "open":
                TopUp.objects.filter(pk=pk, status=TopUp.Status.OPEN).update(
                    status=TopUp.Status.CANCELED,
                )
    back = "&back=1" if request.GET.get("back") else ""
    kwargs = (
        {"slug": row.film.slug if row.film_id else "dummy-movie-1"}
        if row.destination == "film_detail"
        else None
    )
    return redirect(f"{reverse(row.destination, kwargs=kwargs)}?topup={row.pk}{back}")
