import datetime
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from apps.accounts import audit

from .models import Holiday, Notice, Revision
from .services import StaleEdit

S = Notice.Status
A = Revision.Action

EDITABLE = ("title", "issuer", "issued_on", "scope", "reference_number", "amends", "source_url", "text")
PUBLIC_FIELDS = {
    "title": gettext_lazy("title"),
    "issuer": gettext_lazy("issuer"),
    "issued_on": gettext_lazy("date issued"),
    "scope": gettext_lazy("scope"),
    "reference_number": gettext_lazy("reference number"),
    "amends": gettext_lazy("amended notice"),
    "source_url": gettext_lazy("source link"),
    "text": gettext_lazy("text"),
    "holidays": gettext_lazy("holidays"),
}


class ReviewError(Exception):
    pass


@dataclass(frozen=True)
class Transition:
    action: str
    source: str
    target: str
    permission: str
    label: str
    needs_note: bool = False


TRANSITIONS = {
    "submit": Transition(A.SUBMITTED, S.DRAFT, S.REVIEW, "notices.change_notice", gettext_lazy("Send for review")),
    "return": Transition(
        A.RETURNED, S.REVIEW, S.DRAFT, "notices.publish_notice", gettext_lazy("Send back to draft"), needs_note=True
    ),
    "publish": Transition(A.PUBLISHED, S.REVIEW, S.PUBLISHED, "notices.publish_notice", gettext_lazy("Publish")),
    "withdraw": Transition(
        A.WITHDRAWN, S.PUBLISHED, S.WITHDRAWN, "notices.publish_notice", gettext_lazy("Withdraw"), needs_note=True
    ),
    "restore": Transition(
        A.RESTORED, S.WITHDRAWN, S.PUBLISHED, "notices.publish_notice", gettext_lazy("Restore"), needs_note=True
    ),
}


def _plain(value):
    if isinstance(value, Notice):
        return str(value.public_id)
    if hasattr(value, "pk"):
        return value.pk
    if isinstance(value, datetime.date):
        return value.isoformat()
    return value


def _holidays(rows):
    return [
        {"name": h["name"], "starts_on": _plain(h["starts_on"]), "ends_on": _plain(h["ends_on"])}
        for h in sorted(rows, key=lambda h: (h["starts_on"], h["name"]))
    ]


def _record(notice, action, user, changes=None, note=""):
    return Revision.objects.create(
        notice=notice,
        version=notice.version,
        action=action,
        editor=user if user and user.is_authenticated else None,
        editor_name=user.get_username() if user and user.is_authenticated else "",
        changes=changes or {},
        note=note,
    )


def _locked(notice_id, expected_version):
    notice = Notice.objects.select_for_update().get(pk=notice_id)
    if notice.version != expected_version:
        raise StaleEdit(notice_id)
    return notice


def record_created(notice, user):
    _record(notice, A.CREATED, user)


def available(notice, user):
    """Transitions the user may attempt from the notice's current state."""
    return [(key, t) for key, t in TRANSITIONS.items() if t.source == notice.status and user.has_perm(t.permission)]


def _authors_since_last_publish(notice):
    revisions = notice.revisions.order_by("-version", "-pk")
    authors = set()
    for revision in revisions:
        if revision.action == A.PUBLISHED:
            break
        if revision.action in (A.CREATED, A.EDITED, A.SUBMITTED) and revision.editor_id:
            authors.add(revision.editor_id)
    return authors


def transition(notice_id, key, user, expected_version, note=""):
    t = TRANSITIONS.get(key)
    if t is None:
        raise ReviewError(_("Unknown action."))
    if not user.has_perm(t.permission):
        raise ReviewError(_("You do not have permission to do that."))
    note = note.strip()
    if t.needs_note and not note:
        raise ReviewError(_("Give a reason. It is kept in the notice's history."))
    with transaction.atomic():
        notice = _locked(notice_id, expected_version)
        if notice.status != t.source:
            raise ReviewError(_("This notice is no longer in that state. Reload the page."))
        if key == "publish":
            if notice.archive_status in (Notice.Job.PENDING, Notice.Job.RUNNING) or notice.extraction_status in (
                Notice.Job.PENDING,
                Notice.Job.RUNNING,
            ):
                raise ReviewError(_("Wait until archiving and text extraction have finished."))
            if settings.REVIEW_REQUIRE_SECOND_PERSON and user.pk in _authors_since_last_publish(notice):
                raise ReviewError(_("Someone other than its authors must publish this version."))
        fields = {"status": t.target, "version": F("version") + 1, "updated_at": timezone.now()}
        if t.target == S.PUBLISHED and notice.published_at is None:
            fields["published_at"] = timezone.now()
        Notice.objects.filter(pk=notice.pk).update(**fields)
        notice.refresh_from_db()
        _record(notice, t.action, user, {"status": [t.source, t.target]}, note)
        audit.record(f"notice_{t.action}", actor=user, target=str(notice.public_id), version=notice.version)
    return notice


def edit(notice_id, user, expected_version, fields, holidays=None, note=""):
    """Apply catalogue changes and, when given, replace the holiday list. Returns (notice, changed)."""
    if not user.has_perm("notices.change_notice"):
        raise ReviewError(_("You do not have permission to do that."))
    note = note.strip()
    with transaction.atomic():
        notice = _locked(notice_id, expected_version)
        changes = {}
        for name in EDITABLE:
            if name not in fields:
                continue
            old, new = getattr(notice, name), fields[name]
            if _plain(old) != _plain(new):
                changes[name] = [_plain(old), _plain(new)]
                setattr(notice, name, new)
        if holidays is not None:
            old_days = _holidays(notice.holidays.values("name", "starts_on", "ends_on"))
            new_days = _holidays(holidays)
            if old_days != new_days:
                changes["holidays"] = [old_days, new_days]
        if not changes:
            return notice, False
        if notice.is_public and not user.has_perm("notices.publish_notice"):
            raise ReviewError(_("Only publishers can correct a public notice."))
        if notice.is_public and not note:
            raise ReviewError(_("Describe the correction. It is shown publicly on the notice's page."))
        if "holidays" in changes:
            notice.holidays.all().delete()
            Holiday.objects.bulk_create(Holiday(notice=notice, **h) for h in holidays)
        notice.version = F("version") + 1
        notice.save(update_fields=[*(c for c in changes if c != "holidays"), "version", "updated_at"])
        notice.refresh_from_db()
        _record(notice, A.EDITED, user, changes, note)
    return notice, True


def public_history(notice):
    """What a reader may see: publication and everything after it, without editor names."""
    entries = []
    started = False
    for revision in notice.revisions.order_by("version", "pk"):
        if revision.action == A.PUBLISHED:
            started = True
        if not started or revision.action not in (A.PUBLISHED, A.EDITED, A.WITHDRAWN, A.RESTORED):
            continue
        entries.append(
            {
                "action": revision.action,
                "label": revision.get_action_display(),
                "at": revision.created_at,
                "fields": [str(PUBLIC_FIELDS[f]) for f in revision.changes if f in PUBLIC_FIELDS],
                "note": revision.note,
            }
        )
    return entries
