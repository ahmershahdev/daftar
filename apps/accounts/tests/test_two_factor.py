import re
from unittest import mock

import pytest

from apps.accounts import totp
from apps.accounts.models import AuditEvent, RecoveryCode, TOTPDevice

from .conftest import sign_in

RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"


def test_codes_match_the_rfc_6238_test_vector():
    assert totp._code(RFC_SECRET, 59 // 30) == "287082"
    assert totp._code(RFC_SECRET, 1111111109 // 30) == "081804"


def enable(user):
    secret = totp.new_secret()
    TOTPDevice.objects.create(user=user, secret=secret, confirmed_at="2026-01-01T00:00Z")
    return secret


def current(secret, offset=0):
    return totp._code(secret, totp.now_step() + offset)


def test_a_code_cannot_be_used_twice(member):
    secret = enable(member)
    code = current(secret)
    assert totp.verify(member, code)
    assert not totp.verify(member, code)


def test_setup_turns_on_two_factor_and_shows_recovery_codes(client, member):
    sign_in(client, member)
    page = client.get("/accounts/two-factor/setup/").content.decode()
    assert "<svg" in page and "Turn on two-factor sign-in" in page
    secret = TOTPDevice.objects.get(user=member).secret
    assert current(secret) != "000000"
    response = client.post("/accounts/two-factor/setup/", {"code": current(secret)})
    codes = re.findall(r"<code>([0-9a-f]{8}-[0-9a-f]{8})</code>", response.content.decode())
    assert len(codes) == 10 and totp.is_enabled(member)
    assert RecoveryCode.objects.filter(user=member).count() == 10
    assert not any(c in "".join(RecoveryCode.objects.values_list("code_hash", flat=True)) for c in codes)


def test_sign_in_asks_for_the_code_and_returns_to_the_page(client, member):
    secret = enable(member)
    sign_in(client, member)
    response = client.get("/accounts/security/")
    assert response.headers["Location"] == "/accounts/two-factor/verify/?next=%2Faccounts%2Fsecurity%2F"
    assert client.get("/desk/").headers["Location"].startswith("/accounts/two-factor/verify/")
    wrong = client.post(
        "/accounts/two-factor/verify/?next=/accounts/security/", {"code": "000000", "next": "/accounts/security/"}
    )
    assert "did not match" in wrong.content.decode() or current(secret) == "000000"
    ok = client.post("/accounts/two-factor/verify/", {"code": current(secret), "next": "/accounts/security/"})
    assert ok.headers["Location"] == "/accounts/security/"
    assert client.get("/accounts/security/").status_code == 200


def test_next_cannot_point_to_another_site(client, member):
    secret = enable(member)
    sign_in(client, member)
    response = client.post("/accounts/two-factor/verify/", {"code": current(secret), "next": "https://evil.example/"})
    assert response.headers["Location"] == "/"


def test_recovery_codes_work_once(client, member, django_capture_on_commit_callbacks):
    enable(member)
    codes = totp.new_recovery_codes(member)
    sign_in(client, member)
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post("/accounts/two-factor/verify/", {"code": codes[0]}).status_code == 302
    assert AuditEvent.objects.filter(action="two_factor_verified", data__recovery=True).exists()
    other = client.__class__()
    sign_in(other, member)
    assert "did not match" in other.post("/accounts/two-factor/verify/", {"code": codes[0]}).content.decode()


def test_wrong_codes_are_rate_limited(client, member):
    secret = enable(member)
    sign_in(client, member)
    with mock.patch("apps.accounts.totp.verify", return_value=False):
        for _ in range(5):
            client.post("/accounts/two-factor/verify/", {"code": "123456"})
    response = client.post("/accounts/two-factor/verify/", {"code": current(secret)})
    assert "Too many wrong codes" in response.content.decode()


@pytest.mark.parametrize("required", [True, False])
def test_staff_must_set_up_two_factor_when_required(client, reviewer, settings, required):
    settings.TWO_FACTOR_REQUIRED_FOR_STAFF = required
    sign_in(client, reviewer)
    response = client.get("/desk/")
    if required:
        assert response.headers["Location"] == "/accounts/two-factor/setup/?next=%2Fdesk%2F"
    else:
        assert response.status_code == 200


def test_required_two_factor_cannot_be_turned_off(client, reviewer, settings):
    settings.TWO_FACTOR_REQUIRED_FOR_STAFF = True
    secret = enable(reviewer)
    sign_in(client, reviewer)
    client.post("/accounts/two-factor/verify/", {"code": current(secret)})
    client.post("/accounts/two-factor/disable/", {"code": current(secret, 1)})
    assert totp.is_enabled(reviewer)


def test_htmx_requests_are_redirected_with_a_header(client, member):
    enable(member)
    sign_in(client, member)
    response = client.get("/accounts/security/", HTTP_HX_REQUEST="true")
    assert response.status_code == 204 and response.headers["HX-Redirect"].startswith("/accounts/two-factor/verify/")
