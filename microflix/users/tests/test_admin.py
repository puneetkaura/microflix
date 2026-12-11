from http import HTTPStatus

from django.urls import reverse

from microflix.users.models import User


def test_admin_can_create_microflix_user(admin_client):
    url = reverse("admin:users_user_add")
    response = admin_client.post(
        url,
        data={
            "username": "test",
            "password1": "My_R@ndom-P@ssw0rd",
            "password2": "My_R@ndom-P@ssw0rd",
        },
    )
    assert response.status_code == HTTPStatus.FOUND
    assert User.objects.filter(username="test").exists()
