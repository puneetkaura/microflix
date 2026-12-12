import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models

from microflix.webhooks import WebhookReceipt


class WebhookEvent(WebhookReceipt):
    pass


class TopUp(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Checkout open"
        PENDING = "pending", "Confirming"
        PAID = "paid", "Added"
        FAILED = "failed", "Unsuccessful"
        CANCELED = "canceled", "Checkout closed"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="top_ups",
    )
    amount_cents = models.PositiveIntegerField(
        choices=[(500, "$5"), (1000, "$10"), (1500, "$15")],
    )
    status = models.CharField(max_length=12, choices=Status, default=Status.OPEN)
    session_id = models.CharField(max_length=255, unique=True, null=True)  # noqa: DJ001 - unset sessions must be distinct
    payment_intent_id = models.CharField(max_length=255, blank=True)
    destination = models.CharField(max_length=24)
    film = models.ForeignKey(
        "films.Film", null=True, blank=True, on_delete=models.SET_NULL,
    )
    test_visa = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "status"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_cents__in=[500, 1000, 1500]),
                name="topup_demo_amounts",
            ),
        ]

    def __str__(self):
        return f"{self.pk} ({self.status})"

    @property
    def dollars(self):
        return Decimal(self.amount_cents).scaleb(-2)

    @classmethod
    def balance(cls, user):
        total = cls.objects.filter(user=user, status=cls.Status.PAID).aggregate(
            cents=models.Sum("amount_cents", default=0),
        )
        return Decimal(total["cents"]).scaleb(-2)


class ViewingOffer(models.Model):
    """The one-time viewing allowance earned by a confirmed top-up."""

    MIN_TOP_UP_CENTS = 500
    FREE_MILLISECONDS = 3 * 60 * 60 * 1000

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    top_up = models.OneToOneField(TopUp, on_delete=models.PROTECT)
    remaining_ms = models.PositiveIntegerField(default=FREE_MILLISECONDS)

    def __str__(self):
        return f"Viewing offer for viewer {self.user_id}"

    @property
    def time_left(self):
        minutes, seconds = divmod((self.remaining_ms + 999) // 1000, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours}h {minutes:02}m {seconds:02}s"


class ViewingSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    film = models.ForeignKey("films.Film", null=True, on_delete=models.PROTECT)
    offer = models.ForeignKey(ViewingOffer, on_delete=models.CASCADE)
    started_at = models.DateTimeField(auto_now_add=True)
    counted_ms = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"Viewing session {self.pk}"
