from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.db.models import F

from apps.core.security import safe_http
from apps.core.security.uploads import SafeUploadValidator, sha256, sniff

from .models import Notice
from .tasks import schedule_processing

EXTENSION_FOR = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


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
    upload.seek(0)
    head = upload.read(16)
    upload.seek(0)
    notice = Notice(
        sha256=digest, mime_type=sniff(head) or "", scan_result=getattr(upload, "scan_result", ""), **fields
    )
    notice.document.save(upload.name, upload, save=False)
    try:
        with transaction.atomic():
            notice.save(force_insert=True)
            schedule_processing(notice.pk)
    except IntegrityError:
        notice.document.delete(save=False)
        return Notice.objects.get(sha256=digest), False
    return notice, True


def ingest_url(url, **fields):
    """Fetch a public document, run the full upload checks on it, then ingest it."""
    fetched = safe_http.fetch(url, allowed_types=settings.FETCH_ALLOWED_TYPES)
    mime = sniff(fetched.content[:16])
    if mime is None:
        raise safe_http.FetchError("The link did not return a PDF or image.")
    stem = unquote(urlsplit(fetched.url).path.rsplit("/", 1)[-1]).rsplit(".", 1)[0] or "notice"
    upload = SimpleUploadedFile(f"{stem[:80]}.{EXTENSION_FOR[mime]}", fetched.content, content_type=mime)
    SafeUploadValidator()(upload)
    return ingest(upload, source_url=url, **fields)


def update_notice(notice_id, expected_version, **changes):
    """Optimistic concurrency: the UPDATE only matches if nobody saved in between."""
    with transaction.atomic():
        updated = Notice.objects.filter(pk=notice_id, version=expected_version).update(
            version=F("version") + 1, **changes
        )
        if not updated:
            raise StaleEdit(notice_id)
    return Notice.objects.get(pk=notice_id)


def reprocess(notice_id):
    Notice.objects.filter(pk=notice_id).update(
        archive_status=Notice.Job.PENDING, extraction_status=Notice.Job.PENDING, processing_error=""
    )
    schedule_processing(notice_id)
