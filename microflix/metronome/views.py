import hmac
import json
from datetime import timedelta
from email.utils import parsedate_to_datetime

import requests
import stripe
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .billing import dashboard_url
from .billing import enabled
from .billing import submit_for_billing
from .models import BillingAccount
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


@never_cache
@login_required(login_url="home")
@require_POST
def bill_usage(request):
    account = BillingAccount.objects.filter(viewer=request.user).first()
    if not account or not enabled() or not settings.METRONOME_THRESHOLD_CENTS:
        message = "Save a test card and play a metered film to activate billing."
    else:
        try:
            message = submit_for_billing(account)
        except requests.RequestException, stripe.StripeError, ValueError, KeyError:
            message = "Billing status is temporarily unavailable. Please check again."
    request.session["billing_feedback"] = message
    return redirect(reverse("viewer_profile", fragment="usage"))


@never_cache
@login_required(login_url="home")
def viewer_usage(request):
    return redirect(reverse("viewer_profile", fragment="usage"))


@never_cache
@login_required(login_url="home")
def metronome_dashboard(request):
    account = BillingAccount.objects.filter(viewer=request.user).first()
    url = ""
    if account and enabled():
        try:
            url = dashboard_url(account)
        except requests.RequestException, ValueError, KeyError:
            message = "Metronome is temporarily unavailable. Please try again."
        else:
            message = ""
    else:
        message = "Metronome billing is not connected for this viewer yet."
    response = render(
        request,
        "pages/usage.html",
        {
            "dashboard": url,
            "message": message,
        },
    )
    response["Referrer-Policy"] = "no-referrer"
    return response
