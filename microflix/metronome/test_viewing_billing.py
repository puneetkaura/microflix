from datetime import timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from django.utils import timezone

from microflix.metronome import billing
from microflix.metronome.models import BillingAccount
from microflix.metronome.models import InvoiceUsage
from microflix.metronome.models import PaidInvoice
from microflix.metronome.models import UsageIncrement
from microflix.stripe_billing.models import ViewerCardSetup
from microflix.stripe_billing.models import ViewingSession


@pytest.mark.django_db
def test_retry_and_split_demo_invoice(  # noqa: PLR0915
    client, user, demo_film, settings, monkeypatch,
):
    settings.METRONOME_API_TOKEN = "fixture"  # noqa: S105
    settings.STRIPE_SECRET_KEY = "sk_test_fixture"  # noqa: S105
    settings.ANYMAIL = {"RESEND_API_KEY": "fixture"}
    demo_film.slug = "solar-flare"
    demo_film.save()
    account = BillingAccount.objects.create(
        viewer=user,
        customer_id=uuid4(),
        contract_id=uuid4(),
        stripe_customer_id="cus_fixture",
        receipt_email="fixture@example.org",
    )
    setup = ViewerCardSetup.objects.create(viewer=user, payment_method_id="pm_fixture")
    demo_film_rate = 10
    viewing = ViewingSession.objects.create(
        viewer=user,
        film=demo_film,
        rate_cents=demo_film_rate,
    )
    BillingAccount.objects.filter(pk=account.pk).update(
        activated_at=timezone.now() - timedelta(minutes=2),
    )
    ViewingSession.objects.filter(pk=viewing.pk).update(
        started_at=timezone.now() - timedelta(minutes=1),
    )
    client.force_login(user)
    for elapsed in (3700, 3700, 7000):
        assert (
            client.post(f"/viewing/{viewing.pk}/usage/", {"watched": elapsed}).json()[
                "counted"
            ]
            == elapsed
        )
    assert list(
        UsageIncrement.objects.order_by("first_second").values_list(
            "seconds",
            flat=True,
        ),
    ) == [3, 4]
    metro = Mock()
    monkeypatch.setattr(billing, "api", metro)
    billing.send_usage()
    assert [r["properties"]["seconds"] for r in metro.call_args.args[1]] == [3, 4]
    billing.send_usage()
    metro.assert_called_once()
    invoice = {
        "id": "in_fixture",
        "customer": "cus_fixture",
        "metadata": {"metronome_id": str(uuid4())},
        "currency": "usd",
        "status": "paid",
        "livemode": False,
        "amount_paid": 50,
        "status_transitions": {"paid_at": int(timezone.now().timestamp())},
    }
    billing.record_invoice(invoice)
    billing.record_invoice(invoice)
    candidate = PaidInvoice.objects.get()
    metro.return_value.json.return_value = {
        "data": {
            "contract_id": str(account.contract_id),
            "customer_id": str(account.customer_id),
            "status": "FINALIZED",
        },
    }
    stripe_api = Mock()
    monkeypatch.setattr(billing.stripe, "StripeClient", lambda key: stripe_api)
    payment = Mock(livemode=False, amount_paid=50)
    payment.payment.type = "payment_intent"
    stripe_api.v1.invoice_payments.list.return_value.auto_paging_iter.return_value = [
        payment,
    ]
    send = Mock()
    monkeypatch.setattr(billing.requests, "post", send)
    billing.send_receipt(candidate)
    send.assert_not_called()
    setup.verified_receipt_email = "viewer@example.org"
    setup.save()
    billing.send_receipt(PaidInvoice.objects.get())
    assert send.call_args.kwargs["json"]["to"] == ["viewer@example.org"]
    assert (
        send.call_args.kwargs["headers"]["Idempotency-Key"]
        == "microflix-paid/in_fixture"
    )
    assert "5 billable seconds" in send.call_args.kwargs["json"]["text"]
    assert candidate.invoiceusage_set.count() == UsageIncrement.objects.count()
    assert (
        sum(InvoiceUsage.objects.values_list("seconds", flat=True))
        == invoice["amount_paid"] // demo_film_rate
    )
    assert PaidInvoice.objects.get().emailed_at

    # Keep historical viewing and a partly paid watch visible across page boundaries.
    ViewingSession.objects.bulk_create(
        [
            ViewingSession(viewer=user, film=demo_film, rate_cents=1, usage_cents=1)
            for _ in range(20)
        ],
    )
    for page in (1, 2):
        profile = client.get("/profile/", {"page": page})
        assert profile.context["billed"] == candidate.amount
        assert str(profile.context["unbilled"]) == "0.40"
    activity = profile.context["activity"]
    assert {row["kind"] for row in activity} == {"watch", "payment"}
    watch = next(row for row in activity if row["kind"] == "watch")
    assert str(watch["billed"]) == "0.50"
    assert str(watch["unbilled"]) == "0.20"
