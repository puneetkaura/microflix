import json
from http import HTTPStatus

import stripe
from django.conf import settings
from django.http import HttpResponse
from django.http import HttpResponseBadRequest
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from microflix.metronome.billing import record_invoice

from .card_setup import accept_card
from .models import WebhookEvent


@csrf_exempt
@require_POST
def webhook(request):
    secret = settings.STRIPE_WEBHOOK_SECRET
    if not secret:
        return HttpResponse(status=503)
    try:
        body = request.body.decode("utf-8")
        stripe.WebhookSignature.verify_header(
            body,
            request.headers.get("Stripe-Signature", ""),
            secret,
            tolerance=300,
        )
        event = json.loads(body)
    except ValueError, stripe.SignatureVerificationError:
        return HttpResponseBadRequest()
    if (
        not isinstance(event, dict)
        or event.get("object") != "event"
        or event.get("livemode") is not False
    ):
        return HttpResponseBadRequest()
    if event.get("type", "").startswith("setup_intent."):
        intent = event.get("data", {}).get("object", {})
        intent.pop("client_secret", None)
        if event["type"] == "setup_intent.succeeded" and event.get("id"):
            accept_card(intent)
    response = WebhookEvent.accept(event)
    if response.status_code == HTTPStatus.OK and event["type"] == "invoice.paid":
        record_invoice(event["data"]["object"])
    return response
