import datetime

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.notices.models import Country, Holiday, Issuer, Notice
from apps.notices.search import PAGE_SIZE

from .factories import make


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


def holiday(notice, name, start, end=None):
    return Holiday.objects.create(notice=notice, name=name, starts_on=start, ends_on=end or start)


def test_notice_list_is_public_cacheable_and_cross_origin(client, issuer):
    make(issuer, "Eid holiday", reference_number="4-1/2026")
    make(issuer, "Draft", status=Notice.Status.DRAFT)
    response = client.get("/api/v1/notices/")
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "*"
    assert response.headers["Cross-Origin-Resource-Policy"] == "cross-origin"
    assert response.headers["Cache-Control"] == "public, max-age=300"
    body = response.json()
    assert [n["title"] for n in body["results"]] == ["Eid holiday"]
    assert body["results"][0]["issuer"] == {"id": issuer.pk, "name": "Cabinet Division", "country": "PK"}
    assert body["next"] is None


def test_notice_list_searches_and_filters_like_the_register(client, issuer, ae_issuer):
    make(issuer, "Eid ul-Fitr holiday")
    make(ae_issuer, "عطلة عيد الفطر")
    make(ae_issuer, "National Day")
    titles = lambda **q: [n["title"] for n in client.get("/api/v1/notices/", q).json()["results"]]  # noqa: E731
    assert titles(q="eid") == ["Eid ul-Fitr holiday"]
    assert titles(q="عید") == ["عطلة عيد الفطر"]
    assert set(titles(country="AE")) == {"عطلة عيد الفطر", "National Day"}


def test_notice_list_pages_with_an_absolute_next_link(client, issuer):
    for i in range(PAGE_SIZE + 3):
        make(issuer, f"Holiday {i}")
    first = client.get("/api/v1/notices/", {"country": "PK"}).json()
    assert first["next"].startswith("http://localhost:8000/api/v1/notices/?country=PK&cursor=")
    second = client.get(first["next"].removeprefix("http://localhost:8000")).json()
    assert len(first["results"]) == PAGE_SIZE and len(second["results"]) == 3
    assert second["next"] is None


def test_invalid_query_returns_field_errors(client, db):
    response = client.get("/api/v1/notices/", {"issued_from": "yesterday"})
    assert response.status_code == 400
    assert response.json()["fields"]["issued_from"] == ["Enter a valid date."]


def test_notice_detail_includes_proof_holidays_and_amendments(client, issuer):
    original = make(issuer, "Eid holidays", text="Offices closed.", mime_type="application/pdf")
    holiday(original, "Eid ul-Fitr", datetime.date(2026, 3, 20), datetime.date(2026, 3, 22))
    later = make(issuer, "Eid holidays extended", amends=original, issued_on=datetime.date(2026, 3, 19))
    make(issuer, "Draft correction", amends=original, status=Notice.Status.DRAFT)

    body = client.get(f"/api/v1/notices/{original.public_id}/").json()
    assert body["sha256"] == original.sha256
    assert body["document_url"] == f"http://localhost:8000/notices/{original.public_id}/document/"
    assert body["holidays"] == [{"name": "Eid ul-Fitr", "starts_on": "2026-03-20", "ends_on": "2026-03-22", "days": 3}]
    assert [a["title"] for a in body["amended_by"]] == ["Eid holidays extended"]
    assert body["text"] == "Offices closed."
    assert client.get(f"/api/v1/notices/{later.public_id}/").json()["amends"]["id"] == str(original.public_id)


def test_unpublished_notice_and_unknown_paths_are_json_404s(client, issuer):
    draft = make(issuer, "Draft", status=Notice.Status.DRAFT)
    for path in (f"/api/v1/notices/{draft.public_id}/", "/api/v1/nothing-here/"):
        response = client.get(path)
        assert response.status_code == 404
        assert response.headers["Content-Type"] == "application/json"
        assert "error" in response.json()


def test_api_is_read_only(client, db):
    assert client.post("/api/v1/notices/").status_code == 405


def test_holidays_for_a_year_flag_superseded_ones(client, issuer, ae_issuer):
    original = make(issuer, "Eid holidays")
    holiday(original, "Eid ul-Fitr", datetime.date(2026, 3, 20), datetime.date(2026, 3, 22))
    holiday(original, "New Year's Eve", datetime.date(2025, 12, 31), datetime.date(2026, 1, 1))
    later = make(issuer, "Eid holidays extended", amends=original)
    holiday(later, "Eid ul-Fitr", datetime.date(2026, 3, 20), datetime.date(2026, 3, 23))
    holiday(make(issuer, "Draft", status=Notice.Status.DRAFT), "Not real", datetime.date(2026, 5, 1))
    holiday(make(ae_issuer, "UAE"), "National Day", datetime.date(2026, 12, 2))
    holiday(make(issuer, "Last year"), "Old", datetime.date(2025, 5, 1))

    body = client.get("/api/v1/holidays/", {"year": 2026, "country": "PK"}).json()
    rows = [(h["name"], h["days"], [s["title"] for s in h["superseded_by"]]) for h in body["results"]]
    assert rows == [
        ("New Year's Eve", 2, ["Eid holidays extended"]),
        ("Eid ul-Fitr", 3, ["Eid holidays extended"]),
        ("Eid ul-Fitr", 4, []),
    ]
    assert client.get("/api/v1/holidays/", {"year": "nope"}).status_code == 400


def test_issuers_list_can_filter_by_country(client, issuer, ae_issuer):
    body = client.get("/api/v1/issuers/", {"country": "ae"}).json()
    assert body["results"] == [
        {"id": ae_issuer.pk, "name": "FAHR", "slug": "fahr", "kind": "civil_service", "country": "AE", "website": None}
    ]


@pytest.mark.parametrize("path", ["/api/v1/notices/", "/api/v1/holidays/?year=2026"])
def test_query_count_does_not_grow_with_results(client, issuer, path):
    def run():
        with CaptureQueriesContext(connection) as ctx:
            assert client.get(path).status_code == 200
        cache.clear()
        return len(ctx)

    def add(n):
        for i in range(n):
            notice = make(issuer, f"Holiday {i}")
            holiday(notice, "Day", datetime.date(2026, 5, 1))
            make(issuer, f"Amendment {i}", amends=notice)

    add(2)
    few = run()
    add(8)
    assert run() == few
