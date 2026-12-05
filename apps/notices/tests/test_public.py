import datetime
import json
import re

import pytest
from django.core.cache import cache

from apps.notices.models import Country, Holiday, Issuer, Notice

from .factories import make


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()


@pytest.fixture
def issuer(db):
    country = Country.objects.create(code="PK", name="Pakistan")
    return Issuer.objects.create(
        country=country, name="Cabinet Division", slug="cabinet", kind="cabinet", website="https://cabinet.gov.pk"
    )


def schema(body):
    raw = re.search(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', body, re.S).group(1)
    return {node["@type"]: node for node in json.loads(raw)["@graph"]}


def test_published_notice_has_a_public_page(client, issuer):
    notice = make(
        issuer, "Public holiday for Eid ul-Fitr", text="The holiday starts on Friday.", reference_number="4-1/2026"
    )
    Holiday.objects.create(
        notice=notice, name="Eid ul-Fitr", starts_on=datetime.date(2026, 3, 20), ends_on=datetime.date(2026, 3, 23)
    )
    response = client.get(f"/notices/{notice.public_id}/")
    body = response.content.decode()
    assert response.status_code == 200
    assert body.count("<h1") == 1
    assert "Public holiday for Eid ul-Fitr" in body
    assert notice.sha256 in body
    assert "<td>4</td>" in body
    assert f'<link rel="canonical" href="http://localhost:8000/notices/{notice.public_id}/">' in body
    document = schema(body)["DigitalDocument"]
    assert document["datePublished"] == "2026-03-18"
    assert document["identifier"][0] == {"@type": "PropertyValue", "propertyID": "SHA-256", "value": notice.sha256}
    assert document["publisher"]["url"] == "https://cabinet.gov.pk"


@pytest.mark.parametrize("status", [Notice.Status.DRAFT, Notice.Status.REVIEW])
def test_unpublished_notices_are_not_public(client, issuer, status):
    notice = make(issuer, "Draft", status=status, content=b"%PDF-1.7")
    assert client.get(f"/notices/{notice.public_id}/").status_code == 404
    assert client.get(f"/notices/{notice.public_id}/document/").status_code == 404


def test_withdrawn_notice_stays_visible_but_unindexed(client, issuer):
    notice = make(issuer, "Withdrawn holiday", status=Notice.Status.WITHDRAWN)
    body = client.get(f"/notices/{notice.public_id}/").content.decode()
    assert "This notice was withdrawn by its issuer." in body
    assert 'content="noindex, follow"' in body


def test_amendments_link_both_ways_and_hide_unpublished_ones(client, issuer):
    original = make(issuer, "Eid holidays")
    later = make(issuer, "Eid holidays extended", amends=original, issued_on=datetime.date(2026, 3, 19))
    make(issuer, "Draft correction", amends=original, status=Notice.Status.DRAFT)

    body = client.get(f"/notices/{original.public_id}/").content.decode()
    assert "A later notice amends this one:" in body
    assert later.get_absolute_url() in body
    assert "Draft correction" not in body

    later_body = client.get(later.get_absolute_url()).content.decode()
    assert original.get_absolute_url() in later_body
    assert schema(later_body)["DigitalDocument"]["isBasedOn"].endswith(original.get_absolute_url())


def test_public_download_is_sandboxed(client, issuer):
    notice = make(issuer, "Eid holiday", content=b"%PDF-1.7 test", mime_type="application/pdf")
    response = client.get(f"/notices/{notice.public_id}/document/")
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == b"%PDF-1.7 test"
    assert response.headers["Content-Security-Policy"] == "sandbox; default-src 'none'"
    assert response.headers["Content-Disposition"].startswith("attachment;")


def test_unsafe_links_are_not_rendered(client, issuer):
    notice = make(issuer, "Eid holiday", source_url="javascript:alert(1)", wayback_url="data:text/html,x")
    body = client.get(notice.get_absolute_url()).content.decode()
    assert "javascript:" not in body
    assert "data:text/html" not in body
    assert "Not archived yet" in body


def test_long_titles_fit_the_meta_limits(client, issuer):
    notice = make(issuer, "Notification regarding public holidays " * 6)
    body = client.get(notice.get_absolute_url()).content.decode()
    title = re.search(r"<title>(.*?)</title>", body).group(1)
    assert len(title) <= 60
    assert title.endswith(" · Daftar")


def test_search_results_link_to_public_pages(client, issuer):
    notice = make(issuer, "Eid holiday")
    body = client.get("/notices/", {"q": "eid"}).content.decode()
    assert f'href="{notice.get_absolute_url()}"' in body


def test_sitemap_lists_published_notices_only(client, issuer):
    published = make(issuer, "Eid holiday")
    draft = make(issuer, "Draft", status=Notice.Status.DRAFT)
    body = client.get("/sitemap.xml").content.decode()
    assert str(published.public_id) in body
    assert str(draft.public_id) not in body
