import re
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.accounts import codes
from apps.accounts.models import AuditEvent, EmailCode, UserSession

from .conftest import sign_in

NEW = "Brand-new-Passw0rd"
RESET = EmailCode.Purpose.PASSWORD_RESET


def code_from(message):
    return re.search(r"\b(\d{6})\b", message.body).group(1)


def request_code(client, email):
    return client.post("/accounts/password/forgot/", {"email": email})


def reset(client, code, password=NEW):
    return client.post(
        "/accounts/password/reset/", {"code": code, "new_password1": password, "new_password2": password}
    )


def test_unknown_addresses_get_the_same_answer_and_no_email(client, member, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        unknown = request_code(client, "nobody@example.org")
    with django_capture_on_commit_callbacks(execute=True):
        known = request_code(client, "RITA@example.org")
    assert unknown.status_code == known.status_code == 302
    assert unknown.headers["Location"] == known.headers["Location"] == "/accounts/password/reset/"
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["rita@example.org"]
    assert "expires in 10 minutes" in mail.outbox[0].body


def test_codes_are_stored_only_as_hashes(client, member, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        request_code(client, member.email)
    code = code_from(mail.outbox[0])
    record = EmailCode.objects.get(user=member)
    assert code not in record.code_hash and len(record.code_hash) == 64


def test_a_code_resets_the_password_once_and_signs_out_everywhere(client, member, django_capture_on_commit_callbacks):
    other = client.__class__()
    sign_in(other, member)
    assert UserSession.objects.filter(user=member).count() == 1
    with django_capture_on_commit_callbacks(execute=True):
        request_code(client, member.email)
    code = code_from(mail.outbox[-1])
    with django_capture_on_commit_callbacks(execute=True):
        response = reset(client, code)
    assert response.status_code == 302 and response.headers["Location"] == "/accounts/login/"
    member.refresh_from_db()
    assert member.check_password(NEW)
    assert not UserSession.objects.filter(user=member).exists()
    assert other.get("/accounts/security/").status_code == 302
    assert mail.outbox[-1].subject.startswith("Your password was changed")
    assert AuditEvent.objects.filter(action="password_reset", actor=member).exists()

    client.post("/accounts/password/forgot/", {"email": member.email})
    assert "wrong or has expired" in reset(client, code, "Another-Passw0rd!").content.decode()


def test_codes_expire_after_ten_minutes(member):
    code = codes.issue(member, RESET)
    EmailCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert not codes.consume(member, RESET, code)


def test_five_wrong_guesses_kill_the_code(member):
    code = codes.issue(member, RESET)
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    for _ in range(5):
        assert not codes.consume(member, RESET, wrong)
    assert not codes.consume(member, RESET, code)


def test_a_new_code_replaces_the_old_one(member):
    first = codes.issue(member, RESET)
    second = codes.issue(member, RESET)
    assert not codes.consume(member, RESET, first) or first == second
    assert codes.consume(member, RESET, second)
    assert not codes.consume(member, RESET, second)


def test_codes_are_random_six_digit_numbers(member):
    issued = {codes.issue(member, RESET) for _ in range(30)}
    assert all(re.fullmatch(r"\d{6}", c) for c in issued) and len(issued) > 25


def test_weak_new_passwords_are_refused(client, member):
    code = codes.issue(member, RESET)
    session = client.session
    session["reset_email"] = member.email
    session.save()
    for weak in ("short1!", "lowercaseonly", "abcdefgh1234"):
        assert reset(client, code, weak).status_code == 200
    member.refresh_from_db()
    assert not member.check_password("abcdefgh1234")


@pytest.mark.parametrize("password", ["Mixed-Case-123", "a long passphrase about tea"])
def test_strong_passwords_pass(password):
    from django.contrib.auth.password_validation import validate_password

    validate_password(password)


def test_reset_page_needs_a_request_first(client, db):
    assert client.get("/accounts/password/reset/").headers["Location"] == "/accounts/password/forgot/"
