from django.urls import reverse

from microflix.users.models import User


def test_profile_update_only_changes_signed_in_user(client, user):
    other = User.objects.create_user(username="other", name="Original")
    client.force_login(user)
    client.post(reverse("users:update"), {"pk": other.pk, "name": "New name"})
    user.refresh_from_db()
    other.refresh_from_db()
    assert user.name == "New name"
    assert other.name == "Original"
