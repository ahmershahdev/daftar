import datetime
import socket

import pytest
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.core.security import safe_http
from apps.notices import extract, services
from apps.notices.models import Country, Issuer, Notice


@pytest.fixture
def issuer(db):
    country = Country.objects.create(code="PK", name="Pakistan")
    return Issuer.objects.create(country=country, name="Cabinet Division", slug="cabinet", kind="cabinet")


@pytest.fixture
def reviewer(db):
    user = User.objects.create_user("reviewer", password="a-long-test-password")
    user.user_permissions.add(*Permission.objects.filter(codename__in=["add_notice", "change_notice"]))
    return user


def catalogue(issuer):
    return {
        "title": "Eid ul-Fitr",
        "issuer": issuer,
        "issued_on": datetime.date(2026, 3, 18),
        "scope": "all_government",
    }


def test_extracts_embedded_pdf_text(pdf_bytes):
    text, method = extract.extract(pdf_bytes, "application/pdf")
    assert method == "pdf_text"
    assert "Eid ul-Fitr" in text


@pytest.mark.parametrize("host", ["127.0.0.1", "10.0.0.5", "169.254.169.254", "::1", "::ffff:192.168.1.1"])
def test_pinned_backend_refuses_private_addresses(monkeypatch, host):
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(family, socket.SOCK_STREAM, 6, "", (host, 80))])
    with pytest.raises(safe_http.FetchError, match="private"):
        safe_http.PinnedBackend().connect_tcp("rebind.example", 80)


def test_redirect_hops_are_rechecked(monkeypatch):
    calls = []

    def fake_check(url):
        calls.append(url)
        if "internal" in url:
            raise safe_http.FetchError("The link points to a private or reserved address.")

    class FakeResponse:
        is_redirect = True
        headers = {"location": "http://internal.example/secret"}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    class FakeClient:
        def stream(self, method, url):
            return FakeResponse()

    monkeypatch.setattr(safe_http, "check_url", fake_check)
    with pytest.raises(safe_http.FetchError):
        safe_http._follow(FakeClient(), "https://public.example/notice.pdf", 10_000, None)
    assert calls == ["https://public.example/notice.pdf", "http://internal.example/secret"]


@pytest.mark.django_db
def test_ingest_url_runs_checks_archive_and_extraction(
    monkeypatch, issuer, pdf_bytes, django_capture_on_commit_callbacks
):
    monkeypatch.setattr(
        safe_http,
        "fetch",
        lambda url, **kw: safe_http.Fetched(url=url, content=pdf_bytes, content_type="application/pdf"),
    )
    with django_capture_on_commit_callbacks(execute=True):
        notice, created = services.ingest_url("https://gov.example/circulars/eid-2026.pdf", **catalogue(issuer))
    notice.refresh_from_db()
    assert created
    assert notice.document.name.endswith(".pdf") and notice.mime_type == "application/pdf"
    assert notice.archive_status == Notice.Job.DONE and notice.wayback_url.startswith("https://web.archive.org/")
    assert notice.extraction_status == Notice.Job.DONE and "Eid ul-Fitr" in notice.text
    assert notice.scan_result == "skipped"


@pytest.mark.django_db
def test_ingest_url_rejects_html(monkeypatch, issuer):
    monkeypatch.setattr(
        safe_http, "fetch", lambda url, **kw: safe_http.Fetched(url=url, content=b"<html>", content_type="text/html")
    )
    with pytest.raises(safe_http.FetchError):
        services.ingest_url("https://gov.example/page", **catalogue(issuer))


@pytest.mark.django_db
def test_upload_without_source_skips_archive(issuer, pdf_bytes, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        notice, _ = services.ingest(SimpleUploadedFile("c.pdf", pdf_bytes), **catalogue(issuer))
    notice.refresh_from_db()
    assert notice.archive_status == Notice.Job.SKIPPED


@pytest.mark.django_db
def test_job_cannot_be_claimed_twice(issuer, pdf_bytes):
    from apps.notices.tasks import _claim

    notice, _ = services.ingest(SimpleUploadedFile("c.pdf", pdf_bytes), **catalogue(issuer))
    assert _claim(notice.pk, "extraction_status") == 1
    assert _claim(notice.pk, "extraction_status") == 0


@pytest.mark.django_db
def test_desk_requires_permission(client, issuer):
    assert client.get("/desk/").status_code == 403
    User.objects.create_user("visitor", password="a-long-test-password")
    client.login(username="visitor", password="a-long-test-password")
    assert client.get("/desk/new/").status_code == 403


@pytest.mark.django_db
def test_reviewer_uploads_and_sees_status(client, reviewer, issuer, pdf_bytes, django_capture_on_commit_callbacks):
    client.force_login(reviewer)
    data = {
        **catalogue(issuer),
        "issuer": issuer.pk,
        "issued_on": "2026-03-18",
        "document": SimpleUploadedFile("e.pdf", pdf_bytes),
    }
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post("/desk/new/", data)
    assert response.status_code == 302
    notice = Notice.objects.get()
    page = client.get(response.url)
    assert notice.sha256 in page.content.decode()
    partial = client.get(response.url, headers={"HX-Request": "true"})
    assert 'id="status"' in partial.content.decode() and "<html" not in partial.content.decode()
    download = client.get(f"/desk/n/{notice.public_id}/document/")
    assert download.headers["Content-Security-Policy"].startswith("sandbox")
    assert "attachment" in download.headers["Content-Disposition"]


@pytest.mark.django_db
def test_form_requires_exactly_one_source(client, reviewer, issuer):
    client.force_login(reviewer)
    response = client.post("/desk/new/", {**catalogue(issuer), "issuer": issuer.pk, "issued_on": "2026-03-18"})
    assert response.status_code == 400
    assert "either a link or a file" in response.content.decode()
