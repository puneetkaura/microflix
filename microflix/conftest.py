from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from microflix.films.models import Film
from microflix.users.tests.factories import UserFactory

if TYPE_CHECKING:
    from microflix.users.models import User


@pytest.fixture(autouse=True)
def _media_storage(settings, tmpdir) -> None:
    settings.MEDIA_ROOT = tmpdir.strpath


@pytest.fixture
def user(db) -> User:
    return UserFactory.create()


@pytest.fixture
def demo_film(db):
    return Film.objects.get_or_create(
        slug="dummy-movie-1",
        defaults={"title": "Dummy Movie 1", "duration_seconds": 15, "published": True},
    )[0]
