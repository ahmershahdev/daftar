import time
from datetime import timedelta
from unittest import mock

import pytest
from django.contrib.admin.sites import site
from django.contrib.auth.models import User
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.cache import SessionStore
from django.core import mail
from django.test import RequestFactory
from django.utils import timezone

from apps.accounts import alerts, sessions, signals, totp
from apps.accounts.admin import CreateForm, UserAdmin, UserSessionAdmin
from apps.accounts.models import AuditEvent, EmailCode, RecoveryCode, TOTPDevice, UserSession

from .conftest import PASSWORD, sign_in
from .test_two_factor import current, enable


def admin_request(user):
    request = RequestFactory().post("/admin/")
    request.user = user
    request.session = SessionStore()
    request._messages = FallbackStorage(request)
    request.META["REMOTE_ADDR"] = "203.0.113.9"
    return request


def signed_in_with_two_factor(client, user):
    secret = enable(user)
    client.logout()
    sign_in(client, user)
    client.post("/accounts/two-factor/verify/", {"code": current(secret)})
    return secret


def test_model_labels(member):
    enable(member)
    code = EmailCode.objects.create(
        user=member, purpose="reset", code_hash="x", expires_at=timezone.now() + timedelta(minutes=10)
    )
    record = UserSession.objects.create(user=member, sid="s" * 32, user_agent="Mozilla/5.0 Firefox/150")
    recovery = RecoveryCode.objects.create(user=member, code_hash="x")
    event = AuditEvent.objects.create(action="login", actor_name="rita")
    assert "rita" in str(code) and "Firefox" in str(record) and "rita" in str(member.totp)
    assert "rita" in str(recovery) and str(event).endswith("login rita")


def test_admin_actions_sign_out_and_reset_two_factor(member, admin_user):
    enable(member)
    UserSession.objects.create(user=member, sid="a" * 32)
    user_admin = UserAdmin(User, site)
    assert user_admin.two_factor(member) is True

    user_admin.sign_out_everywhere(admin_request(admin_user), User.objects.filter(pk=member.pk))
    assert not UserSession.objects.filter(user=member).exists()

    user_admin.reset_two_factor(admin_request(admin_user), User.objects.filter(pk=member.pk))
    assert not TOTPDevice.objects.filter(user=member).exists()
    assert AuditEvent.objects.filter(action="two_factor_disabled", target="rita").exists()


def test_admin_session_list_is_read_only_and_signs_out(member, admin_user):
    UserSession.objects.create(user=member, sid="b" * 32)
    session_admin = UserSessionAdmin(UserSession, site)
    request = admin_request(admin_user)
    assert not session_admin.has_add_permission(request) and not session_admin.has_change_permission(request)
    assert "delete_selected" not in session_admin.get_actions(request)
    session_admin.sign_out(request, UserSession.objects.filter(user=member))
    assert not UserSession.objects.exists()


def test_admin_pages_render(client, admin_user, member):
    UserSession.objects.create(user=member, sid="c" * 32)
    AuditEvent.objects.create(action="login", actor_name="rita")
    client.force_login(admin_user)
    for path in ("/admin/auth/user/", "/admin/accounts/usersession/", "/admin/accounts/auditevent/"):
        assert client.get(path).status_code == 200
    event = AuditEvent.objects.first()
    assert client.get(f"/admin/accounts/auditevent/{event.pk}/change/").status_code == 200


def test_admin_create_form_rejects_a_taken_email(member):
    form = CreateForm(
        data={
            "username": "other",
            "email": "RITA@example.org",
            "password1": "x9!Kq-long-pass",
            "password2": "x9!Kq-long-pass",
        }
    )
    assert not form.is_valid() and "email" in form.errors


def test_admin_change_form_keeps_a_free_email(member):
    from apps.accounts.admin import ChangeForm
    from apps.accounts.forms import validate_unique_email

    form = ChangeForm(
        instance=member, data={"username": "rita", "email": " rita@example.org ", "date_joined": member.date_joined}
    )
    form.is_valid()
    assert "email" not in form.errors and form.cleaned_data["email"] == "rita@example.org"
    assert validate_unique_email("") is None


def test_activity_is_recorded_after_a_minute(client, member):
    sign_in(client, member)
    session = client.session
    session["seen_at"] = int(time.time()) - 120
    session.save()
    client.get("/accounts/security/")
    assert client.session["seen_at"] > int(time.time()) - 5


def test_privilege_alert_goes_to_admins(member, settings, django_capture_on_commit_callbacks):
    settings.ADMINS = [("Admin", "admin@example.org")]
    with django_capture_on_commit_callbacks(execute=True):
        member.is_staff = True
        member.save()
    assert any("admin@example.org" in m.to for m in mail.outbox)


def test_email_change_is_audited(member):
    member.email = "new@example.org"
    member.save()
    assert AuditEvent.objects.filter(action="email_changed", target="rita").exists()


def test_alert_failures_are_logged_not_raised(member, django_capture_on_commit_callbacks):
    broken = mock.Mock(**{"enqueue.side_effect": RuntimeError("down")})
    with mock.patch.object(alerts, "send_email", broken), django_capture_on_commit_callbacks(execute=True):
        alerts.security_notice(member, "Subject", "Line")
    assert broken.enqueue.called


def test_signals_ignore_missing_requests(member):
    signals.on_login(sender=User, request=None, user=member)
    signals.on_logout(sender=User, request=None, user=member)
    assert signals._method(None) == "password"
    assert signals._method(RequestFactory().get("/accounts/google/login/callback/")) == "google"


def test_session_helpers_handle_odd_input(member):
    assert sessions._network("") == "" and sessions._network("not-an-ip") == ""
    record = UserSession.objects.create(user=member, sid="d" * 32)
    UserSession.objects.filter(pk=record.pk).update(last_seen=timezone.now() - timedelta(minutes=10))
    record.refresh_from_db()
    sessions.touch(record)
    record.refresh_from_db()
    assert (timezone.now() - record.last_seen).total_seconds() < 5


def test_a_session_older_than_the_absolute_limit_ends(client, member, settings):
    sign_in(client, member)
    session = client.session
    session["login_at"] = int(time.time()) - settings.SESSION_COOKIE_AGE - 5
    session.save()
    response = client.get("/accounts/security/")
    assert response.status_code == 302 and "/accounts/login/" in response.url


def test_a_session_without_a_record_is_adopted(client, member):
    client.force_login(member)
    session = client.session
    del session["sid"]
    session.save()
    assert client.get("/accounts/security/").status_code == 200
    assert UserSession.objects.filter(user=member, method="existing").exists()


def test_verify_without_an_account_device_is_false(member):
    assert totp.verify(member, "123456") is False


def test_forgot_form_errors_rerender(client, db):
    response = client.post("/accounts/password/forgot/", {"email": "not-an-email"})
    assert response.status_code == 200 and b"field--error" in response.content


def test_change_password_errors_rerender(client, member):
    sign_in(client, member)
    response = client.post(
        "/accounts/password/change/", {"old_password": "wrong", "new_password1": "a", "new_password2": "b"}
    )
    assert response.status_code == 200 and b"field--error" in response.content


def test_setup_redirects_once_enabled_and_rejects_bad_codes(client, member):
    sign_in(client, member)
    response = client.post("/accounts/two-factor/setup/", {"code": "000000"})
    assert response.status_code == 200 and b"did not match" in response.content
    signed_in_with_two_factor(client, User.objects.create_user("sam", email="sam@example.org", password=PASSWORD))
    assert client.get("/accounts/two-factor/setup/").status_code == 302


def test_verify_page_skips_when_already_verified(client, member):
    sign_in(client, member)
    assert client.get("/accounts/two-factor/verify/").status_code == 302


@pytest.mark.parametrize("action", ["recovery", "reset", "disable"])
def test_two_factor_management_actions(client, member, action, django_capture_on_commit_callbacks):
    secret = signed_in_with_two_factor(client, member)
    TOTPDevice.objects.filter(user=member).update(last_step=0)
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(f"/accounts/two-factor/{action}/", {"code": current(secret, 1)})
    if action == "recovery":
        assert response.status_code == 200 and RecoveryCode.objects.filter(user=member).count() == 10
    else:
        assert not TOTPDevice.objects.filter(user=member).exists()
        assert response.url.endswith("/two-factor/setup/" if action == "reset" else "/security/")


def test_two_factor_management_needs_a_valid_code(client, member):
    signed_in_with_two_factor(client, member)
    response = client.post("/accounts/two-factor/disable/", {"code": "000000"})
    assert response.url.endswith("/security/") and TOTPDevice.objects.filter(user=member).exists()


def test_codes_of_the_wrong_length_never_match():
    assert totp.matching_step(totp.new_secret(), "12 34") is None
