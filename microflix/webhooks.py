"""Durable receipt of authenticated provider notifications."""

from django.db import models
from django.http import HttpResponse
from django.http import HttpResponseBadRequest


class WebhookReceipt(models.Model):
    id = models.TextField(primary_key=True)
    event_type = models.TextField()
    payload = models.JSONField()
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True

    def __str__(self):
        return self.id

    @classmethod
    def accept(cls, event):
        if not isinstance(event, dict):
            return HttpResponseBadRequest()
        if not all(isinstance(event.get(k), str) and event[k] for k in ("id", "type")):
            return HttpResponseBadRequest()
        cls.objects.get_or_create(
            pk=event["id"],
            defaults={"event_type": event["type"], "payload": event},
        )
        return HttpResponse(status=200)
