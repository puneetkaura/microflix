import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models

from microflix.webhooks import WebhookReceipt


class WebhookEvent(WebhookReceipt):
    pass


class ViewingSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    film = models.ForeignKey("films.Film", null=True, on_delete=models.PROTECT)
    viewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    started_at = models.DateTimeField(auto_now_add=True)
    counted_ms = models.PositiveIntegerField(default=0)
    billable_ms = models.PositiveIntegerField(default=0)
    rate_cents = models.PositiveSmallIntegerField(default=1)
    usage_cents = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"Viewing session {self.pk}"

    @property
    def watched_seconds(self):
        return self.counted_ms / 1000

    @property
    def billed_seconds(self):
        return self.usage_cents // self.rate_cents if self.rate_cents else 0

    @property
    def charge(self):
        return Decimal(self.usage_cents).scaleb(-2)

    def record(self, delta_ms):
        """Apply new playback time with this session locked by the caller."""
        self.counted_ms += delta_ms
        if self.rate_cents:
            self.billable_ms += delta_ms
            self.usage_cents = ((self.billable_ms + 999) // 1000) * self.rate_cents
        self.save(update_fields=["counted_ms", "billable_ms", "usage_cents"])
