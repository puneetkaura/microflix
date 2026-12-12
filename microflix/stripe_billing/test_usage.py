from datetime import timedelta
from http import HTTPStatus

import pytest
from django.utils import timezone

from microflix.users.tests.factories import UserFactory

from .models import ViewingSession


@pytest.mark.django_db
def test_viewing_is_metered_without_deposit_and_receipts_are_private(
    client, user, demo_film, monkeypatch,
):
    monkeypatch.setattr(
        "microflix.catalog.player_url", lambda **kwargs: "https://example.org/player",
    )
    client.force_login(user)
    demo_film.cents_per_second = 10
    demo_film.save()
    play = f"/films/{demo_film.slug}/play/"
    ticket = client.post(play).json()
    ViewingSession.objects.update(started_at=timezone.now() - timedelta(minutes=1))
    for cumulative in (5000, 5000, 4000):
        result = client.post(
            ticket["usage"], {"watched": cumulative, "finish": 1},
        ).json()
        assert "$0.50" in result["receipt_html"]
    demo_film.cents_per_second = 0
    demo_film.save()
    free = client.post(play).json()
    ViewingSession.objects.update(started_at=timezone.now() - timedelta(minutes=1))
    assert client.post(free["usage"], {"watched": 5000}).json() == {
        "counted": 5000,
        "usage_cents": 0,
    }
    client.force_login(UserFactory())
    assert client.get(ticket["receipt"]).status_code == HTTPStatus.NOT_FOUND
    assert (
        client.post(ticket["usage"], {"watched": 0}).status_code == HTTPStatus.NOT_FOUND
    )
