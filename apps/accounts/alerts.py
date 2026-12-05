import logging

from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from .tasks import send_email

log = logging.getLogger(__name__)


def _send(to, subject, lines, *, code=None, action=None):
    context = {
        "subject": subject,
        "lines": lines,
        "code": code,
        "action": action,
        "site_url": settings.SITE_URL,
        "security_url": settings.SITE_URL + "/accounts/security/",
        "sent_at": timezone.now(),
    }
    text = render_to_string("emails/message.txt", context)
    html = render_to_string("emails/message.html", context)

    def enqueue():
        try:
            send_email.enqueue(list(to), f"{subject} · {settings.SITE_NAME}", text, html)
        except Exception:
            log.exception("Could not send security email %r", subject)

    transaction.on_commit(enqueue)


def _to(user):
    return [user.email] if user.email else []


def password_reset_code(user, code):
    with translation.override("en"):
        minutes = settings.EMAIL_CODE_TTL // 60
        _send(
            _to(user),
            _("Your password reset code"),
            [
                _("Someone asked to reset the password for your Daftar account %(username)s.")
                % {"username": user.get_username()},
                _("Enter this code on the reset page. It works once and expires in %(minutes)d minutes.")
                % {"minutes": minutes},
                _("If this was not you, ignore this email. Your password stays the same."),
            ],
            code=code,
        )


def security_notice(user, subject, *lines, admins=False):
    with translation.override("en"):
        lines = [*lines, _("If this was not you, reset your password now and tell an administrator.")]
        if to := _to(user):
            _send(to, subject, lines, action=_("Review your account security"))
        if admins and settings.ADMINS:
            _send([email for _name, email in settings.ADMINS], f"[{user.get_username()}] {subject}", lines)
