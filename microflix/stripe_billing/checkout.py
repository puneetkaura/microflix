"""Sandbox Checkout creation and idempotent reconciliation in USD cents."""

from uuid import UUID

import stripe
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.utils import timezone

from microflix.users.models import User

from .models import TopUp
from .models import ViewingOffer


def sandbox_client():
    if not settings.STRIPE_SECRET_KEY.startswith(("sk_test_", "rk_test_")):
        message = "Stripe sandbox access is unavailable."
        raise ImproperlyConfigured(message)
    return stripe.StripeClient(settings.STRIPE_SECRET_KEY, max_network_retries=1)


def customer_for(client, user):
    if user.stripe_test_customer_id:
        return user.stripe_test_customer_id
    customer = client.v1.customers.create(
        {
            "metadata": {"microflix_viewer": str(user.pk)},
            "email": f"viewer+{user.pk}@example.com",
        },
        options={"idempotency_key": f"microflix:viewer:{user.pk}"},
    )
    User.objects.filter(pk=user.pk).update(stripe_test_customer_id=customer.id)
    user.stripe_test_customer_id = customer.id
    return customer.id


def prepare_test_visa(client, customer_id):
    cards = client.v1.payment_methods.list({"customer": customer_id, "type": "card"})
    if any(
        card.card.last4 == "4242" and card.allow_redisplay == "always"
        for card in cards.data
    ):
        return
    method = client.v1.payment_methods.create(
        {
            "type": "card",
            "card": {"token": "tok_visa"},
            "allow_redisplay": "always",
            "billing_details": {
                "name": "Microflix Demo",
                "email": "viewer@example.com",
                "address": {
                    "country": "US",
                    "postal_code": "10001",
                    "line1": "10 Demo Street",
                    "city": "New York",
                    "state": "NY",
                },
            },
        },
        options={"idempotency_key": f"microflix:test-visa:{customer_id}"},
    )
    client.v1.payment_methods.attach(
        method.id,
        {"customer": customer_id},
        options={"idempotency_key": f"microflix:attach:{customer_id}"},
    )


def start_session(request, top_up):
    client = sandbox_client()
    if top_up.session_id:
        return client.v1.checkout.sessions.retrieve(top_up.session_id)
    customer = customer_for(client, request.user)
    if top_up.test_visa:
        prepare_test_visa(client, customer)
    reference = str(top_up.pk)
    metadata = {"microflix_top_up": reference, "microflix_viewer": str(top_up.user_id)}
    session = client.v1.checkout.sessions.create(
        {
            "mode": "payment",
            "customer": customer,
            "client_reference_id": reference,
            "integration_identifier": "microflix_topup_vqmrxtsa",
            "adaptive_pricing": {"enabled": False},
            "line_items": [
                {
                    "quantity": 1,
                    "price_data": {
                        "currency": "usd",
                        "unit_amount": top_up.amount_cents,
                        "product_data": {"name": "Microflix balance top-up"},
                    },
                },
            ],
            "metadata": metadata,
            "payment_intent_data": {"metadata": metadata},
            "ui_mode": "embedded_page",
            "redirect_on_completion": "never",
        },
        options={"idempotency_key": f"microflix:checkout:{reference}"},
    )
    TopUp.objects.filter(pk=top_up.pk, session_id__isnull=True).update(
        session_id=session.id,
    )
    return session


@transaction.atomic
def reconcile(session, event_type=""):
    if (
        session.get("livemode") is not False
        or session.get("object") != "checkout.session"
    ):
        return
    metadata = session.get("metadata") or {}
    try:
        reference = UUID(metadata.get("microflix_top_up", ""))
    except ValueError, TypeError, AttributeError:
        return
    row = TopUp.objects.select_for_update().filter(pk=reference).first()
    if not row or row.status == TopUp.Status.PAID:
        return
    if not (
        session.get("mode") == "payment"
        and session.get("currency") == "usd"
        and session.get("amount_total") == row.amount_cents
        and session.get("client_reference_id") == str(row.pk)
        and metadata.get("microflix_viewer") == str(row.user_id)
        and session.get("customer") == row.user.stripe_test_customer_id
        and session.get("id")
        and row.session_id in (None, session["id"])
    ):
        return
    row.session_id = session["id"]
    row.payment_intent_id = session.get("payment_intent") or ""
    if session.get("payment_status") == "paid" and session.get("status") == "complete":
        row.status = TopUp.Status.PAID
        row.paid_at = timezone.now()
    elif event_type == "checkout.session.async_payment_failed":
        row.status = TopUp.Status.FAILED
    elif session.get("status") == "expired" and row.status in (
        TopUp.Status.OPEN,
        TopUp.Status.PENDING,
    ):
        row.status = TopUp.Status.EXPIRED
    elif session.get("status") == "complete" and row.status == TopUp.Status.OPEN:
        row.status = TopUp.Status.PENDING
    row.save()
    if (
        row.status == TopUp.Status.PAID
        and row.amount_cents >= ViewingOffer.MIN_TOP_UP_CENTS
    ):
        ViewingOffer.objects.get_or_create(
            user_id=row.user_id, defaults={"top_up": row},
        )


def record_decline(intent):
    """A card can fail and then succeed in the same Checkout Session."""
    metadata = intent.get("metadata") or {}
    try:
        pk = UUID(metadata.get("microflix_top_up", ""))
    except TypeError, ValueError, AttributeError:
        return
    if intent.get("livemode") is not False or intent.get("currency") != "usd":
        return
    TopUp.objects.filter(
        pk=pk,
        amount_cents=intent.get("amount"),
        user__stripe_test_customer_id=intent.get("customer"),
        user_id=metadata.get("microflix_viewer"),
        status__in=(TopUp.Status.OPEN, TopUp.Status.PENDING),
    ).update(status=TopUp.Status.FAILED, payment_intent_id=intent["id"])
