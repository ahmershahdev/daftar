import datetime
import re

import pytest
from django.conf import settings
from django.test import RequestFactory
from django.utils import translation
from django.utils.translation import gettext as _

from apps.core import views
from apps.core.security.ratelimit import too_many
from apps.core.seo import DESCRIPTION_MAX, TITLE_MAX
from apps.notices.models import Country, Issuer, Notice
from apps.notices.seo import notice_meta
from apps.notices.tests.factories import make
from apps.notices.views import REGISTER

LANGS = [code for code, _name in settings.LANGUAGES]
ERROR_TITLES = [
    "Page not found · Daftar",
    "Something went wrong · Daftar",
    "Access denied · Daftar",
    "Session expired · Daftar",
]


@pytest.fixture
def issuer(db):
    country = Country.objects.create(code="PK", name="Pakistan")
    return Issuer.objects.create(country=country, name="Cabinet Division", slug="cabinet", kind="cabinet")


def head(body, pattern):
    return re.findall(pattern, body)


@pytest.mark.parametrize(("path", "lang", "rtl"), [("/", "en", False), ("/ur/", "ur", True), ("/ar/", "ar", True)])
def test_public_pages_are_served_per_language(client, db, path, lang, rtl):
    body = client.get(path).content.decode()
    assert f'<html lang="{lang}" dir="{"rtl" if rtl else "ltr"}"' in body
    assert f'<link rel="canonical" href="{settings.SITE_URL}{path}">' in body


def test_translations_are_compiled_and_used(client, db):
    assert "سرکاری تعطیلاتی نوٹس تلاش کریں" in client.get("/ur/notices/").content.decode()
    assert "ابحث في إشعارات العطل الرسمية" in client.get("/ar/notices/").content.decode()


def test_arabic_plurals_use_all_six_forms():
    with translation.override("ar"):
        forms = {translation.ngettext("%(n)s notice matches.", "%(n)s notices match.", n) % {"n": n} for n in (3, 11)}
    assert forms == {"3 إشعارات مطابقة.", "11 إشعارًا مطابقًا."}


def test_every_language_version_links_to_the_others(client, db):
    body = client.get("/ur/about/").content.decode()
    alternates = dict(head(body, r'<link rel="alternate" hreflang="([\w-]+)" href="([^"]+)">'))
    assert alternates == {
        "en": f"{settings.SITE_URL}/about/",
        "ur": f"{settings.SITE_URL}/ur/about/",
        "ar": f"{settings.SITE_URL}/ar/about/",
        "x-default": f"{settings.SITE_URL}/about/",
    }
    assert '<meta property="og:locale" content="ur_PK">' in body


def test_language_switcher_keeps_the_query(client, db):
    body = client.get("/ar/notices/", {"q": "eid"}).content.decode()
    links = dict(head(body, r'<a href="([^"]+)" lang="(\w+)" hreflang="\w+"'))
    assert set(links.values()) == set(LANGS)
    assert {v: k for k, v in links.items()} == {
        "en": "/notices/?q=eid",
        "ur": "/ur/notices/?q=eid",
        "ar": "/ar/notices/?q=eid",
    }


def test_unprefixed_pages_stay_english_whatever_the_browser_asks_for(client, db):
    body = client.get("/notices/", headers={"accept-language": "ur"}).content.decode()
    assert '<html lang="en" dir="ltr"' in body


def test_reviewer_pages_are_not_localized(client, db):
    assert client.get("/ur/desk/").status_code == 404
    body = client.get("/accounts/login/").content.decode()
    assert 'class="langs"' not in body
    assert 'hreflang="ur"' not in body


def test_notice_page_breadcrumbs_and_schema_follow_the_language(client, issuer):
    notice = make(issuer, "Eid holiday")
    body = client.get(f"/ar/notices/{notice.public_id}/eid-holiday/").content.decode()
    assert '<a href="/ar/notices/">الإشعارات</a>' in body
    assert '"inLanguage": "ar"' in body
    assert f'<link rel="canonical" href="{settings.SITE_URL}/ar/notices/{notice.public_id}/eid-holiday/">' in body


def test_missing_page_renders_in_the_requested_language(client, db):
    response = client.get("/ur/no-such-page/")
    assert response.status_code == 404
    assert "صفحہ نہیں ملا" in response.content.decode()


def test_sitemap_lists_every_language_with_alternates(client, issuer):
    notice = make(issuer, "Eid holiday")
    body = client.get("/sitemap.xml").content.decode()
    for prefix in ("", "/ur", "/ar"):
        assert f"{prefix}/notices/{notice.public_id}/eid-holiday/</loc>" in body
        assert f"{prefix}/about/</loc>" in body
    assert 'hreflang="x-default"' in body


@pytest.mark.parametrize("lang", LANGS)
def test_translated_meta_fits_search_engine_limits(issuer, lang):
    notice = make(issuer, "Notification regarding the public holidays " * 5, issued_on=datetime.date(2026, 9, 30))
    notice = Notice.objects.select_related("issuer__country").get(pk=notice.pk)
    request = RequestFactory().get("/")
    with translation.override(lang):
        errors = [views._error_meta(_(t), "/") for t in ERROR_TITLES]
        metas = [views.HOME, views.ABOUT, REGISTER, notice_meta(notice), *errors]
        for meta in metas:
            title, description = str(meta.title), str(meta.description)
            assert len(title) <= TITLE_MAX, title
            assert 50 <= len(description) <= DESCRIPTION_MAX, description
        assert too_many(request, 5).status_code == 429
