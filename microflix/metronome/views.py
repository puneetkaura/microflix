import contextlib
import hmac
import json
from datetime import timedelta
from email.utils import parsedate_to_datetime

import requests
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Sum
from django.http import HttpResponse
from django.http import HttpResponseBadRequest
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from microflix.stripe_billing.models import ViewingSession

from .billing import dashboard_url
from .billing import enabled
from .models import BillingAccount
from .models import InvoiceUsage
from .models import PaidInvoice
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
def viewer_usage(request):
    sessions = (
        ViewingSession.objects.filter(viewer=request.user)
        .select_related("film")
        .annotate(
            submitted_seconds=Sum("usageincrement__seconds"),
        )
        .order_by("-started_at")[:50]
    )
    charges = PaidInvoice.objects.filter(
        account__viewer=request.user, confirmed_at__isnull=False,
    ).order_by("-paid_at")[:50]
    account = BillingAccount.objects.filter(viewer=request.user).first()
    url = ""
    if account and enabled():
        with contextlib.suppress(requests.RequestException, ValueError, KeyError):
            url = dashboard_url(account)
    paid = dict(
        InvoiceUsage.objects.filter(invoice__account__viewer=request.user)
        .values_list("increment__session_id")
        .annotate(total=Sum("seconds")),
    )
    for session in sessions:
        session.paid_seconds = paid.get(session.pk, 0)
    response = render(
        request,
        "pages/usage.html",
        {
            "sessions": sessions,
            "charges": charges,
            "dashboard": url,
            "account": account,
        },
    )
    response["Referrer-Policy"] = "no-referrer"
    return response
