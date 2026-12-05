import datetime
import hashlib
import itertools

import pytest
from django.core.cache import cache

from apps.notices.models import Country, Issuer, Notice
from apps.notices.search import PAGE_SIZE, search
from apps.notices.textfold import FOLD_FROM, fold

_seq = itertools.count()


@pytest.fixture(autouse=True)
def fresh_cache():
    cache.clear()


@pytest.fixture
def pk_issuer(db):
    country = Country.objects.create(code="PK", name="Pakistan")
    return Issuer.objects.create(country=country, name="Cabinet Division", slug="cabinet", kind="cabinet")


@pytest.fixture
def ae_issuer(db):
    country = Country.objects.create(code="AE", name="United Arab Emirates")
    return Issuer.objects.create(country=country, name="FAHR", slug="fahr", kind="civil_service")


def make(issuer, title="Notice", text="", status=Notice.Status.PUBLISHED, **extra):
    n = next(_seq)
    sha = hashlib.sha256(f"{title}{n}".encode()).hexdigest()
    defaults = {"issued_on": datetime.date(2026, 3, 18), "scope": Notice.Scope.ALL_GOVERNMENT}
    return Notice.objects.create(
        title=title,
        text=text,
        issuer=issuer,
        status=status,
        sha256=sha,
        document=f"documents/{sha[:2]}/{sha}.pdf",
        **{**defaults, **extra},
    )


def titles(page):
    return [n.title for n in page.notices]


def test_english_search_stems_and_ranks_title_above_body(pk_issuer):
    make(pk_issuer, "Office timings", text="Offices stay open; the public holidays are listed below.")
    make(pk_issuer, "Public holiday for Eid ul-Fitr")
    make(pk_issuer, "Budget circular", text="Allocation for the fiscal year.")
    assert titles(search({"q": "holidays"})) == ["Public holiday for Eid ul-Fitr", "Office timings"]


def test_only_published_notices_are_searchable(pk_issuer):
    make(pk_issuer, "Eid holiday", status=Notice.Status.DRAFT)
    make(pk_issuer, "Eid holiday", status=Notice.Status.REVIEW)
    make(pk_issuer, "Eid holiday announced")
    assert titles(search({"q": "eid"})) == ["Eid holiday announced"]
    assert titles(search({})) == ["Eid holiday announced"]


def test_urdu_query_finds_text_typed_with_arabic_letters(ae_issuer):
    make(ae_issuer, "Eid notice", text="عطلة عيد الفطر المبارك")
    make(ae_issuer, "Other notice", text="عطلة اليوم الوطني")
    assert titles(search({"q": "عید"})) == ["Eid notice"]


def test_arabic_query_ignores_diacritics_and_hamza_forms(ae_issuer):
    make(ae_issuer, "Eid notice", text="إجازة عِيدِ الأضحى")
    assert titles(search({"q": "اجازة عيد"})) == ["Eid notice"]


def test_arabic_script_query_tolerates_a_typo(ae_issuer):
    make(ae_issuer, "National day", text="عطلة اليوم الوطني للدولة")
    make(ae_issuer, "Eid notice", text="عطلة عيد الفطر")
    assert titles(search({"q": "الوطنيي"})) == ["National day"]


def test_database_folding_matches_python_folding(ae_issuer):
    sample = "Eid " + FOLD_FROM + " ٢٠٢٦ عِيدُ"
    notice = make(ae_issuer, sample)
    stored = Notice.objects.values_list("search_folded", flat=True).get(pk=notice.pk)
    assert stored == fold(f"{sample}  ")


def test_filters_narrow_results(pk_issuer, ae_issuer):
    make(pk_issuer, "Eid PK", issued_on=datetime.date(2026, 3, 18))
    make(pk_issuer, "Eid PK banks", scope=Notice.Scope.BANKS, issued_on=datetime.date(2025, 6, 6))
    make(ae_issuer, "Eid AE", issued_on=datetime.date(2026, 3, 19))
    assert titles(search({"country": pk_issuer.country})) == ["Eid PK", "Eid PK banks"]
    assert titles(search({"issuer": ae_issuer})) == ["Eid AE"]
    assert titles(search({"scope": Notice.Scope.BANKS})) == ["Eid PK banks"]
    window = {"issued_from": datetime.date(2026, 1, 1), "issued_to": datetime.date(2026, 3, 18)}
    assert titles(search(window)) == ["Eid PK"]
    assert titles(search({"sort": "oldest"})) == ["Eid PK banks", "Eid PK", "Eid AE"]


@pytest.mark.parametrize("params", [{}, {"q": "holiday"}, {"sort": "oldest"}])
def test_cursor_pages_cover_every_row_once(pk_issuer, params):
    for i in range(PAGE_SIZE + 5):
        make(pk_issuer, f"Holiday {i}", text="holiday " * (i % 4 + 1), issued_on=datetime.date(2026, 1, 1 + i % 3))
    first = search(params)
    assert len(first.notices) == PAGE_SIZE and first.next_cursor
    second = search(params, first.next_cursor)
    assert len(second.notices) == 5 and second.next_cursor is None
    seen = [n.pk for n in first.notices + second.notices]
    assert len(set(seen)) == PAGE_SIZE + 5


def test_foreign_or_tampered_cursor_restarts_from_the_first_page(pk_issuer):
    for i in range(PAGE_SIZE + 1):
        make(pk_issuer, f"Holiday {i}")
    cursor = search({}).next_cursor
    assert titles(search({"q": "holiday"}, cursor)) == titles(search({"q": "holiday"}))
    assert titles(search({}, cursor[:-2] + "xx")) == titles(search({}))


def test_page_renders_highlight_and_escapes_document_text(client, pk_issuer):
    make(pk_issuer, "Eid holiday", text="The holiday starts <img src=x onerror=alert(1)> on Monday.")
    body = client.get("/notices/", {"q": "holiday"}).content.decode()
    assert "<img src=x" not in body
    assert "&lt;img src=x onerror=alert(1)&gt;" in body
    assert "<mark>holiday</mark>" in body


def test_only_web_links_are_rendered(client, pk_issuer):
    make(pk_issuer, "Eid holiday", source_url="javascript:alert(1)", wayback_url="https://web.archive.org/web/1/x")
    body = client.get("/notices/").content.decode()
    assert "javascript:" not in body
    assert 'href="https://web.archive.org/web/1/x"' in body


def test_plain_register_is_indexable_but_searches_are_not(client, pk_issuer):
    make(pk_issuer, "Eid holiday")
    assert 'content="index, follow"' in client.get("/notices/").content.decode()
    assert 'content="noindex, follow"' in client.get("/notices/", {"q": "eid"}).content.decode()


def test_invalid_date_range_is_rejected(client, pk_issuer):
    response = client.get("/notices/", {"issued_from": "2026-05-01", "issued_to": "2026-01-01"})
    assert response.status_code == 400
    assert "The end date is before the start date." in response.content.decode()


def test_htmx_requests_get_fragments(client, pk_issuer):
    for i in range(PAGE_SIZE + 1):
        make(pk_issuer, f"Holiday {i}")
    results = client.get("/notices/", headers={"HX-Request": "true", "HX-Target": "results"})
    assert "<html" not in results.content.decode()
    assert 'id="results-list"' in results.content.decode()
    assert "HX-Request" in results.headers["Vary"]

    cursor = search({}).next_cursor
    more = client.get("/notices/", {"cursor": cursor}, headers={"HX-Request": "true"}).content.decode()
    assert 'id="results-list"' not in more
    assert more.count('class="result"') == 1
    assert 'id="more" aria-label="More results" hx-swap-oob="true"' in more
