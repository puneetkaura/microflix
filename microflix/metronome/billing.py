from datetime import UTC
from datetime import datetime
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import UUID

import requests
import stripe
from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from microflix.stripe_billing.models import WebhookEvent as StripeEvent
from microflix.transactional_email import paid_usage_receipt

from .models import BillingAccount
from .models import InvoiceUsage
from .models import PaidInvoice
from .models import UsageIncrement

METERED_FILM_RATES = {"solar-flare": 10, "dummy-movie-1": 100}


def enabled():
    return bool(settings.METRONOME_API_TOKEN) and settings.STRIPE_SECRET_KEY.startswith(
        ("sk_test_", "rk_test_"),
    )


def api(path, data=None, *, params=None, idempotency_key=None):
    headers = {"Authorization": f"Bearer {settings.METRONOME_API_TOKEN}"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    response = requests.request(
        "GET" if data is None else "POST",
        f"https://api.metronome.com/{path}",
        json=data,
        headers=headers,
        params=params,
        timeout=(3, 10),
        allow_redirects=False,
    )
    response.raise_for_status()
    if response.is_redirect:
        msg = "Unexpected redirect from Metronome"
        raise requests.RequestException(msg)
    return response


def dashboard_url(account):
    result = api(
        "v1/dashboards/getEmbeddableUrl",
        {
            "customer_id": str(account.customer_id),
            "dashboard": "usage",
        },
    ).json()
    url = result["data"]["url"]
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc not in {
            "embedded-dashboards.metronome.com", "embeddable-dashboards.metronome.com",
        }
    ):
        msg = "Unexpected Metronome dashboard origin"
        raise ValueError(msg)
    return url


def record_increment(session, previous):
    if (
        not enabled()
        or session.billed_seconds <= previous
        or not session.round_down
        or METERED_FILM_RATES.get(session.film.slug) != session.rate_cents
    ):
        return
    account = BillingAccount.objects.filter(
        viewer_id=session.viewer_id,
        activated_at__lte=session.started_at,
        viewer__viewercardsetup__payment_method_id__startswith="pm_",
    ).first()
    if account:
        UsageIncrement.objects.create(
            account=account,
            session=session,
            first_second=previous + 1,
            seconds=session.billed_seconds - previous,
        )


@transaction.atomic
def send_usage(*, account=None):
    pending = UsageIncrement.objects.filter(accepted_at=None)
    if account is not None:
        pending = pending.filter(account=account)
    increments = list(
        pending.select_for_update(of=("self",), skip_locked=True)
        .select_related("account", "session__film")
        .order_by("created_at")[:100],
    )
    if not increments:
        return
    api(
        "v1/ingest",
        [
            {
                "transaction_id": str(row.pk),
                "customer_id": str(row.account.customer_id),
                "event_type": "microflix_watch",
                "timestamp": row.created_at.isoformat(),
                "properties": {
                    "film": row.session.film.slug,
                    "session": str(row.session_id),
                    "seconds": row.seconds,
                    "rate_cents": row.session.rate_cents,
                },
            }
            for row in increments
        ],
    )
    UsageIncrement.objects.filter(pk__in=[row.pk for row in increments]).update(
        accepted_at=timezone.now(),
    )


def request_threshold_check(account, invoice_id, balance_cents):
    contract = {
        "customer_id": str(account.customer_id),
        "contract_id": str(account.contract_id),
    }
    data = api("v2/contracts/get", contract).json()["data"]
    threshold = data.get("spend_threshold_configuration") or {}
    provider = data.get("customer_billing_provider_configuration") or {}
    config = provider.get("configuration") or {}
    gate = threshold.get("payment_gate_config") or {}
    if (
        not threshold.get("is_enabled")
        or threshold.get("threshold_amount") != settings.METRONOME_THRESHOLD_CENTS
        or data.get("rate_card_id") != settings.METRONOME_RATE_CARD_ID
        or config.get("stripe_customer_id") != account.stripe_customer_id
        or config.get("stripe_collection_method") != "charge_automatically"
        or gate.get("payment_gate_type") != "STRIPE"
        or (gate.get("stripe_config") or {}).get("payment_type") != "INVOICE"
    ):
        return "Automatic billing needs attention. Check the Stripe billing portal."
    latest = (
        UsageIncrement.objects.filter(account=account, accepted_at__isnull=False)
        .order_by("-created_at", "-pk").values_list("pk", flat=True).first()
    )
    # The existing payment gate owns collection, even on repeated requests.
    api(
        "v2/contracts/edit",
        {**contract, "update_spend_threshold_configuration": {
            "threshold_amount": threshold["threshold_amount"],
        }},
        idempotency_key=f"microflix-threshold-{invoice_id}-{balance_cents}-{latest}",
    )
    return (
        "Metronome accepted the threshold check. Your payment appears in Activity "
        "after Stripe confirms it."
    )


def submit_for_billing(account):
    """Flush this viewer's events. Their contract handles invoicing and collection."""
    send_usage(account=account)
    gateway = stripe.StripeClient(settings.STRIPE_SECRET_KEY).v1
    outstanding = gateway.invoices.list(
        {"customer": account.stripe_customer_id, "status": "open", "limit": 10},
    )
    for invoice in outstanding.data:
        if invoice.livemode or not invoice.metadata.get("metronome_id"):
            continue
        if StripeEvent.objects.filter(
            event_type="invoice.payment_failed",
            payload__data__object__id=invoice.id,
            payload__data__object__customer=account.stripe_customer_id,
        ).exists():
            return (
                "Payment failed. Open the Stripe billing portal to update your card "
                "and pay your invoice."
            )
        return "Your invoice is open. View its status in the Stripe billing portal."
    invoices = api(
        f"v1/customers/{account.customer_id}/invoices",
        params={
            "contract_id": str(account.contract_id), "type": "USAGE",
            "status": "DRAFT", "sort": "date_desc", "limit": 1,
        },
    ).json()["data"]
    if not invoices:
        return "Usage submitted. Metronome is preparing your billing activity."
    draft = invoices[0]
    if (
        draft["customer_id"] != str(account.customer_id)
        or draft["contract_id"] != str(account.contract_id)
        or draft["credit_type"]["name"] != "USD (cents)"
    ):
        msg = "Unexpected usage invoice"
        raise ValueError(msg)
    balance = Decimal(str(draft["total"])).scaleb(-2)
    threshold = Decimal(settings.METRONOME_THRESHOLD_CENTS).scaleb(-2)
    if balance >= threshold:
        status = request_threshold_check(account, draft["id"], draft["total"])
        return f"${balance:.2f} in rated usage. {status}"
    return (
        f"${balance:.2f} pending · ${threshold - balance:.2f} until your next charge. "
        "Recent viewing and payments can take a moment to appear."
    )


def record_invoice(invoice):
    if (
        invoice.get("livemode") is not False
        or invoice.get("status") != "paid"
        or invoice.get("currency") != "usd"
        or not invoice.get("amount_paid")
        or not invoice.get("customer")
        or not invoice.get("id")
    ):
        return
    try:
        metro_id = UUID(invoice.get("metadata", {}).get("metronome_id", ""))
    except ValueError, TypeError:
        return
    account = BillingAccount.objects.filter(
        stripe_customer_id=invoice["customer"],
    ).first()
    if not account:
        return
    paid_at = invoice.get("status_transitions", {}).get("paid_at")
    if not paid_at:
        return
    PaidInvoice.objects.get_or_create(
        pk=invoice["id"],
        defaults={
            "account": account,
            "metronome_id": metro_id,
            "paid_cents": invoice["amount_paid"],
            "number": invoice.get("number") or invoice["id"],
            "paid_at": datetime.fromtimestamp(paid_at, tz=UTC),
            "hosted_url": invoice.get("hosted_invoice_url") or "",
        },
    )


@transaction.atomic
def allocate(invoice_id):
    invoice = PaidInvoice.objects.select_for_update().get(pk=invoice_id)
    BillingAccount.objects.select_for_update().get(pk=invoice.account_id)
    if invoice.invoiceusage_set.exists():
        return True
    # Defer allocation if payment and ingestion webhooks arrive out of order.
    remaining = invoice.paid_cents
    lines = []
    increments = (
        UsageIncrement.objects.filter(
            account=invoice.account,
            accepted_at__isnull=False,
            created_at__lte=invoice.paid_at + timedelta(seconds=1),
        )
        .select_related("session")
        .annotate(used=Sum("invoiceusage__seconds"))
        .order_by("created_at", "pk")
    )
    for row in increments:
        rate = row.session.rate_cents
        available = row.seconds - (row.used or 0)
        if available and remaining < rate:
            return False
        take = min(remaining // rate, available)
        if take > 0:
            lines.append(InvoiceUsage(invoice=invoice, increment=row, seconds=take))
            remaining -= take * rate
        if remaining == 0:
            InvoiceUsage.objects.bulk_create(lines)
            return True
    return False


def confirm_collection(invoice):
    account = invoice.account
    rated = api(
        f"v1/customers/{account.customer_id}/invoices/{invoice.metronome_id}",
    ).json()["data"]
    if (
        rated.get("contract_id") != str(account.contract_id)
        or rated.get("customer_id") != str(account.customer_id)
        or rated.get("status") != "FINALIZED"
    ):
        return False
    gateway = stripe.StripeClient(settings.STRIPE_SECRET_KEY).v1
    payments = gateway.invoice_payments.list({"invoice": invoice.pk, "status": "paid"})
    received = sum(
        payment.amount_paid
        for payment in payments.auto_paging_iter()
        if not payment.livemode and payment.payment.type in {"charge", "payment_intent"}
    )
    if received != invoice.paid_cents:
        return False
    PaidInvoice.objects.filter(pk=invoice.pk).update(confirmed_at=timezone.now())
    return True


def send_receipt(invoice):
    if not invoice.confirmed_at and not confirm_collection(invoice):
        return
    if not allocate(invoice.pk):
        return
    setup = getattr(invoice.account.viewer, "viewercardsetup", None)
    if not setup or not setup.verified_receipt_email:
        return
    now = timezone.now()
    if invoice.send_started_at and now - invoice.send_started_at >= timedelta(hours=23):
        # Resend's idempotency window is 24 hours. Reconcile ambiguous sends manually.
        return
    PaidInvoice.objects.filter(pk=invoice.pk, send_started_at=None).update(
        send_started_at=now,
    )
    rows = invoice.invoiceusage_set.select_related("increment__session__film").order_by(
        "increment__created_at",
    )
    sessions = {}
    for row in rows:
        session = row.increment.session
        detail = sessions.setdefault(
            session.pk,
            {
                "film_title": session.film.title,
                "rate_cents": session.rate_cents,
                "billable_seconds": 0,
                "amount_cents": 0,
            },
        )
        detail["billable_seconds"] += row.seconds
        detail["amount_cents"] += row.seconds * session.rate_cents
    message = paid_usage_receipt(
        recipient=setup.verified_receipt_email,
        invoice_number=invoice.number,
        amount_paid_cents=invoice.paid_cents,
        usage_lines=sessions.values(),
        test_mode=True,
        usage_url="https://microflix.site" + reverse("viewer_usage"),
        stripe_invoice_url=invoice.hosted_url,
    )
    response = requests.post(
        "https://api.resend.com/emails",
        headers={
            "Authorization": f"Bearer {settings.ANYMAIL['RESEND_API_KEY']}",
            "Idempotency-Key": f"microflix-paid/{invoice.pk}",
        },
        json={
            "from": settings.DEFAULT_FROM_EMAIL,
            "to": message.to,
            "subject": message.subject,
            "text": message.body,
            "html": message.alternatives[0].content,
        },
        timeout=(3, 10),
    )
    response.raise_for_status()
    PaidInvoice.objects.filter(pk=invoice.pk).update(emailed_at=timezone.now())
