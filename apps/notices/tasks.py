import logging

from django.db import transaction
from django.tasks import task

from . import extract, wayback
from .models import Notice

log = logging.getLogger(__name__)
Job = Notice.Job


def _claim(notice_id, field):
    """Move a job from pending/failed to running. Only one worker can win, so a job never runs twice at once."""
    return Notice.objects.filter(pk=notice_id, **{f"{field}__in": [Job.PENDING, Job.FAILED]}).update(
        **{field: Job.RUNNING}
    )


@task()
def archive_notice(notice_id):
    if not _claim(notice_id, "archive_status"):
        return
    notice = Notice.objects.only("source_url", "wayback_url").get(pk=notice_id)
    if notice.wayback_url or not notice.source_url:
        Notice.objects.filter(pk=notice_id).update(archive_status=Job.SKIPPED)
        return
    try:
        snapshot = wayback.save(notice.source_url)
    except Exception as exc:
        log.warning("Wayback capture failed for notice %s: %s", notice_id, exc)
        Notice.objects.filter(pk=notice_id).update(archive_status=Job.FAILED, processing_error=f"Archive: {exc}")
        return
    Notice.objects.filter(pk=notice_id).update(archive_status=Job.DONE, wayback_url=snapshot)


@task()
def extract_text(notice_id):
    if not _claim(notice_id, "extraction_status"):
        return
    notice = Notice.objects.only("document", "mime_type").get(pk=notice_id)
    try:
        with notice.document.open("rb") as fh:
            text, method = extract.extract(fh.read(), notice.mime_type)
    except Exception as exc:
        log.exception("Text extraction failed for notice %s", notice_id)
        Notice.objects.filter(pk=notice_id).update(extraction_status=Job.FAILED, processing_error=f"Extract: {exc}")
        return
    Notice.objects.filter(pk=notice_id).update(
        extraction_status=Job.DONE, text=text.replace("\x00", ""), text_method=method
    )


def schedule_processing(notice_id):
    transaction.on_commit(lambda: (archive_notice.enqueue(notice_id), extract_text.enqueue(notice_id)))
