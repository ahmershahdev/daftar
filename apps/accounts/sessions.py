import hashlib
import ipaddress
import time

from django.utils import timezone

from apps.core.security.net import client_ip, stored_ip

from .devices import describe
from .models import AuditEvent, UserSession


def _network(ip):
    if not ip:
        return ""
    try:
        prefix = 24 if ipaddress.ip_address(ip).version == 4 else 48
        return str(ipaddress.ip_network(f"{ip}/{prefix}", strict=False))
    except ValueError:
        return ""


def device_key(request):
    """Coarse device identity (browser, system and network) used only to spot sign-ins from somewhere new."""
    label = describe(request.META.get("HTTP_USER_AGENT", ""))
    return hashlib.sha256(f"{label}|{_network(client_ip(request))}".encode()).hexdigest()[:32]


def is_new_device(user, key):
    previous = AuditEvent.objects.filter(actor=user, action="login")
    return previous.exists() and not previous.filter(data__device=key).exists()


def start(request, user, method):
    record = UserSession.objects.create(
        user=user,
        ip=stored_ip(request),
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:300],
        method=method,
    )
    now = int(time.time())
    request.session["sid"] = record.sid
    request.session["login_at"] = now
    request.session["seen_at"] = now
    request.session["otp_ok"] = False
    return record


def current(request):
    sid = request.session.get("sid")
    return UserSession.objects.filter(sid=sid, user=request.user).first() if sid else None


def touch(record):
    if (timezone.now() - record.last_seen).total_seconds() > 300:
        UserSession.objects.filter(pk=record.pk).update(last_seen=timezone.now())


def revoke(user, sid):
    return UserSession.objects.filter(user=user, sid=sid).delete()[0]


def revoke_all(user, keep_sid=None):
    return UserSession.objects.filter(user=user).exclude(sid=keep_sid or "").delete()[0]
