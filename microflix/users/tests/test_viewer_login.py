import pytest
from django.contrib.auth import get_user_model
from django.core import mail

pytestmark = pytest.mark.django_db


def test_viewer_login_and_logout(client):
    email = "viewer@example.com"
    client.post("/", {"action": "send", "email": email})
    assert mail.outbox[0].to == [email]
    assert "1234" in mail.outbox[0].body

    client.post("/", {"action": "verify", "code": "0000"})
    assert client.get("/browse/").url == "/"
    response = client.post("/", {"action": "verify", "code": "1234"}, follow=True)
    assert response.wsgi_request.path == "/browse/"
    assert response.wsgi_request.user.is_authenticated

    client.post("/logout/")
    assert client.get("/browse/").url == "/"


def test_demo_code_cannot_sign_in_as_admin(client):
    admin = get_user_model().objects.create_superuser("admin", "admin@example.com")
    client.post("/", {"action": "send", "email": admin.email})
    response = client.post("/", {"action": "verify", "code": "1234"}, follow=True)
    viewer = response.wsgi_request.user
    assert viewer.is_authenticated
    assert viewer != admin
    assert not viewer.is_staff
