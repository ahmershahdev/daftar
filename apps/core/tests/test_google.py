from urllib.parse import parse_qs, urlsplit

import pytest
from allauth.account.models import EmailAddress
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.cache import SessionStore
from django.db import IntegrityError, transaction
from django.test import RequestFactory

from apps.core.auth import StaffGoogleAdapter

GOOGLE = {
    "google": {
        "APPS": [{"client_id": "test-client.apps.googleusercontent.com", "secret": "test-secret", "key": ""}],
        "SCOPE": ["openid", "email", "profile"],
        "AUTH_PARAMS": {"prompt": "select_account"},
        "OAUTH_PKCE_ENABLED": True,
    }
}


@pytest.fixture
def google(settings, db):
    settings.GOOGLE_SIGNIN_ENABLED = True
    settings.SOCIALACCOUNT_PROVIDERS = GOOGLE
    settings.GOOGLE_ALLOWED_DOMAINS = []
    return settings


@pytest.fixture
def staff(db):
    return User.objects.create_user("rita", email="Rita@Example.org", password="a-long-test-password")


def request():
    req = RequestFactory().get("/accounts/google/login/callback/")
    req.session = SessionStore()
    req._messages = FallbackStorage(req)
    return req


def google_login(email, verified=True, uid="1234567890"):
    return SocialLogin(
        account=SocialAccount(provider="google", uid=uid, extra_data={"email": email}),
        user=User(email=email),
        email_addresses=[EmailAddress(email=email, verified=verified, primary=True)],
    )


def refused(login, req=None):
    req = req or request()
    with pytest.raises(ImmediateHttpResponse) as caught:
        StaffGoogleAdapter().pre_social_login(req, login)
    assert caught.value.response.url == "/accounts/login/"
    return [str(m) for m in get_messages(req)]


def test_login_page_shows_google_only_when_configured(client, db, settings):
    settings.GOOGLE_SIGNIN_ENABLED = False
    assert "Sign in with Google" not in client.get("/accounts/login/").content.decode()
    settings.GOOGLE_SIGNIN_ENABLED = True
    assert "Sign in with Google" in client.get("/accounts/login/").content.decode()


def test_button_redirects_to_google_with_pkce_and_state(client, google):
    response = client.post("/accounts/google/login/", {"next": "/desk/"})
    assert response.status_code == 302
    url = urlsplit(response.url)
    query = parse_qs(url.query)
    assert url.netloc == "accounts.google.com"
    assert query["client_id"] == ["test-client.apps.googleusercontent.com"]
    assert query["redirect_uri"] == ["http://testserver/accounts/google/login/callback/"]
    assert query["code_challenge_method"] == ["S256"] and query["state"]
    assert query["prompt"] == ["select_account"]


def test_starting_sign_in_needs_a_post(client, google):
    response = client.get("/accounts/google/login/")
    assert response.status_code == 302 and response.url == "/accounts/login/"


def test_verified_address_connects_to_the_existing_account(google, staff):
    login = google_login("rita@example.org")
    StaffGoogleAdapter().pre_social_login(request(), login)
    assert login.user == staff
    assert SocialAccount.objects.get(uid="1234567890").user == staff


def test_unknown_addresses_cannot_sign_up(google, staff):
    assert "No reviewer account" in refused(google_login("stranger@example.org"))[0]
    assert not User.objects.filter(email="stranger@example.org").exists()


def test_unverified_addresses_are_refused(google, staff):
    assert "did not confirm" in refused(google_login("rita@example.org", verified=False))[0]


def test_disabled_accounts_are_refused_and_emails_cannot_be_shared(google, staff):
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.create_user("rita2", email="RITA@example.org")
    staff.is_active = False
    staff.save()
    assert "No reviewer account" in refused(google_login("rita@example.org"))[0]


def test_domain_allow_list(google, staff):
    google.GOOGLE_ALLOWED_DOMAINS = ["ahmershah.dev"]
    assert "not allowed for this email domain" in refused(google_login("rita@example.org"))[0]


def test_a_linked_account_is_refused_once_disabled(google, staff):
    StaffGoogleAdapter().pre_social_login(request(), google_login("rita@example.org"))
    staff.is_active = False
    staff.save()
    linked = SocialLogin(account=SocialAccount.objects.get(uid="1234567890"), user=staff)
    assert "disabled" in refused(linked)[0]


def test_allauth_signup_and_password_pages_are_not_routed(client, db):
    for path in ("/accounts/signup/", "/accounts/password/reset/key/1-x/", "/accounts/email/", "/accounts/3rdparty/"):
        assert client.get(path).status_code == 404


def test_cancelling_returns_to_the_login_page(client, db):
    response = client.get("/accounts/google/cancelled/", follow=True)
    assert response.redirect_chain[-1][0] == "/accounts/login/"
    assert "cancelled" in response.content.decode()


def test_csp_allows_the_redirect_to_google(client, db):
    assert (
        "form-action 'self' https://accounts.google.com"
        in client.get("/accounts/login/").headers["Content-Security-Policy"]
    )
