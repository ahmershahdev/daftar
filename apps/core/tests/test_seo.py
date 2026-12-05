import json

import pytest
from django.core.exceptions import ImproperlyConfigured

from apps.core import views
from apps.core.seo import Meta


@pytest.mark.parametrize("meta", [views.HOME, views.ABOUT, views.LOGIN])
def test_page_meta_lengths(meta):
    assert len(meta.title) <= 60
    assert len(meta.description) <= 160


def test_over_long_title_is_rejected():
    with pytest.raises(ImproperlyConfigured):
        Meta(title="x" * 61, description="d" * 80, path="/")


def test_schema_is_escaped_json():
    meta = Meta(title="</script>", description="d" * 80, path="/x/", breadcrumbs=(("X", "/x/"),))
    raw = meta.schema()
    assert "</script>" not in raw
    graph = json.loads(raw)["@graph"]
    assert {node["@type"] for node in graph} >= {"WebSite", "Organization", "WebPage", "BreadcrumbList"}


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/", "/about/"])
def test_pages_render_seo_tags(client, path):
    html = client.get(path).content.decode()
    assert html.count("<h1") == 1
    for tag in ('rel="canonical"', 'property="og:title"', 'name="twitter:card"', "application/ld+json"):
        assert tag in html


@pytest.mark.django_db
def test_robots_sitemap_security_txt(client):
    robots = client.get("/robots.txt")
    assert robots.status_code == 200 and "Sitemap:" in robots.content.decode()
    sitemap = client.get("/sitemap.xml").content.decode()
    assert "/about/" in sitemap
    assert "Contact:" in client.get("/.well-known/security.txt").content.decode()


@pytest.mark.django_db
def test_custom_404(client):
    response = client.get("/missing/")
    assert response.status_code == 404
    assert "noindex" in response.content.decode()
