import csv
import datetime
import io
import json
import xml.etree.ElementTree as ET

import pytest
from django.core.cache import cache

from apps.notices.models import Country, Holiday, Issuer, Notice

from .factories import make

ATOM = "{http://www.w3.org/2005/Atom}"


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()


@pytest.fixture
def issuer(db):
    country = Country.objects.create(code="PK", name="Pakistan")
    return Issuer.objects.create(country=country, name="Cabinet Division", slug="cabinet", kind="cabinet")


@pytest.fixture
def ae_issuer(db):
    country = Country.objects.create(code="AE", name="United Arab Emirates")
    return Issuer.objects.create(country=country, name="FAHR", slug="fahr", kind="civil_service")


def body(response):
    return b"".join(response.streaming_content).decode() if response.streaming else response.content.decode()


def test_atom_feed_lists_published_notices_newest_first(client, issuer):
    first = make(issuer, "Eid holiday")
    Holiday.objects.create(
        notice=first, name="Eid", starts_on=datetime.date(2026, 3, 20), ends_on=datetime.date(2026, 3, 22)
    )
    make(issuer, "National holiday")
    make(issuer, "Draft", status=Notice.Status.DRAFT)

    response = client.get("/notices/feed/")
    assert response.headers["Content-Type"].startswith("application/atom+xml")
    feed = ET.fromstring(response.content)
    entries = feed.findall(f"{ATOM}entry")
    assert [e.findtext(f"{ATOM}title") for e in entries] == ["National holiday", "Eid holiday"]
    eid = entries[1]
    assert eid.findtext(f"{ATOM}id") == f"urn:uuid:{first.public_id}"
    assert eid.find(f"{ATOM}link").get("href") == f"http://testserver/notices/{first.public_id}/"
    assert "Eid: 2026-03-20 to 2026-03-22" in eid.findtext(f"{ATOM}summary")


def test_feed_can_follow_one_country(client, issuer, ae_issuer):
    make(issuer, "Pakistan notice")
    make(ae_issuer, "UAE notice")
    feed = ET.fromstring(client.get("/notices/feed/", {"country": "AE"}).content)
    assert [e.findtext(f"{ATOM}title") for e in feed.findall(f"{ATOM}entry")] == ["UAE notice"]
    assert feed.find(f"{ATOM}link[@rel='self']").get("href").endswith("/notices/feed/?country=AE")
    assert client.get("/notices/feed/", {"country": "XX"}).status_code == 404


def test_csv_export_streams_every_match_and_defuses_formulas(client, issuer, ae_issuer):
    make(issuer, '=HYPERLINK("http://evil")', reference_number="+92")
    make(issuer, "Eid holiday")
    make(ae_issuer, "UAE notice")
    make(issuer, "Draft", status=Notice.Status.DRAFT)

    response = client.get("/notices/export.csv", {"country": "PK"})
    assert response.headers["Content-Disposition"].startswith('attachment; filename="daftar-notices-')
    text = body(response)
    assert text.startswith("﻿")
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    assert sorted(r["title"] for r in rows) == ['\'=HYPERLINK("http://evil")', "Eid holiday"]
    evil = next(r for r in rows if r["title"].startswith("'"))
    assert evil["reference_number"] == "'+92"
    assert evil["url"].startswith("http://localhost:8000/notices/")


def test_json_export_matches_search(client, issuer):
    make(issuer, "Eid holiday", source_url="https://cabinet.gov.pk/eid.pdf")
    make(issuer, "Budget circular")
    rows = json.loads(body(client.get("/notices/export.json", {"q": "eid"})))
    assert [r["title"] for r in rows] == ["Eid holiday"]
    assert rows[0]["source_url"] == "https://cabinet.gov.pk/eid.pdf"


def test_export_rejects_invalid_filters(client, db):
    assert client.get("/notices/export.csv", {"issued_from": "soon"}).status_code == 400
    assert client.get("/notices/export.xml").status_code == 404


def test_bibtex_escapes_special_characters(client, issuer):
    notice = make(issuer, "Banks & offices closed: 100% {holiday}_2026", reference_number="F.4-1/2026")
    text = client.get(f"/notices/{notice.public_id}/cite.bib").content.decode()
    assert text.startswith(f"@misc{{daftar-{notice.sha256[:12]},")
    assert r"title = {Banks \& offices closed: 100\% \{holiday\}\_2026}" in text
    assert "author = {{Cabinet Division}}" in text
    assert f"note = {{No. F.4-1/2026. SHA-256: {notice.sha256}}}" in text


def test_csl_json_citation(client, issuer):
    notice = make(issuer, "Eid holiday", wayback_url="https://web.archive.org/web/1/x")
    response = client.get(f"/notices/{notice.public_id}/cite.json")
    assert response.headers["Content-Type"].startswith("application/vnd.citationstyles.csl+json")
    [item] = response.json()
    assert item["author"] == [{"literal": "Cabinet Division"}]
    assert item["issued"] == {"date-parts": [[2026, 3, 18]]}
    assert item["archive_location"] == "https://web.archive.org/web/1/x"
    assert item["note"] == f"SHA-256: {notice.sha256}"


def test_citations_only_exist_for_public_notices(client, issuer):
    draft = make(issuer, "Draft", status=Notice.Status.DRAFT)
    assert client.get(f"/notices/{draft.public_id}/cite.bib").status_code == 404
    assert client.get("/notices/------------------------------------/cite.bib").status_code == 404


def test_pages_link_to_feed_exports_and_citations(client, issuer):
    notice = make(issuer, "Eid holiday")
    register = client.get("/notices/", {"country": "PK", "q": "eid"}).content.decode()
    assert 'href="/notices/feed/?country=PK"' in register
    assert 'href="/notices/export.csv?country=PK&amp;q=eid"' in register
    assert 'type="application/atom+xml"' in register
    page = client.get(notice.get_absolute_url()).content.decode()
    assert f'href="/notices/{notice.public_id}/cite.bib"' in page
