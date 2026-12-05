import datetime
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection

from apps.notices.models import Country, Issuer, Notice
from apps.notices.services import StaleEdit, ingest, update_notice

PDF = b"%PDF-1.7\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


@pytest.fixture
def issuer(db, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    country = Country.objects.create(code="PK", name="Pakistan")
    return Issuer.objects.create(country=country, name="Cabinet Division", slug="cabinet", kind="cabinet")


def fields(issuer):
    return {
        "title": "Eid ul-Fitr",
        "issuer": issuer,
        "issued_on": datetime.date(2026, 3, 18),
        "scope": "all_government",
    }


def test_ingest_is_idempotent(issuer):
    first, created = ingest(SimpleUploadedFile("a.pdf", PDF), **fields(issuer))
    second, created_again = ingest(SimpleUploadedFile("b.pdf", PDF), **fields(issuer))
    assert created and not created_again
    assert first.pk == second.pk
    assert first.document.name.endswith(f"{first.sha256}.pdf")


def test_contact_is_encrypted_at_rest(issuer):
    notice, _ = ingest(SimpleUploadedFile("a.pdf", PDF), submitter_contact="me@example.org", **fields(issuer))
    with connection.cursor() as cur:
        cur.execute("SELECT submitter_contact FROM notices_notice WHERE id = %s", [notice.pk])
        raw = cur.fetchone()[0]
    assert "example.org" not in raw
    assert Notice.objects.get(pk=notice.pk).submitter_contact == "me@example.org"


def test_optimistic_lock_rejects_stale_edit(issuer):
    notice, _ = ingest(SimpleUploadedFile("a.pdf", PDF), **fields(issuer))
    update_notice(notice.pk, 1, title="Edited once")
    with pytest.raises(StaleEdit):
        update_notice(notice.pk, 1, title="Edited from a stale form")
    assert Notice.objects.get(pk=notice.pk).version == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_ingest_creates_one_row(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    country = Country.objects.create(code="AE", name="United Arab Emirates")
    issuer = Issuer.objects.create(country=country, name="FAHR", slug="fahr", kind="civil_service")

    def run(i):
        try:
            return ingest(SimpleUploadedFile(f"{i}.pdf", PDF), **fields(issuer))[1]
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=6) as pool:
        created = list(pool.map(run, range(6)))
    assert created.count(True) == 1
    assert Notice.objects.count() == 1
