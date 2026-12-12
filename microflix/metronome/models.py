import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models

from microflix.webhooks import WebhookReceipt


class WebhookEvent(WebhookReceipt):
    pass


class BillingAccount(models.Model):
    """A staff-provisioned viewer in the dedicated Stripe/Metronome demo sandbox."""

    viewer = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    customer_id = models.UUIDField(unique=True)
    contract_id = models.UUIDField(unique=True)
    stripe_customer_id = models.CharField(max_length=255, unique=True)
    receipt_email = models.EmailField()
    activated_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Sandbox billing for viewer {self.viewer_id}"


class UsageIncrement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(BillingAccount, on_delete=models.PROTECT)
    session = models.ForeignKey(
        "stripe_billing.ViewingSession", on_delete=models.PROTECT,
    )
    first_second = models.PositiveIntegerField()
    seconds = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    accepted_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["session", "first_second"], name="unique_viewing_increment",
            ),
        ]


    def __str__(self):
        return f"{self.session_id} from second {self.first_second}"


class PaidInvoice(models.Model):
    id = models.CharField(max_length=255, primary_key=True)
    account = models.ForeignKey(BillingAccount, on_delete=models.PROTECT)
    metronome_id = models.UUIDField(unique=True)
    number = models.CharField(max_length=255)
    paid_cents = models.PositiveIntegerField()
    paid_at = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True)
    hosted_url = models.URLField(max_length=2048, blank=True)
    send_started_at = models.DateTimeField(null=True)
    emailed_at = models.DateTimeField(null=True)

    def __str__(self):
        return self.number

    @property
    def amount(self):
        return Decimal(self.paid_cents).scaleb(-2)


class InvoiceUsage(models.Model):
    invoice = models.ForeignKey(PaidInvoice, on_delete=models.PROTECT)
    increment = models.ForeignKey(UsageIncrement, on_delete=models.PROTECT)
    seconds = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["invoice", "increment"], name="unique_invoice_increment",
            ),
        ]

    def __str__(self):
        return f"{self.seconds} seconds on {self.invoice_id}"
