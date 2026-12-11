import hmac
import json
from datetime import timedelta
from email.utils import parsedate_to_datetime

from django.conf import settings
from django.http import HttpResponse
from django.http import HttpResponseBadRequest
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import WebhookEvent


@csrf_exempt
@require_POST
def webhook(request):
    secret = settings.METRONOME_WEBHOOK_SECRET
    if not secret:
        return HttpResponse(status=503)
    date = request.headers.get("X-Metronome-Date", "")
    signature = request.headers.get("Metronome-Webhook-Signature", "")
    body = request.body
    expected = hmac.digest(secret.encode(), date.encode() + b"\n" + body, "sha256")
    if not hmac.compare_digest(signature.encode(), expected.hex().encode()):
        return HttpResponseBadRequest()
    try:
        sent = parsedate_to_datetime(date)
        if sent.tzinfo is None or abs(timezone.now() - sent) > timedelta(minutes=5):
            return HttpResponseBadRequest()
        event = json.loads(body)
    except ValueError, OverflowError:
        return HttpResponseBadRequest()
    return WebhookEvent.accept(event)
