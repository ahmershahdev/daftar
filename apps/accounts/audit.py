import hashlib
import json

from django.db import connection, transaction

from apps.core.security.net import stored_ip

GENESIS = "0" * 64
# Any constant works; it only has to be the same for every writer of the audit log.
CHAIN_LOCK = 0x44414654


def _digest(prev_hash, event):
    # actor_id is left out because deleting a user empties it; actor_name keeps who it was.
    payload = {
        "created_at": event.created_at.isoformat(),
        "actor_name": event.actor_name,
        "action": event.action,
        "target": event.target,
        "ip": event.ip,
        "data": event.data,
    }
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(f"{prev_hash}|{body}".encode()).hexdigest()


def record(action, *, request=None, actor=None, target="", **data):
    from .models import AuditEvent

    if actor is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
        actor = request.user
    event = AuditEvent(
        actor=actor if actor and actor.pk else None,
        actor_name=getattr(actor, "username", "") or "",
        action=action,
        target=str(target)[:200],
        ip=stored_ip(request) if request is not None else None,
        data=data,
    )
    with transaction.atomic():
        # Serialises writers so two events can never claim the same previous hash.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CHAIN_LOCK])
        last = AuditEvent.objects.order_by("-id").values_list("hash", flat=True).first()
        event.prev_hash = last or GENESIS
        event.hash = _digest(event.prev_hash, event)
        event.save()
    return event


def verify_chain():
    """Return (ok, number_checked, first_bad_id)."""
    from .models import AuditEvent

    prev = GENESIS
    checked = 0
    for event in AuditEvent.objects.order_by("id").iterator(chunk_size=1000):
        if event.prev_hash != prev or _digest(prev, event) != event.hash:
            return False, checked, event.pk
        prev = event.hash
        checked += 1
    return True, checked, None
