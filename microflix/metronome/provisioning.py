from datetime import UTC
from datetime import datetime

import stripe
from django.conf import settings
from django.core.management.base import CommandError
from django.db import transaction

from microflix.stripe_billing.models import ViewerCardSetup

from .billing import api
from .billing import enabled
from .models import BillingAccount


def link_account(setup, account_id, contract_id):
    data = api(
        "v2/contracts/get",
        {"customer_id": account_id, "contract_id": contract_id},
    ).json()["data"]
    provider = data.get("customer_billing_provider_configuration") or {}
    config = provider.get("configuration") or {}
    threshold = data.get("spend_threshold_configuration") or {}
    gate = threshold.get("payment_gate_config") or {}
    if (
        data.get("rate_card_id") != settings.METRONOME_RATE_CARD_ID
        or config.get("stripe_customer_id") != setup.viewer.stripe_test_customer_id
        or config.get("stripe_collection_method") != "charge_automatically"
        or not settings.METRONOME_THRESHOLD_CENTS
        or not threshold.get("is_enabled")
        or threshold.get("threshold_amount") != settings.METRONOME_THRESHOLD_CENTS
        or gate.get("payment_gate_type") != "STRIPE"
        or (gate.get("stripe_config") or {}).get("payment_type") != "INVOICE"
    ):
        msg = "The contract must match the configured threshold and Stripe customer."
        raise CommandError(msg)
    gateway = stripe.StripeClient(settings.STRIPE_SECRET_KEY).v1
    method = gateway.payment_methods.retrieve(setup.payment_method_id)
    if method.livemode or method.customer != setup.viewer.stripe_test_customer_id:
        msg = "The saved test card does not belong to this customer."
        raise CommandError(msg)
    gateway.customers.update(
        method.customer,
        {"invoice_settings": {"default_payment_method": method.id}},
    )
    return BillingAccount.objects.get_or_create(
        viewer=setup.viewer,
        customer_id=account_id,
        contract_id=contract_id,
        stripe_customer_id=method.customer,
        defaults={"receipt_email": setup.verified_receipt_email},
    )


def automatic_billing():
    return (
        enabled()
        and settings.METRONOME_RATE_CARD_ID
        and settings.METRONOME_THRESHOLD_PRODUCT_ID
        and settings.METRONOME_THRESHOLD_CENTS
    )


@transaction.atomic
def provision_viewer(viewer):
    if BillingAccount.objects.filter(viewer=viewer).exists():
        return
    setup = ViewerCardSetup.objects.select_for_update().get(viewer=viewer)
    if BillingAccount.objects.filter(viewer=viewer).exists():
        return
    stripe_id = viewer.stripe_test_customer_id
    if not stripe_id or not setup.payment_method_id:
        msg = "A saved Stripe sandbox card is required."
        raise CommandError(msg)
    alias = f"microflix-{stripe_id}"
    customers = api("v1/customers", params={"ingest_alias": alias}).json()["data"]
    provider = {
        "billing_provider": "stripe",
        "delivery_method": "direct_to_billing_provider",
    }
    if customers:
        account_id = customers[0]["id"]
    else:
        account_id = api(
            "v1/customers",
            {
                "name": f"Microflix viewer {viewer.pk}",
                "ingest_aliases": [alias],
                "customer_billing_provider_configurations": [
                    {
                        **provider,
                        "configuration": {
                            "stripe_customer_id": stripe_id,
                            "stripe_collection_method": "charge_automatically",
                        },
                    },
                ],
            },
            idempotency_key=alias,
        ).json()["data"]["id"]
    contracts = api("v2/contracts/list", {"customer_id": account_id}).json()["data"]
    contract = next(
        (row for row in contracts if row.get("uniqueness_key") == alias), None,
    )
    if not contract:
        if contracts:
            msg = "This customer already has a different contract."
            raise CommandError(msg)
        contract = api(
            "v1/contracts/create",
            {
                "customer_id": account_id,
                "rate_card_id": settings.METRONOME_RATE_CARD_ID,
                "uniqueness_key": alias,
                "starting_at": datetime.now(UTC)
                .replace(minute=0, second=0, microsecond=0)
                .isoformat(),
                "billing_provider_configuration": provider,
                "spend_threshold_configuration": {
                    "commit": {
                        "product_id": settings.METRONOME_THRESHOLD_PRODUCT_ID,
                        "name": "Microflix viewing",
                    },
                    "threshold_amount": settings.METRONOME_THRESHOLD_CENTS,
                    "is_enabled": True,
                    "payment_gate_config": {
                        "payment_gate_type": "STRIPE",
                        "stripe_config": {"payment_type": "INVOICE"},
                    },
                },
            },
        ).json()["data"]
    link_account(setup, account_id, contract["id"])
