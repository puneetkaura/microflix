from uuid import UUID

import stripe
from django.conf import settings
from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from django.db import transaction

from microflix.metronome.billing import DEMO_THRESHOLD_CENTS
from microflix.metronome.billing import api
from microflix.metronome.billing import enabled
from microflix.metronome.models import BillingAccount
from microflix.stripe_billing.models import ViewerCardSetup


class Command(BaseCommand):
    help = "Link a viewer and saved test card to their Metronome sandbox contract."

    def add_arguments(self, parser):
        parser.add_argument("--viewer-id", type=int, required=True)
        parser.add_argument("--customer-id", type=UUID, required=True)
        parser.add_argument("--contract-id", type=UUID, required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        if not enabled():
            msg = "Configure the sandbox Metronome token and Stripe test key."
            raise CommandError(msg)
        setup = (
            ViewerCardSetup.objects.select_for_update()
            .select_related("viewer")
            .filter(viewer_id=options["viewer_id"])
            .first()
        )
        if not setup or not setup.payment_method_id:
            msg = "This demo viewer must save a sandbox card first."
            raise CommandError(msg)
        account_id = str(options["customer_id"])
        contract_id = str(options["contract_id"])
        data = api(
            "v2/contracts/get", {"customer_id": account_id, "contract_id": contract_id},
        ).json()["data"]
        provider = data.get("customer_billing_provider_configuration") or {}
        config = provider.get("configuration") or {}
        threshold = data.get("spend_threshold_configuration") or {}
        gate = threshold.get("payment_gate_config") or {}
        if (
            config.get("stripe_customer_id") != setup.viewer.stripe_test_customer_id
            or config.get("stripe_collection_method") != "charge_automatically"
            or not threshold.get("is_enabled")
            or threshold.get("threshold_amount") != DEMO_THRESHOLD_CENTS
            or gate.get("payment_gate_type") != "STRIPE"
            or (gate.get("stripe_config") or {}).get("payment_type") != "INVOICE"
        ):
            msg = "Link this Stripe customer to automatic 50-cent threshold invoices."
            raise CommandError(msg)
        # An operator selects the account after verifying the demo participant.
        # The shared sign-in code alone can never select another user's billing data.
        gateway = stripe.StripeClient(settings.STRIPE_SECRET_KEY).v1
        method = gateway.payment_methods.retrieve(setup.payment_method_id)
        if method.livemode or method.customer != setup.viewer.stripe_test_customer_id:
            msg = "The saved test card does not belong to this customer."
            raise CommandError(msg)
        gateway.customers.update(
            method.customer,
            {"invoice_settings": {"default_payment_method": method.id}},
        )
        _, created = BillingAccount.objects.get_or_create(
            viewer=setup.viewer,
            customer_id=account_id,
            contract_id=contract_id,
            stripe_customer_id=method.customer,
            defaults={"receipt_email": settings.STRIPE_CARD_DEMO_EMAIL},
        )
        self.stdout.write(
            "Demo billing activated." if created else "Demo billing already linked.",
        )
