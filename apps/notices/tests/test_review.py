import datetime

import pytest
from django.contrib.auth.models import Permission, User
from django.db import connection, transaction
from django.db.utils import InternalError, ProgrammingError

from apps.notices import review
from apps.notices.models import Notice
from apps.notices.services import StaleEdit

from .factories import make

DONE = Notice.Job.DONE


@pytest.fixture(autouse=True)
def second_person_rule(settings):
    settings.REVIEW_REQUIRE_SECOND_PERSON = True


def user(name, *codenames):
    u = User.objects.create_user(name, password="a-long-test-password")
    u.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
    return User.objects.get(pk=u.pk)


@pytest.fixture
def reviewer(db):
    return user("rita", "add_notice", "change_notice")


@pytest.fixture
def publisher(db):
    return user("paul", "add_notice", "change_notice", "publish_notice")


def draft(issuer, author, **extra):
    notice = make(
        issuer, "Eid holiday", status=Notice.Status.DRAFT, archive_status=DONE, extraction_status=DONE, **extra
    )
    review.record_created(notice, author)
    return notice


def step(notice, key, who, note=""):
    notice.refresh_from_db()
    return review.transition(notice.pk, key, who, notice.version, note)


def test_a_second_person_publishes(issuer, reviewer, publisher):
    notice = draft(issuer, reviewer)
    step(notice, "submit", reviewer)
    published = step(notice, "publish", publisher)
    assert published.status == Notice.Status.PUBLISHED
    assert published.published_at is not None
    actions = list(notice.revisions.values_list("action", "editor_name"))
    assert actions == [("created", "rita"), ("submitted", "rita"), ("published", "paul")]


def test_authors_cannot_publish_their_own_version(settings, issuer, publisher):
    notice = draft(issuer, publisher)
    step(notice, "submit", publisher)
    with pytest.raises(review.ReviewError, match="Someone other than its authors"):
        step(notice, "publish", publisher)
    settings.REVIEW_REQUIRE_SECOND_PERSON = False
    assert step(notice, "publish", publisher).status == Notice.Status.PUBLISHED


def test_a_correction_after_publishing_needs_a_new_reviewer(issuer, reviewer, publisher):
    notice = draft(issuer, reviewer)
    step(notice, "submit", reviewer)
    step(notice, "publish", publisher)
    step(notice, "withdraw", publisher, "Superseded by a corrected circular.")
    step(notice, "restore", publisher, "Withdrawn by mistake.")
    assert Notice.objects.get(pk=notice.pk).status == Notice.Status.PUBLISHED


def test_reviewers_cannot_publish(issuer, reviewer):
    notice = draft(issuer, reviewer)
    step(notice, "submit", reviewer)
    notice.refresh_from_db()
    assert [key for key, _t in review.available(notice, reviewer)] == []
    with pytest.raises(review.ReviewError, match="permission"):
        step(notice, "publish", reviewer)


def test_publishing_waits_for_processing(issuer, reviewer, publisher):
    notice = draft(issuer, reviewer)
    Notice.objects.filter(pk=notice.pk).update(extraction_status=Notice.Job.RUNNING)
    step(notice, "submit", reviewer)
    with pytest.raises(review.ReviewError, match="Wait until"):
        step(notice, "publish", publisher)


@pytest.mark.parametrize("key", ["return", "withdraw"])
def test_returning_and_withdrawing_need_a_reason(issuer, reviewer, publisher, key):
    notice = draft(issuer, reviewer)
    step(notice, "submit", reviewer)
    if key == "withdraw":
        step(notice, "publish", publisher)
    with pytest.raises(review.ReviewError, match="Give a reason"):
        step(notice, key, publisher, "   ")


def test_wrong_state_and_stale_versions_are_rejected(issuer, reviewer, publisher):
    notice = draft(issuer, reviewer)
    with pytest.raises(review.ReviewError, match="no longer in that state"):
        step(notice, "publish", publisher)
    with pytest.raises(StaleEdit):
        review.transition(notice.pk, "submit", reviewer, notice.version - 1)


def test_edit_records_a_field_by_field_diff(issuer, reviewer):
    notice = draft(issuer, reviewer)
    days = [{"name": "Eid", "starts_on": datetime.date(2026, 3, 20), "ends_on": datetime.date(2026, 3, 22)}]
    edited, changed = review.edit(
        notice.pk, reviewer, notice.version, {"title": "Eid ul-Fitr holidays", "scope": notice.scope}, days
    )
    assert changed and edited.title == "Eid ul-Fitr holidays"
    revision = edited.revisions.last()
    assert revision.action == "edited" and revision.version == edited.version
    assert revision.changes["title"] == ["Eid holiday", "Eid ul-Fitr holidays"]
    assert revision.changes["holidays"] == [[], [{"name": "Eid", "starts_on": "2026-03-20", "ends_on": "2026-03-22"}]]
    assert "scope" not in revision.changes
    assert list(edited.holidays.values_list("name", flat=True)) == ["Eid"]

    same, changed = review.edit(notice.pk, reviewer, edited.version, {"title": "Eid ul-Fitr holidays"}, days)
    assert not changed and same.revisions.count() == 2


def test_public_corrections_need_a_note_and_show_without_names(client, issuer, reviewer, publisher):
    notice = draft(issuer, reviewer)
    review.edit(notice.pk, reviewer, Notice.objects.get(pk=notice.pk).version, {"title": "Pre-publication fix"})
    step(notice, "submit", reviewer)
    step(notice, "publish", publisher)
    notice.refresh_from_db()
    fix = {"reference_number": "4-1/2026"}
    with pytest.raises(review.ReviewError, match="Only publishers"):
        review.edit(notice.pk, reviewer, notice.version, fix, note="Added the circular number.")
    with pytest.raises(review.ReviewError, match="Describe the correction"):
        review.edit(notice.pk, publisher, notice.version, fix)
    review.edit(notice.pk, publisher, notice.version, fix, note="Added the circular number.")

    history = review.public_history(notice)
    assert [h["action"] for h in history] == ["published", "edited"]
    assert history[1]["fields"] == ["reference number"]
    page = client.get(notice.get_absolute_url()).content.decode()
    assert "Added the circular number." in page
    changes = page.split('class="notice__history"')[1].split("</ol>")[0]
    assert changes.count("<li>") == 2 and " · title" not in changes
    assert "rita" not in page and "paul" not in page
    api = client.get(f"/api/v1/notices/{notice.public_id}/").json()
    assert [h["action"] for h in api["history"]] == ["published", "edited"]


def test_revisions_are_append_only(issuer, reviewer):
    revision = draft(issuer, reviewer).revisions.get()
    revision.note = "rewritten"
    with pytest.raises(ValueError):
        revision.save()
    with pytest.raises(ValueError):
        revision.delete()
    for sql in ("UPDATE notices_revision SET note = 'x'", "DELETE FROM notices_revision"):
        with pytest.raises((InternalError, ProgrammingError)), transaction.atomic(), connection.cursor() as cur:
            cur.execute(sql)


def test_deleting_an_editor_keeps_their_name_in_history(issuer, reviewer):
    notice = draft(issuer, reviewer)
    reviewer.delete()
    revision = notice.revisions.get()
    assert revision.editor_id is None and revision.editor_name == "rita"


def test_admin_cannot_change_notices(client, issuer):
    admin = User.objects.create_superuser("root", password="a-long-test-password")
    notice = make(issuer, "Eid holiday")
    client.force_login(admin)
    response = client.post(f"/admin/notices/notice/{notice.pk}/change/", {"title": "Changed"})
    assert response.status_code == 403
    assert Notice.objects.get(pk=notice.pk).title == "Eid holiday"


def test_desk_edit_and_status_buttons(client, issuer, reviewer, publisher):
    notice = draft(issuer, reviewer)
    client.force_login(reviewer)
    page = client.get(f"/desk/notices/{notice.public_id}/").content.decode()
    assert "Send for review" in page and ">Publish<" not in page
    edit_page = client.get(f"/desk/notices/{notice.public_id}/edit/")
    assert edit_page.status_code == 200 and 'name="h-TOTAL_FORMS"' in edit_page.content.decode()

    form = {
        "title": "Eid ul-Fitr",
        "issuer": issuer.pk,
        "issued_on": "2026-03-18",
        "scope": "all_government",
        "reference_number": "",
        "source_url": "",
        "text": "",
        "amends_id": "",
        "note": "",
        "version": notice.version,
        "h-TOTAL_FORMS": "1",
        "h-INITIAL_FORMS": "0",
        "h-0-name": "Eid",
        "h-0-starts_on": "2026-03-20",
        "h-0-ends_on": "2026-03-22",
    }
    assert client.post(f"/desk/notices/{notice.public_id}/edit/", form).status_code == 302
    notice.refresh_from_db()
    assert notice.title == "Eid ul-Fitr" and notice.holidays.count() == 1

    stale = client.post(
        f"/desk/notices/{notice.public_id}/edit/", {**form, "title": "Again", "version": notice.version - 1}
    )
    assert "Someone else saved this notice" in stale.content.decode()

    client.post(f"/desk/notices/{notice.public_id}/status/submit/", {"version": notice.version})
    client.force_login(publisher)
    notice.refresh_from_db()
    response = client.post(
        f"/desk/notices/{notice.public_id}/status/publish/", {"version": notice.version}, follow=True
    )
    assert "Done: Publish." in response.content.decode()
    assert Notice.objects.get(pk=notice.pk).status == Notice.Status.PUBLISHED


def test_review_actions_reach_the_audit_log(issuer, reviewer, publisher):
    from apps.accounts.audit import verify_chain
    from apps.accounts.models import AuditEvent

    notice = draft(issuer, reviewer)
    step(notice, "submit", reviewer)
    step(notice, "publish", publisher)
    events = AuditEvent.objects.filter(action__startswith="notice_").order_by("id")
    actions = list(events.values_list("action", "actor_name"))
    assert actions == [("notice_submitted", "rita"), ("notice_published", "paul")]
    assert verify_chain()[0]
