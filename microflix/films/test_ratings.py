from decimal import Decimal

import pytest

from microflix.films.models import Film
from microflix.users.tests.factories import UserFactory


@pytest.mark.django_db
def test_rating_counts_baseline_once_and_replaces_each_viewers_vote(client, demo_film):
    demo_film.base_rating = Decimal("3.7")
    demo_film.save()
    url = f"/browse/rate/{demo_film.slug}/"
    first, second = UserFactory(), UserFactory()
    for viewer, score, average in [
        (first, 5, "4.4"),
        (second, 2, "3.6"),
        (first, 1, "2.2"),
    ]:
        client.force_login(viewer)
        assert (
            client.post(url, {"score": score}, HTTP_ACCEPT="application/json").json()[
                "rating"
            ]
            == average
        )
        assert client.get("/browse/ratings/").json()[demo_film.slug] == average
    assert Film.objects.get(pk=demo_film.pk).base_rating == Decimal("3.7")
    assert demo_film.ratings.count() == len({first.pk, second.pk})
