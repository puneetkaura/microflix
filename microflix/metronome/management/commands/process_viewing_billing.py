import time

import requests
import stripe
from django.core.management.base import BaseCommand
from django.db import OperationalError
from django.db import close_old_connections

from microflix.metronome.billing import enabled
from microflix.metronome.billing import send_receipt
from microflix.metronome.billing import send_usage
from microflix.metronome.models import PaidInvoice


class Command(BaseCommand):
    help = "Deliver sandbox usage increments and confirmed payment receipts."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **options):
        while True:
            delay = 3
            try:
                if enabled():
                    send_usage()
                    for invoice in (
                        PaidInvoice.objects.filter(emailed_at=None)
                        .select_related("account")
                        .order_by("paid_at")
                    ):
                        send_receipt(invoice)
                else:
                    delay = 30
            except (
                requests.RequestException,
                stripe.StripeError,
                OperationalError,
            ) as error:
                # Exceptions may contain credential-bearing URLs. Log only the type.
                self.stderr.write(
                    f"Billing delivery will retry ({type(error).__name__}).",
                )
                if options["once"]:
                    raise
                delay = 10
            finally:
                close_old_connections()
            if options["once"]:
                return
            time.sleep(delay)
