import time

from django.contrib.auth.models import User
from django.core import mail

from apps.accounts.models import AuditEvent, UserSession

from .conftest import PASSWORD, sign_in


def test_signing_in_records_the_browser(client, member):
    client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (Windows NT 10.0) Chrome/140.0 Safari/537.36"
    sign_in(client, member)
    record = UserSession.objects.get(user=member)
    assert record.device == "Chrome on Windows" and record.method == "password"
    assert client.session["sid"] == record.sid
    page = client.get("/accounts/security/").content.decode()
    assert "Chrome on Windows" in page and "This browser" in page


def test_revoking_a_browser_signs_it_out(client, member):
    phone = client.__class__()
    sign_in(phone, member)
    sign_in(client, member)
    phone_sid = phone.session["sid"]
    assert client.post(f"/accounts/sessions/{phone_sid}/sign-out/").status_code == 302
    response = phone.get("/accounts/security/")
    assert response.status_code == 302 and response.headers["Location"].startswith("/accounts/login/")
    assert client.get("/accounts/security/").status_code == 200


def test_other_users_sessions_cannot_be_revoked(client, member):
    other = User.objects.create_user("eve", email="eve@example.org", password=PASSWORD)
    stranger = client.__class__()
    sign_in(stranger, other)
    sign_in(client, member)
    client.post(f"/accounts/sessions/{stranger.session['sid']}/sign-out/")
    assert stranger.get("/accounts/security/").status_code == 200


def test_sign_out_all_others_keeps_this_browser(client, member):
    others = [client.__class__() for _ in range(2)]
    for c in others:
        sign_in(c, member)
    sign_in(client, member)
    client.post("/accounts/sessions/sign-out-others/")
    assert UserSession.objects.filter(user=member).count() == 1
    assert all(c.get("/accounts/security/").status_code == 302 for c in others)


def test_changing_password_signs_out_other_browsers_only(client, member):
    other = client.__class__()
    sign_in(other, member)
    sign_in(client, member)
    data = {"old_password": PASSWORD, "new_password1": "Fresh-Passw0rd-1", "new_password2": "Fresh-Passw0rd-1"}
    assert client.post("/accounts/password/change/", data).status_code == 302
    assert client.get("/accounts/security/").status_code == 200
    assert other.get("/accounts/security/").status_code == 302


def test_disabling_an_account_ends_its_sessions(client, member):
    sign_in(client, member)
    member.is_active = False
    member.save()
    assert not UserSession.objects.filter(user=member).exists()
    assert client.get("/accounts/security/").status_code == 302
    assert AuditEvent.objects.filter(action="user_disabled", target="rita").exists()


def test_idle_sessions_time_out(client, member, settings):
    sign_in(client, member)
    session = client.session
    session["seen_at"] = int(time.time()) - settings.SESSION_IDLE_TIMEOUT - 5
    session.save()
    response = client.get("/accounts/security/", follow=True)
    assert "inactivity" in response.content.decode()


def test_sessions_have_an_absolute_limit(client, member, settings):
    sign_in(client, member)
    session = client.session
    session["login_at"] = int(time.time()) - settings.SESSION_COOKIE_AGE - 5
    session.save()
    assert client.get("/accounts/security/").status_code == 302


def test_a_new_device_triggers_an_alert(client, member, django_capture_on_commit_callbacks):
    client.defaults["HTTP_USER_AGENT"] = "Mozilla/5.0 (Windows NT 10.0) Chrome/140.0"
    with django_capture_on_commit_callbacks(execute=True):
        sign_in(client, member)
    assert mail.outbox == []
    phone = client.__class__(HTTP_USER_AGENT="Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Safari/604.1")
    with django_capture_on_commit_callbacks(execute=True):
        sign_in(phone, member)
    assert [m.subject for m in mail.outbox] == ["New sign-in to your account · Daftar"]
    assert "Safari on iPhone" in mail.outbox[0].body


def test_failed_logins_are_logged_without_the_password(client, member):
    client.post("/accounts/login/", {"username": "rita", "password": "wrong-password-123"})
    event = AuditEvent.objects.get(action="login_failed")
    assert event.target == "rita" and "wrong-password" not in str(event.data)


def test_privilege_changes_alert_the_user(member, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        member.is_staff = True
        member.save()
    assert mail.outbox[0].subject.startswith("Your account access changed")
    assert AuditEvent.objects.filter(action="privileges_changed", target="rita").exists()


def test_emails_are_unique_ignoring_case(db):
    from apps.accounts.admin import CreateForm

    User.objects.create_user("one", email="Same@Example.org")
    form = CreateForm(
        {"username": "two", "email": "same@example.org", "password1": "Mixed-Case-123", "password2": "Mixed-Case-123"}
    )
    assert not form.is_valid() and "already uses this email" in str(form.errors)
