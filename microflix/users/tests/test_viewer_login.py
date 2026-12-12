from http import HTTPStatus

import pytest
from django.contrib.auth import get_user_model
from django.core import mail

from microflix.films.models import Film

pytestmark = pytest.mark.django_db


def test_viewer_login_and_logout(client):
    email = "viewer@example.com"
    client.post("/", {"action": "send", "email": email})
    assert mail.outbox[0].to == [email]
    assert "1234" in mail.outbox[0].body

    client.post("/", {"action": "verify", "code": "0000"})
    assert not client.get("/browse/").wsgi_request.user.is_authenticated
    response = client.post("/", {"action": "verify", "code": "1234"}, follow=True)
    assert response.wsgi_request.path == "/profile/"
    assert response.wsgi_request.user.is_authenticated

    assert b"Add $5 to unlock 3 free hours" in response.content
    client.post("/logout/")
    assert not client.get("/browse/").wsgi_request.user.is_authenticated


def test_demo_code_cannot_sign_in_as_admin(client):
    admin = get_user_model().objects.create_superuser("admin", "admin@example.com")
    client.post("/", {"action": "send", "email": admin.email})
    response = client.post("/", {"action": "verify", "code": "1234"}, follow=True)
    viewer = response.wsgi_request.user
    assert viewer.is_authenticated
    assert viewer != admin
    assert not viewer.is_staff


def test_guest_returns_to_selected_film_and_must_fund(client, demo_film):
    second = Film.objects.create(
        title="Second film",
        slug="second",
        published=True,
        duration_seconds=30,
        mux_playback_id="second-id",
    )
    Film.objects.create(title="Unpublished", slug="draft")
    listing = client.get("/browse/?play=second")
    assert second.title.encode() in listing.content
    assert demo_film.title.encode() in listing.content
    assert b"Unpublished" not in listing.content
    assert client.get("/films/draft/").status_code == HTTPStatus.NOT_FOUND
    film = "/films/second/"
    assert b"Go to login" in client.get("/browse/?play=1").content
    login_url = client.get(film).url
    assert login_url == f"/?watch={second.slug}"
    assert client.post(f"{film}play/").status_code == HTTPStatus.FOUND
    client.post(login_url, {"action": "send", "email": "film@example.org"})
    response = client.post(login_url, {"action": "verify", "code": "1234"}, follow=True)
    assert response.wsgi_request.path == film
    assert b"Add $5 to unlock 3 free hours" in response.content
    assert client.post(f"{film}play/").status_code == HTTPStatus.PAYMENT_REQUIRED
