import json
from html.parser import HTMLParser

import pytest
from django.core.cache import cache

from apps.notices.models import Country, Holiday, Issuer
from apps.notices.tests.factories import make

LANGS = ("", "/ur", "/ar")


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.meta = {}
        self.links = []
        self.headings = []
        self.schemas = []
        self.images = []
        self._in = None
        self._buf = ""
        self.lang = self.dir = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "html":
            self.lang, self.dir = a.get("lang"), a.get("dir")
        elif tag == "meta" and ("name" in a or "property" in a):
            self.meta[a.get("name") or a.get("property")] = a.get("content", "")
        elif tag == "link":
            self.links.append(a)
        elif tag == "img":
            self.images.append(a)
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.headings.append(int(tag[1]))
        if tag == "title" or (tag == "script" and a.get("type") == "application/ld+json"):
            self._in, self._buf = tag, ""

    def handle_data(self, data):
        if self._in:
            self._buf += data

    def handle_endtag(self, tag):
        if tag == self._in == "title":
            self.title = self._buf.strip()
        elif tag == self._in == "script":
            self.schemas.append(json.loads(self._buf))
        if tag == self._in:
            self._in = None


def types(schema):
    nodes = schema.get("@graph", [schema])
    return {n["@type"] for n in nodes}


@pytest.fixture
def site(db):
    cache.clear()
    country = Country.objects.create(code="PK", name="Pakistan")
    issuer = Issuer.objects.create(country=country, name="Cabinet Division", slug="cabinet", kind="cabinet")
    notice = make(issuer, "Eid ul-Fitr holidays 2026")
    Holiday.objects.create(notice=notice, name="Eid ul-Fitr", starts_on="2026-03-20", ends_on="2026-03-23")
    return notice


def public_paths(notice):
    paths = []
    for lang in LANGS:
        paths += [
            f"{lang}/",
            f"{lang}/about/",
            f"{lang}/notices/",
            f"{lang}/verify/",
            f"{lang}{notice.get_absolute_url()}",
        ]
    return paths


def test_every_public_page_meets_the_seo_rules(client, site):
    failures = []
    for path in public_paths(site):
        response = client.get(path)
        assert response.status_code == 200, path
        page = Page()
        page.feed(response.content.decode())
        rel = {link.get("rel"): link for link in page.links}
        description = page.meta.get("description", "")
        is_home = path in ("/", "/ur/", "/ar/")
        checks = {
            "title 1-60 chars": 0 < len(page.title) <= 60,
            "description 50-160 chars": 50 <= len(description) <= 160,
            "one h1": page.headings.count(1) == 1,
            "headings start at h1 and never skip a level": bool(page.headings)
            and page.headings[0] == 1
            and all(b - a <= 1 for a, b in zip(page.headings, page.headings[1:], strict=False)),
            "absolute canonical": rel.get("canonical", {}).get("href", "").startswith("http"),
            "hreflang x-default": any(link.get("hreflang") == "x-default" for link in page.links),
            "og:image with size and alt": all(
                page.meta.get(k) for k in ("og:image", "og:image:width", "og:image:height", "og:image:alt")
            ),
            "twitter card": page.meta.get("twitter:card") == "summary_large_image",
            "og title and description match": page.meta.get("og:title") == page.title
            and page.meta.get("og:description") == description,
            "JSON-LD with BreadcrumbList": is_home or any("BreadcrumbList" in types(s) for s in page.schemas),
            "html lang and dir": page.lang in ("en", "ur", "ar") and page.dir in ("ltr", "rtl"),
            "images have alt text": all("alt" in img for img in page.images),
        }
        failures += [f"{path}: {name}" for name, ok in checks.items() if not ok]
    assert not failures, "\n".join(failures)


def test_notice_pages_describe_the_document(client, site):
    page = Page()
    page.feed(client.get(site.get_absolute_url()).content.decode())
    found = set().union(*(types(s) for s in page.schemas))
    assert {"DigitalDocument", "BreadcrumbList"} <= found


def test_llms_txt_files(client, site):
    short = client.get("/llms.txt")
    assert short.headers["Content-Type"].startswith("text/plain")
    text = short.content.decode()
    assert text.startswith("# Daftar\n\n> ") and "/api/v1/holidays/" in text and "/llms-full.txt" in text
    full = client.get("/llms-full.txt").content.decode()
    assert "### Eid ul-Fitr holidays 2026" in full
    assert "Holiday: Eid ul-Fitr, 2026-03-20 to 2026-03-23" in full and site.sha256 in full
