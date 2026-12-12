from http import HTTPStatus

import stripe
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from microflix.films.models import Film

from .models import ViewerCardSetup


def enrollment(viewer, email):
    if email.casefold() == settings.STRIPE_CARD_DEMO_EMAIL.casefold():
        ViewerCardSetup.objects.get_or_create(viewer=viewer)


def needs_card(viewer):
    return ViewerCardSetup.objects.filter(viewer=viewer, payment_method_id="").exists()


def setup_url(film=None):
    return reverse("viewer_card_setup", query={"watch": film.slug} if film else None)


def accept_card(intent):
    """Only the current rehearsal's verified test intent can unlock this viewer."""
    if intent.get("livemode") is not False or intent.get("status") != "succeeded":
        return False
    if not intent.get("payment_method") or not intent.get("customer"):
        return False
    current = ViewerCardSetup.objects.filter(
        setup_intent_id=intent["id"],
        viewer__stripe_test_customer_id=intent["customer"],
    )
    if current.filter(
        viewer__billingaccount__isnull=False, payment_method_id="",
    ).exists():
        if not settings.STRIPE_SECRET_KEY.startswith(("sk_test_", "rk_test_")):
            return False
        gateway = stripe.StripeClient(settings.STRIPE_SECRET_KEY).v1
        gateway.customers.update(
            intent["customer"],
            {"invoice_settings": {"default_payment_method": intent["payment_method"]}},
            options={"idempotency_key": f"microflix-default-{intent['id']}"},
        )
    return bool(current.update(payment_method_id=intent["payment_method"]))


def current_intent(api, setup):
    viewer = setup.viewer
    if not viewer.stripe_test_customer_id:
        customer = api.customers.create(
            {"metadata": {"microflix_viewer": str(viewer.pk)}},
            options={"idempotency_key": f"microflix-demo-customer-{viewer.pk}"},
        )
        viewer.stripe_test_customer_id = customer.id
        viewer.save(update_fields=["stripe_test_customer_id"])
    if setup.setup_intent_id:
        return api.setup_intents.retrieve(setup.setup_intent_id)
    intent = api.setup_intents.create(
        {
            "customer": viewer.stripe_test_customer_id,
            "usage": "off_session",
            "allowed_payment_method_types": ["card"],
            "metadata": {"microflix_rehearsal": str(setup.generation)},
        },
        options={"idempotency_key": f"microflix-setup-{setup.generation}"},
    )
    setup.setup_intent_id = intent.id
    setup.save(update_fields=["setup_intent_id"])
    return intent


@never_cache
@login_required(login_url="home", redirect_field_name=None)
@require_http_methods(["GET", "POST"])
def card_setup(request):
    setups = ViewerCardSetup.objects.select_related("viewer")
    if request.method == "POST":
        setups = setups.select_for_update()
    setup = get_object_or_404(setups, viewer=request.user)
    slug = request.GET.get("watch")
    film = Film.objects.filter(slug=slug, published=True).first() if slug else None
    destination = (
        reverse("film_detail", args=[film.slug]) if film else reverse("browse")
    )
    if request.method == "GET":
        return render(
            request,
            "pages/card_setup.html",
            {
                "setup": setup,
                "destination": destination,
                "endpoint": setup_url(film),
                "public_key": settings.STRIPE_PUBLISHABLE_KEY,
            },
        )
    return save_card(request.POST, setup, destination)


def save_card(fields, setup, destination):
    if fields.get("generation") != str(setup.generation):
        return JsonResponse(
            {"error": "This rehearsal was reset. Refresh to start again."},
            status=409,
        )
    if setup.payment_method_id:
        return JsonResponse({"next": destination})
    if not settings.STRIPE_SECRET_KEY.startswith(("sk_test_", "rk_test_")):
        return JsonResponse({"error": "Stripe test mode is unavailable."}, status=503)
    action = fields.get("action")
    if action not in {"start", "test_visa", "finish"}:
        return JsonResponse({"error": "Choose a card setup option."}, status=400)
    try:
        return confirm_card(action, setup, destination)
    except stripe.StripeError:
        return JsonResponse(
            {"error": "Stripe couldn't save the test card. Try again."},
            status=HTTPStatus.BAD_GATEWAY,
        )


def confirm_card(action, setup, destination):
    api = stripe.StripeClient(settings.STRIPE_SECRET_KEY).v1
    intent = current_intent(api, setup)
    if action == "test_visa" and intent.status == "requires_payment_method":
        intent = api.setup_intents.confirm(
            intent.id,
            {"payment_method": "pm_card_visa"},
            options={"idempotency_key": f"microflix-visa-{setup.generation}"},
        )
    if accept_card(intent.to_dict()):
        return JsonResponse({"next": destination})
    if action == "start":
        return JsonResponse({"client_secret": intent.client_secret})
    return JsonResponse(
        {"error": "Card setup is incomplete. Check your details and try again."},
        status=409,
    )
