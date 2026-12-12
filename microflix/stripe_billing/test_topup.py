from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from .checkout import reconcile
from .checkout import record_decline
from .models import TopUp
from .models import ViewingOffer
from .models import ViewingSession


@pytest.mark.django_db
def test_only_matching_paid_checkout_adds_dollars_once(client, monkeypatch, demo_film):
    viewer = get_user_model().objects.create_user(
        "viewer",
        stripe_test_customer_id="cus_demo",
    )
    row = TopUp.objects.create(
        user=viewer,
        amount_cents=500,
        session_id="cs_test_demo",
        destination="film_detail",
    )
    metadata = {"microflix_top_up": str(row.pk), "microflix_viewer": str(viewer.pk)}
    intent = {
        "id": "pi_test",
        "livemode": False,
        "currency": "usd",
        "amount": 500,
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
        "amount_total": 500,
        "customer": "cus_demo",
        "metadata": metadata,
        "status": "complete",
        "payment_status": "paid",
        "payment_intent": "pi_test",
    }
    reconcile({**session, "customer": "cus_other"})
    assert TopUp.balance(viewer) == 0
    assert not ViewingOffer.objects.exists()
    reconcile(session)
    reconcile(session)
    record_decline(intent)
    assert TopUp.balance(viewer) == row.dollars
    offer = ViewingOffer.objects.get(user=viewer)
    assert offer.remaining_ms == ViewingOffer.FREE_MILLISECONDS
    second = TopUp.objects.create(user=viewer, amount_cents=1000)
    reconcile(
        {
            **session,
            "id": "cs_test_second",
            "amount_total": 1000,
            "metadata": {**metadata, "microflix_top_up": str(second.pk)},
            "client_reference_id": str(second.pk),
        },
    )
    assert ViewingOffer.objects.get(user=viewer).top_up_id == row.pk

    client.force_login(viewer)
    monkeypatch.setattr(
        "microflix.catalog.player_url",
        lambda **kwargs: "https://example.org/player",
    )
    offer.remaining_ms = 1000
    offer.save()
    play = f"/films/{demo_film.slug}/play/"
    usage = client.post(play).json()["usage"]
    ViewingSession.objects.update(started_at=timezone.now() - timedelta(minutes=1))
    remaining = 400
    for watched in (600, 600, 200):
        assert client.post(usage, {"watched": watched}).json()["remaining"] == remaining
    assert client.post(usage, {"watched": 2000}).json()["remaining"] == 0
    assert client.post(play).json() == {"exhausted": True}
    assert TopUp.balance(viewer) == row.dollars + second.dollars

    # A demo account switches from its allowance to its prepaid test wallet.
    offer.paid_playback = True
    offer.remaining_ms = 10000
    offer.save()
    demo_film.cents_per_second = 3
    demo_film.save()
    ticket = client.post(play).json()
    ViewingSession.objects.update(started_at=timezone.now() - timedelta(minutes=15))
    expected_charge = 4 * demo_film.cents_per_second
    for cumulative in (14000, 14000, 12000):
        snapshot = client.post(ticket["usage"], {"watched": cumulative}).json()
        assert snapshot["charge_cents"] == expected_charge
        assert snapshot["balance_cents"] == 1500 - expected_charge
    assert b"$0.12" in client.get(ticket["receipt"]).content
    exhausted = client.post(ticket["usage"], {"watched": 800000}).json()
    assert exhausted["balance_cents"] == exhausted["remaining"] == 0
