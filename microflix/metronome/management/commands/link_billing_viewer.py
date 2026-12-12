from uuid import UUID

from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from django.db import transaction

from microflix.metronome.billing import enabled
from microflix.metronome.provisioning import link_account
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
        _, created = link_account(setup, account_id, contract_id)
        self.stdout.write(
            "Demo billing activated." if created else "Demo billing already linked.",
        )
