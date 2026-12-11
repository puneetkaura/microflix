import json
from http import HTTPStatus

import stripe
from django.conf import settings
from django.http import HttpResponse
from django.http import HttpResponseBadRequest
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .checkout import reconcile
from .checkout import record_decline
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
    result = WebhookEvent.accept(event)
    if result.status_code == HTTPStatus.OK and event["type"].startswith(
        "checkout.session.",
    ):
        reconcile(event["data"]["object"], event["type"])
    elif (
        result.status_code == HTTPStatus.OK
        and event["type"] == "payment_intent.payment_failed"
    ):
        record_decline(event["data"]["object"])
    return result
