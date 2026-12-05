import pytest
from django.contrib.auth.models import Permission, User

PASSWORD = "Old-Passw0rd-long"


@pytest.fixture
def member(db):
    return User.objects.create_user("rita", email="rita@example.org", password=PASSWORD)


@pytest.fixture
def reviewer(db):
    user = User.objects.create_user("paul", email="paul@example.org", password=PASSWORD)
    user.user_permissions.add(*Permission.objects.filter(codename__in=["add_notice", "change_notice"]))
    return User.objects.get(pk=user.pk)


def sign_in(client, user, password=PASSWORD):
    response = client.post("/accounts/login/", {"username": user.username, "password": password})
    assert response.status_code == 302, response.content.decode()[:500]
    return response
