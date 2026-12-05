import datetime
import io
import json
import sys
from unittest import mock

import pytest
from django.contrib.admin.sites import site
from django.contrib.auth.models import Permission, User
from django.core.exceptions import ValidationError
from django.core.management import CommandError, call_command
from PIL import Image

from apps.core.security.safe_http import FetchError
from apps.notices import api, extract, extract_worker, og, review, sandbox, search, services, tasks
from apps.notices.admin import NoticeAdmin, NoticeForm, RevisionAdmin
from apps.notices.exports import csl
from apps.notices.forms import HolidayForm, NoticeEditForm
from apps.notices.models import Holiday, Notice, Revision

from .factories import make

D = datetime.date


@pytest.fixture
def staff(db):
    user = User.objects.create_user("ed", password="a-long-test-password", is_staff=True)
    user.user_permissions.add(*Permission.objects.filter(codename__in=["add_notice", "change_notice"]))
    return User.objects.get(pk=user.pk)


@pytest.fixture
def desk(client, staff):
    client.force_login(staff)
    session = client.session
    session["otp_ok"] = True
    session.save()
    return client


EID = D(2026, 5, 26)


def holiday(notice, name="Eid", start=EID, end=None):
    return Holiday.objects.create(notice=notice, name=name, starts_on=start, ends_on=end or start)


def test_model_labels(issuer):
    notice = make(issuer, "Eid holiday")
    day = holiday(notice)
    review.record_created(notice, None)
    assert str(notice) == "Eid holiday" and str(day) == "Eid (2026-05-26)"
    assert str(Revision.objects.get(notice=notice)).endswith("created")


def test_read_only_admins(rf, admin_user):
    request = rf.get("/")
    request.user = admin_user
    revisions = RevisionAdmin(Revision, site)
    assert not any(
        (
            revisions.has_add_permission(request),
            revisions.has_change_permission(request),
            revisions.has_delete_permission(request),
        )
    )
    assert NoticeAdmin(Notice, site).has_delete_permission(request) is False
    from apps.notices.admin import HolidayInline

    inline = HolidayInline(Notice, site)
    assert not any(
        (
            inline.has_add_permission(request),
            inline.has_change_permission(request),
            inline.has_delete_permission(request),
        )
    )


def test_admin_form_rejects_a_duplicate_file(issuer, pdf_bytes):
    from django.core.files.uploadedfile import SimpleUploadedFile

    first = services.ingest(SimpleUploadedFile("a.pdf", pdf_bytes, "application/pdf"), **fields(issuer))[0]
    form = NoticeForm(
        data={
            "title": "Copy",
            "issuer": issuer.pk,
            "issued_on": "2026-05-22",
            "scope": "all_government",
            "status": "draft",
        },
        files={"document": SimpleUploadedFile("b.pdf", pdf_bytes, "application/pdf")},
    )
    assert not form.is_valid() and "already archived" in str(form.errors["document"])
    fresh = NoticeForm(
        data={
            "title": "New",
            "issuer": issuer.pk,
            "issued_on": "2026-05-22",
            "scope": "all_government",
            "status": "draft",
        },
        files={"document": SimpleUploadedFile("c.pdf", pdf_bytes + b" ", "application/pdf")},
    )
    fresh.is_valid()
    assert "document" not in fresh.errors and len(fresh.instance.sha256) == 64 and first.pk


def fields(issuer):
    return {"title": "Eid", "issuer": issuer, "issued_on": D(2026, 5, 22), "scope": "all_government"}


def test_holiday_api_filters_by_scope_and_caps_results(client, issuer, monkeypatch):
    notice = make(issuer, scope=Notice.Scope.BANKS)
    holiday(notice)
    holiday(notice, "Second", D(2026, 5, 27))
    body = client.get("/api/v1/holidays/", {"year": 2026, "scope": "banks"}).json()
    assert len(body["results"]) == 2
    monkeypatch.setattr(api, "HOLIDAY_LIMIT", 1)
    assert client.get("/api/v1/holidays/", {"year": 2026}).status_code == 400


def test_citation_includes_the_reference_number(issuer):
    item = csl(make(issuer, reference_number="ECD/2026-38"), D(2026, 12, 6))
    assert item["number"] == "ECD/2026-38"


def test_edit_form_amends_rules(issuer):
    target = make(issuer, "Original")
    later = make(issuer, "Later", amends=target)
    form = NoticeEditForm(instance=later)
    assert form.initial["amends_id"] == target.public_id

    def amends(value):
        bound = NoticeEditForm(instance=later, data={"amends_id": value})
        bound.is_valid()
        return bound.errors.get("amends_id")

    assert "cannot amend itself" in str(amends(later.public_id))
    assert "No notice" in str(amends("00000000-0000-4000-8000-000000000000"))
    assert amends(target.public_id) is None


def test_holiday_form_rejects_reversed_dates(db):
    form = HolidayForm(data={"name": "Eid", "starts_on": "2026-05-28", "ends_on": "2026-05-26"})
    assert not form.is_valid() and "ends_on" in form.errors


def test_preview_card_variants(issuer):
    long = make(issuer, ("A very long title " * 20)[:300], status=Notice.Status.WITHDRAWN)
    holiday(long, "عید الاضحیٰ", D(2026, 12, 31), D(2027, 1, 2))
    holiday(long, "Second", D(2027, 1, 3))
    single = make(issuer, "Single day")
    holiday(single, "Independence Day", D(2026, 8, 14))
    for notice in (long, single):
        with Image.open(io.BytesIO(og.render(notice))) as img:
            assert img.size == (1200, 630)
    assert og._holiday_line([]) == ""
    one = [holiday(single, "عید", D(2026, 3, 1), D(2026, 3, 1))]
    assert og._holiday_line(one).startswith("Holiday")


def test_review_helpers(issuer, staff):
    notice = make(issuer)
    assert review._plain(notice) == str(notice.public_id)
    assert review._plain(issuer) == issuer.pk and review._plain(D(2026, 1, 1)) == "2026-01-01"
    with pytest.raises(review.ReviewError, match="Unknown"):
        review.transition(notice.pk, "teleport", staff, notice.version)
    nobody = User.objects.create_user("nobody")
    with pytest.raises(review.ReviewError, match="permission"):
        review.edit(notice.pk, nobody, notice.version, {})


def test_authors_since_publish_stop_at_the_last_publication(issuer, staff):
    notice = make(issuer)
    Revision.objects.create(notice=notice, version=1, action=Revision.Action.CREATED, editor=staff)
    Revision.objects.create(notice=notice, version=2, action=Revision.Action.PUBLISHED, editor=staff)
    Revision.objects.create(notice=notice, version=3, action=Revision.Action.EDITED, editor=staff)
    assert review._authors_since_last_publish(notice) == {staff.pk}


def test_excerpt_without_a_match_is_escaped():
    assert search._excerpt("<b>Eid</b>", "nothing") == "&lt;b&gt;Eid&lt;/b&gt;"
    assert search._excerpt("", "x") == ""
    assert search._excerpt("Eid <holiday>", "eid") == "<mark>Eid</mark> &lt;holiday&gt;"


def test_reprocess_resets_jobs(issuer, desk, django_capture_on_commit_callbacks):
    notice = make(issuer, archive_status=Notice.Job.FAILED, extraction_status=Notice.Job.FAILED, processing_error="x")
    with mock.patch.object(services, "schedule_processing") as schedule:
        response = desk.post(f"/desk/notices/{notice.public_id}/reprocess/")
    notice.refresh_from_db()
    assert response.status_code == 302 and notice.processing_error == "" and schedule.called


def test_extract_task_skips_jobs_already_claimed(issuer):
    notice = make(issuer, extraction_status=Notice.Job.DONE)
    tasks.extract_text.call(notice.pk)
    notice.refresh_from_db()
    assert notice.extraction_status == Notice.Job.DONE


def test_desk_filters_by_status(issuer, desk):
    make(issuer, "Draft one", status=Notice.Status.DRAFT)
    make(issuer, "Live one")
    page = desk.get("/desk/", {"status": "draft"}).content.decode()
    assert "Draft one" in page and "Live one" not in page


@pytest.mark.parametrize(
    ("error", "text"),
    [(FetchError("The server answered with HTTP 404."), "HTTP 404"), (ValidationError("Bad file"), "Bad file")],
)
def test_new_notice_shows_ingest_errors(issuer, desk, error, text):
    data = {
        "url": "https://www.sbp.org.pk/x.pdf",
        "title": "Eid",
        "issuer": issuer.pk,
        "issued_on": "2026-05-22",
        "scope": "banks",
    }
    with mock.patch.object(services, "ingest_url", side_effect=error):
        response = desk.post("/desk/new/", data)
    assert response.status_code == 400 and text in response.content.decode()


def edit_data(notice, **extra):
    return {
        "title": notice.title, "issuer": notice.issuer_id, "issued_on": "2026-03-18", "scope": notice.scope,
        "reference_number": "", "source_url": "", "version": notice.version, "note": "",
        "h-TOTAL_FORMS": 0, "h-INITIAL_FORMS": 0, "h-MIN_NUM_FORMS": 0, "h-MAX_NUM_FORMS": 50, **extra,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("error", "text"),
    [(services.StaleEdit(), "Someone else saved"), (review.ReviewError("Needs a note"), "Needs a note")],
)
def test_edit_shows_review_errors(issuer, desk, error, text):
    notice = make(issuer, status=Notice.Status.DRAFT)
    with mock.patch.object(review, "edit", side_effect=error):
        response = desk.post(f"/desk/notices/{notice.public_id}/edit/", edit_data(notice, title="Changed"))
    assert response.status_code == 400 and text in response.content.decode()


@pytest.mark.parametrize(
    ("data", "error", "text"),
    [
        ({}, None, "incomplete"),
        ({"version": 1}, services.StaleEdit(), "changed this notice first"),
        ({"version": 1}, review.ReviewError("Not allowed"), "Not allowed"),
    ],
)
def test_status_change_errors_are_flashed(issuer, desk, data, error, text):
    notice = make(issuer, status=Notice.Status.DRAFT)
    with mock.patch.object(review, "transition", side_effect=error):
        response = desk.post(f"/desk/notices/{notice.public_id}/status/submit/", data, follow=True)
    assert text in response.content.decode()


def test_sandbox_can_be_turned_off(settings, pdf_bytes):
    settings.EXTRACT_SANDBOX = False
    text, method = sandbox.extract(pdf_bytes, "application/pdf")
    assert method == "pdf_text" and text


def png():
    out = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(out, "PNG")
    return out.getvalue()


def blank_pdf():
    out = io.BytesIO()
    Image.new("RGB", (200, 200), "white").save(out, "PDF")
    return out.getvalue()


def fake_tesseract(returncode=0, stdout=b"OCR TEXT"):
    return mock.patch.object(
        extract.subprocess, "run", return_value=mock.Mock(returncode=returncode, stdout=stdout, stderr=b"oops")
    )


def test_ocr_availability_looks_for_the_binary():
    assert extract.ocr_available("definitely-not-a-real-binary") is False


def test_ocr_paths(monkeypatch):
    monkeypatch.setattr(extract, "ocr_available", lambda tesseract=None: True)
    with fake_tesseract():
        assert extract.extract(blank_pdf(), "application/pdf") == ("OCR TEXT", "ocr")
        assert extract.extract(png(), "image/png") == ("OCR TEXT", "ocr")
    with fake_tesseract(returncode=1):
        assert extract.extract(png(), "image/png") == ("", "none")
    assert extract.extract(b"", "text/plain") == ("", "none")


def test_worker_reads_stdin_and_writes_json(monkeypatch, pdf_bytes, capsys):
    config = {"mime": "application/pdf", "tesseract": "tesseract", "languages": "eng", "max_pages": 5}
    monkeypatch.setattr(sys, "argv", ["worker", json.dumps(config)])
    monkeypatch.setattr(sys, "stdin", mock.Mock(buffer=io.BytesIO(pdf_bytes)))
    extract_worker.main()
    assert json.loads(capsys.readouterr().out)["method"] == "pdf_text"


def test_seed_commands(settings, db):
    call_command("seed_issuers")
    call_command("seed_issuers")
    from apps.notices.models import Issuer

    assert Issuer.objects.exists()
    with pytest.raises(CommandError, match="DEBUG"):
        call_command("seed_demo")
    settings.DEBUG = True
    call_command("seed_demo")
    call_command("seed_demo")
    assert Notice.objects.filter(title__startswith="[Sample]").count() == 8


def test_long_lines_are_clipped_with_an_ellipsis():
    from PIL import ImageDraw

    draw = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    font = og._font("instrument-serif-latin-400-normal.woff2", 40)
    assert og._clip(draw, "Short", font, 1000) == "Short"
    clipped = og._clip(draw, "A holiday notice with far too many words to fit, really", font, 200)
    assert clipped.endswith("…") and draw.textlength(clipped, font=font) <= 200
