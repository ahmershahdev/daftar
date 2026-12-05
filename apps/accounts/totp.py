import base64
import hashlib
import hmac
import io
import secrets
import struct
import time
from urllib.parse import quote, urlencode

import segno
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .models import RecoveryCode, TOTPDevice

STEP = 30
DIGITS = 6
DRIFT = 1
RECOVERY_SALT = "daftar.accounts.recovery-code"


def new_secret():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _code(secret, step):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    # RFC 6238 and every authenticator app use HMAC-SHA1; HMAC keeps it secure despite SHA-1's collision weakness.
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()  # NOSONAR
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 10**DIGITS:0{DIGITS}d}"


def now_step():
    return int(time.time() // STEP)


def matching_step(secret, code, last_step=0):
    code = "".join(ch for ch in str(code) if ch.isdigit())
    if len(code) != DIGITS:
        return None
    current = now_step()
    for step in range(current - DRIFT, current + DRIFT + 1):
        # A step at or before the last accepted one is a replay of a code already used.
        if step > last_step and constant_time_compare(_code(secret, step), code):
            return step
    return None


def verify(user, code):
    with transaction.atomic():
        device = TOTPDevice.objects.select_for_update().filter(user=user, confirmed_at__isnull=False).first()
        if device is None:
            return False
        step = matching_step(device.secret, code, device.last_step)
        if step is None:
            return False
        device.last_step = step
        device.save(update_fields=["last_step"])
        return True


def provisioning_uri(user, secret):
    label = quote(f"{settings.SITE_NAME}:{user.get_username()}")
    query = urlencode({"secret": secret, "issuer": settings.SITE_NAME, "digits": DIGITS, "period": STEP})
    return f"otpauth://totp/{label}?{query}"


def qr_data_uri(uri):
    buffer = io.BytesIO()
    segno.make(uri, error="m").save(
        buffer, kind="svg", xmldecl=False, svgns=True, scale=5, border=2, dark="#181612", light="#ffffff"
    )
    return "data:image/svg+xml;base64," + base64.b64encode(buffer.getvalue()).decode()


def is_enabled(user):
    return TOTPDevice.objects.filter(user=user, confirmed_at__isnull=False).exists()


def _recovery_hash(code):
    return salted_hmac(RECOVERY_SALT, code.replace("-", "").lower(), algorithm="sha256").hexdigest()


def new_recovery_codes(user, count=10):
    codes = [f"{secrets.token_hex(4)}-{secrets.token_hex(4)}" for _ in range(count)]
    with transaction.atomic():
        RecoveryCode.objects.filter(user=user).delete()
        RecoveryCode.objects.bulk_create(RecoveryCode(user=user, code_hash=_recovery_hash(c)) for c in codes)
    return codes


def use_recovery_code(user, code):
    updated = RecoveryCode.objects.filter(
        user=user, code_hash=_recovery_hash(code.strip()), used_at__isnull=True
    ).update(used_at=timezone.now())
    return updated == 1


def remaining_recovery_codes(user):
    return RecoveryCode.objects.filter(user=user, used_at__isnull=True).count()
