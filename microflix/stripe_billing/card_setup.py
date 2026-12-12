from http import HTTPStatus
from uuid import UUID
from uuid import uuid4

import stripe
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from microflix.films.models import Film
from microflix.users.models import User

from .models import ViewerCardSetup


def enrollment(viewer, email):
    setup, created = ViewerCardSetup.objects.select_for_update().get_or_create(
        viewer=viewer,
    )
    if not created and email.casefold() == settings.STRIPE_CARD_DEMO_EMAIL.casefold():
        setup.reset()


def needs_card(request):
    return request.session.get("confirm_viewing_card", False) or not (
        ViewerCardSetup.objects.filter(
            viewer=request.user, payment_method_id__startswith="pm_",
        ).exists()
    )


def viewing_threshold():
    cents = settings.METRONOME_THRESHOLD_CENTS
    return f"{cents / 100:.2f}".removesuffix(".00") if cents else ""


def setup_url(film=None, *, usage=False):
    query = {"watch": film.slug} if film else {}
    if usage:
        query["next"] = reverse("viewer_usage")
    return reverse("viewer_card_setup", query=query)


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
        viewer__billingaccount__isnull=False,
        payment_method_id="",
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


def sandbox_customer(api, viewer):
    if not viewer.stripe_test_customer_id:
        customer = api.customers.create(
            {"metadata": {"microflix_viewer": str(viewer.pk)}},
            options={"idempotency_key": f"microflix-demo-customer-{viewer.pk}"},
        )
        viewer.stripe_test_customer_id = customer.id
        viewer.save(update_fields=["stripe_test_customer_id"])
    return viewer.stripe_test_customer_id


def current_intent(api, setup):
    viewer = setup.viewer
    sandbox_customer(api, viewer)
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
        try:
            generation = UUID(request.POST.get("generation", ""))
        except ValueError:
            return JsonResponse({"error": "Refresh to start card setup."}, status=400)
        setup, _ = setups.select_for_update().get_or_create(
            viewer=request.user,
            defaults={"generation": generation},
        )
    else:
        setup = setups.filter(viewer=request.user).first()
    slug = request.GET.get("watch")
    film = Film.objects.filter(slug=slug, published=True).first() if slug else None
    destination = (
        reverse("film_detail", args=[film.slug]) if film else reverse("browse")
    )
    usage = request.GET.get("next") == reverse("viewer_usage")
    if usage:
        destination = reverse("viewer_usage")
    if request.method == "GET":
        return render(
            request,
            "pages/card_setup.html",
            {
                "setup": setup,
                "generation": setup.generation if setup else uuid4(),
                "destination": destination,
                "endpoint": setup_url(film, usage=usage),
                "public_key": settings.STRIPE_PUBLISHABLE_KEY,
                "viewing_threshold": viewing_threshold(),
            },
        )
    if request.POST.get("action") == "continue":
        if str(setup.generation) == str(generation) and setup.payment_method_id:
            request.session.pop("confirm_viewing_card", None)
            return redirect(destination)
        return redirect(setup_url(film, usage=usage))
    response = save_card(request.POST, setup, destination)
    if response.status_code == HTTPStatus.OK and ViewerCardSetup.objects.filter(
        pk=setup.pk, generation=generation, payment_method_id__startswith="pm_",
    ).exists():
        request.session.pop("confirm_viewing_card", None)
    return response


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


@never_cache
@login_required(login_url="home")
@require_http_methods(["POST"])
def stripe_portal(request):
    if settings.STRIPE_SECRET_KEY.startswith(("sk_test_", "rk_test_")):
        api = stripe.StripeClient(settings.STRIPE_SECRET_KEY).v1
        viewer = User.objects.select_for_update().get(pk=request.user.pk)
        try:
            session = api.billing_portal.sessions.create(
                {
                    "customer": sandbox_customer(api, viewer),
                    "return_url": request.build_absolute_uri(
                        reverse("viewer_profile", fragment="usage"),
                    ),
                },
            )
        except stripe.StripeError:
            pass
        else:
            return redirect(session.url)
    return render(
        request,
        "pages/usage.html",
        {
            "provider": "Stripe billing portal",
            "message": "Stripe is temporarily unavailable. Please try again.",
        },
        status=503,
    )
