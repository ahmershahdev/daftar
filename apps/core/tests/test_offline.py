import json
import re

import pytest


@pytest.mark.django_db
def test_offline_page_in_every_language(client):
    for path in ("/offline/", "/ur/offline/", "/ar/offline/"):
        response = client.get(path)
        assert response.status_code == 200
        page = response.content.decode()
        assert "data-offline-page" in page and 'name="robots" content="noindex, nofollow"' in page


def test_healthz_is_tiny_and_uncached(client):
    response = client.get("/healthz")
    assert response.status_code == 204 and response.content == b""
    assert "no-cache" in response.headers["Cache-Control"]
    assert client.post("/healthz").status_code == 405


def test_service_worker_precaches_offline_pages_and_skips_private_areas(client):
    response = client.get("/sw.js")
    assert response.headers["Content-Type"].startswith("text/javascript")
    assert response.headers["Service-Worker-Allowed"] == "/"
    body = response.content.decode()
    offline = json.loads(re.search(r"const OFFLINE = (\{.*?\});", body).group(1))
    assert offline == {"en": "/offline/", "ur": "/ur/offline/", "ar": "/ar/offline/"}
    private = json.loads(re.search(r"const PRIVATE = (\[.*?\]);", body).group(1))
    assert {"/desk/", "/accounts/", "/admin/", "/api/", "/media/"} <= set(private)
    assert re.search(r'const VERSION = "[0-9a-f]{12}";', body)


def test_service_worker_is_allowed_by_csp(client):
    assert "worker-src 'self'" in client.get("/").headers["Content-Security-Policy"]


@pytest.mark.django_db
def test_404_page_offers_a_way_back(client):
    response = client.get("/no-such-page/")
    assert response.status_code == 404
    page = response.content.decode()
    assert 'role="search"' in page and 'action="/notices/"' in page
    assert page.count("<h1") == 1 and "noindex" in page


@pytest.mark.django_db
def test_offline_page_has_both_states_and_one_heading(client):
    page = client.get("/offline/").content.decode()
    assert page.count("<h1") == 1
    assert 'data-when="offline"' in page and 'data-when="online" hidden' in page
    assert 'data-online-text="Your connection is working."' in page


def test_unversioned_static_files_are_not_cached_for_long(client, settings):
    response = client.get("/static/js/app.js")
    max_age = int(response.headers["Cache-Control"].split("max-age=")[1].split(",")[0])
    assert response.status_code == 200 and max_age <= 60


def test_service_worker_revalidates_unversioned_files(client):
    script = client.get("/sw.js").content
    assert b'cache: "no-cache"' in script and b'cache: "reload"' in script
