from django.db import IntegrityError, transaction
from django.db.models import F

from apps.core.security.uploads import sha256

from .models import Notice


class StaleEdit(Exception):
    """Someone else saved the notice after this editor loaded it."""


def ingest(upload, **fields):
    """Store a document once. Concurrent uploads of the same file resolve to a single row.

    Returns (notice, created).
    """
    digest = sha256(upload)
    existing = Notice.objects.filter(sha256=digest).first()
    if existing:
        return existing, False
    notice = Notice(sha256=digest, **fields)
    notice.document.save(upload.name, upload, save=False)
    try:
        with transaction.atomic():
            notice.save(force_insert=True)
    except IntegrityError:
        notice.document.delete(save=False)
        return Notice.objects.get(sha256=digest), False
    return notice, True


def update_notice(notice_id, expected_version, **changes):
    """Optimistic concurrency: the UPDATE only matches if nobody saved in between."""
    with transaction.atomic():
        updated = Notice.objects.filter(pk=notice_id, version=expected_version).update(
            version=F("version") + 1, **changes
        )
        if not updated:
            raise StaleEdit(notice_id)
    return Notice.objects.get(pk=notice_id)
