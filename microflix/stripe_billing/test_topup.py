import pytest
from django.contrib.auth import get_user_model

from .checkout import reconcile
from .checkout import record_decline
from .models import TopUp


@pytest.mark.django_db
def test_only_matching_paid_checkout_adds_dollars_once():
    viewer = get_user_model().objects.create_user(
        "viewer", stripe_test_customer_id="cus_demo",
    )
    row = TopUp.objects.create(
        user=viewer,
        amount_cents=1500,
        session_id="cs_test_demo",
        destination="film_detail",
    )
    metadata = {"microflix_top_up": str(row.pk), "microflix_viewer": str(viewer.pk)}
    intent = {
        "id": "pi_test",
        "livemode": False,
        "currency": "usd",
        "amount": 1500,
        "customer": "cus_demo",
        "metadata": metadata,
    }
    record_decline(intent)
    row.refresh_from_db()
    assert row.status == TopUp.Status.FAILED
    assert TopUp.balance(viewer) == 0

    session = {
        "object": "checkout.session",
        "id": row.session_id,
        "client_reference_id": str(row.pk),
        "livemode": False,
        "mode": "payment",
        "currency": "usd",
        "amount_total": 1500,
        "customer": "cus_demo",
        "metadata": metadata,
        "status": "complete",
        "payment_status": "paid",
        "payment_intent": "pi_test",
    }
    reconcile({**session, "customer": "cus_other"})
    assert TopUp.balance(viewer) == 0
    reconcile(session)
    reconcile(session)
    record_decline(intent)
    assert TopUp.balance(viewer) == row.dollars
