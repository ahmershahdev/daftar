import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .models import EmailCode

SALT = "daftar.accounts.email-code"


def _hash(code_id, code):
    return salted_hmac(SALT, f"{code_id}:{code}", algorithm="sha256").hexdigest()


def issue(user, purpose):
    """Create a new 6-digit code and invalidate every earlier one of the same purpose."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction.atomic():
        EmailCode.objects.filter(user=user, purpose=purpose, used_at__isnull=True).update(used_at=timezone.now())
        record = EmailCode.objects.create(
            user=user,
            purpose=purpose,
            code_hash="pending",
            expires_at=timezone.now() + timedelta(seconds=settings.EMAIL_CODE_TTL),
        )
        record.code_hash = _hash(record.pk, code)
        record.save(update_fields=["code_hash"])
    return code


def consume(user, purpose, code):
    """Spend a code. True only once, within its lifetime, and before too many wrong guesses."""
    code = "".join(ch for ch in str(code) if ch.isdigit())
    with transaction.atomic():
        record = (
            EmailCode.objects.select_for_update()
            .filter(user=user, purpose=purpose, used_at__isnull=True)
            .order_by("-created_at")
            .first()
        )
        if record is None or not record.is_usable:
            return False
        if len(code) == 6 and constant_time_compare(record.code_hash, _hash(record.pk, code)):
            record.used_at = timezone.now()
            record.save(update_fields=["used_at"])
            return True
        EmailCode.objects.filter(pk=record.pk).update(attempts=F("attempts") + 1)
        return False
