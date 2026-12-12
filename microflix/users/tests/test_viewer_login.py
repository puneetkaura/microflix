from http import HTTPStatus
from unittest.mock import Mock

import pytest
from django.contrib.auth import get_user_model
from django.core import mail

from microflix.films.models import Film
from microflix.stripe_billing.card_setup import accept_card
from microflix.stripe_billing.models import ViewerCardSetup

pytestmark = pytest.mark.django_db


def test_viewer_login_and_logout(client):
    email = "viewer@example.com"
    client.post("/", {"action": "send", "email": email})
    assert mail.outbox[0].to == [email]
    assert "1234" in mail.outbox[0].body
    receipt_path = next(
        line.removeprefix("https://microflix.site")
        for line in mail.outbox[0].body.splitlines()
        if line.startswith("https://microflix.site/profile/receipts/confirm/")
    )
    assert type(client)().post(receipt_path).status_code == HTTPStatus.BAD_REQUEST


    client.post("/", {"action": "verify", "code": "0000"})
    guest_browse = client.get("/browse/")
    assert not guest_browse.wsgi_request.user.is_authenticated
    assert b"How Microflix works" in guest_browse.content
    response = client.post("/", {"action": "verify", "code": "1234"}, follow=True)
    assert response.wsgi_request.path == "/profile/card/"
    assert client.get("/browse/").url == "/profile/card/"
    assert response.wsgi_request.user.is_authenticated
    assert b"How Microflix works" not in response.content

    assert not ViewerCardSetup.objects.get().verified_receipt_email
    assert client.get(receipt_path).status_code == HTTPStatus.OK
    assert not ViewerCardSetup.objects.get().verified_receipt_email
    assert client.post(receipt_path).status_code == HTTPStatus.OK
    assert ViewerCardSetup.objects.get().verified_receipt_email == email
    client.post("/logout/")
    assert not client.get("/browse/").wsgi_request.user.is_authenticated

    setup = ViewerCardSetup.objects.get()
    setup.payment_method_id = "pm_previously_saved"
    setup.save()
    client.post("/", {"action": "send", "email": email})
    response = client.post("/", {"action": "verify", "code": "1234"}, follow=True)
    assert b"Continue with saved card" in response.content
    assert client.get("/browse/").url == "/profile/card/"
    response = client.post(
        "/profile/card/", {"action": "continue", "generation": setup.generation},
    )
    assert response.url == "/browse/"
    assert client.get(response.url).status_code == HTTPStatus.OK


def test_demo_code_cannot_sign_in_as_admin(client):
    admin = get_user_model().objects.create_superuser("admin", "admin@example.com")
    client.post("/", {"action": "send", "email": admin.email})
    response = client.post("/", {"action": "verify", "code": "1234"}, follow=True)
    viewer = response.wsgi_request.user
    assert viewer.is_authenticated
    assert viewer != admin
    assert not viewer.is_staff


def test_guest_returns_to_selected_film(client, demo_film, monkeypatch):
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
    assert response.wsgi_request.path == "/profile/card/"
    assert response.wsgi_request.GET["watch"] == second.slug
    assert client.post(f"{film}play/").url == f"/profile/card/?watch={second.slug}"
    setup = ViewerCardSetup.objects.get()
    setup.payment_method_id = "pm_viewer"
    setup.save()
    done = client.post(
        f"/profile/card/?watch={second.slug}",
        {"action": "continue", "generation": setup.generation},
    )
    assert done.url == film
    monkeypatch.setattr(
        "microflix.catalog.playback_media",
        lambda **kwargs: {"playback_id": "fixture", "tokens": {}},
    )
    assert client.post(f"{film}play/").status_code == HTTPStatus.OK


def test_reset_repeats_card_setup_and_ignores_previous_intent(
    client, settings, monkeypatch,
):

    settings.STRIPE_SECRET_KEY = "sk_test_fixture"  # noqa: S105
    staff = get_user_model().objects.create_superuser(
        "puneet", settings.STRIPE_CARD_DEMO_EMAIL,
    )
    client.post("/", {"action": "send", "email": staff.email})
    login = client.post("/", {"action": "verify", "code": "1234"})
    assert login.url == "/profile/card/"
    setup = ViewerCardSetup.objects.get()
    assert setup.viewer != staff
    assert b"Add the Stripe test card" in client.get(login.url).content
    provider = Mock()
    monkeypatch.setattr(
        "microflix.stripe_billing.card_setup.stripe.StripeClient", lambda key: provider,
    )
    api = provider.v1
    api.customers.create.return_value.id = "cus_rehearsal"
    api.setup_intents.create.return_value.id = "seti_rehearsal"
    api.setup_intents.create.return_value.status = "requires_payment_method"
    confirmed = {
        "livemode": False,
        "status": "succeeded",
        "id": "seti_rehearsal",
        "customer": "cus_rehearsal",
        "payment_method": "pm_rehearsal",
    }
    api.setup_intents.confirm.return_value.to_dict.return_value = confirmed
    fields = {"generation": str(setup.generation), "action": "test_visa"}
    assert client.post(login.url, fields).json()["next"] == "/browse/"
    assert client.post(login.url, fields).json()["next"] == "/browse/"
    api.setup_intents.confirm.assert_called_once()
    setup.refresh_from_db()
    assert setup.payment_method_id == "pm_rehearsal"
    client.post("/logout/")
    client.post("/", {"action": "send", "email": staff.email})
    response = client.post("/", {"action": "verify", "code": "1234"}, follow=True)
    assert b"Nothing due now." in response.content
    setup.refresh_from_db()
    assert not setup.payment_method_id
    assert str(setup.generation) != fields["generation"]
    assert not accept_card(confirmed)
    assert client.post(login.url, fields).status_code == HTTPStatus.CONFLICT
    assert client.get("/").url == login.url
