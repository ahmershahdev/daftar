import pytest
from django.contrib.auth.models import Permission, User

from apps.notices.models import Notice

from .factories import make

SECRET_TITLE = "Unreleased cabinet decision"


@pytest.fixture
def draft(issuer):
    return make(issuer, SECRET_TITLE, status=Notice.Status.DRAFT, content=b"%PDF-1.7 secret")


def desk_routes(notice):
    base = f"/desk/notices/{notice.public_id}"
    return [
        ("get", "/desk/"),
        ("get", "/desk/new/"),
        ("post", "/desk/new/"),
        ("get", f"{base}/"),
        ("get", f"{base}/edit/"),
        ("post", f"{base}/edit/"),
        ("post", f"{base}/status/submit/"),
        ("post", f"{base}/status/publish/"),
        ("post", f"{base}/reprocess/"),
        ("get", f"{base}/document/"),
    ]


def test_signed_out_visitors_are_sent_to_sign_in(client, draft):
    for method, url in desk_routes(draft):
        response = getattr(client, method)(url)
        assert response.status_code == 302, (method, url)
        assert response.headers["Location"].startswith("/accounts/login/?next="), (method, url)
    response = client.get("/admin/")
    assert response.status_code == 302 and "/admin/login/" in response.headers["Location"]


def test_signed_in_users_without_permission_are_refused(client, draft):
    client.force_login(User.objects.create_user("visitor", password="a-long-test-password"))
    for method, url in desk_routes(draft):
        assert getattr(client, method)(url).status_code == 403, (method, url)
    assert client.get("/admin/").status_code == 302


def test_drafts_never_leak_through_public_routes(client, draft, issuer):
    make(issuer, "Published holiday")
    pid = draft.public_id
    for url in (
        f"/notices/{pid}/",
        f"/notices/{pid}/unreleased-cabinet-decision/",
        f"/ur/notices/{pid}/",
        f"/notices/{pid}/document/",
        f"/notices/{pid}/cite.bib",
        f"/notices/{pid}/cite.json",
        f"/api/v1/notices/{pid}/",
    ):
        assert client.get(url).status_code == 404, url
    for url in (
        "/notices/",
        f"/notices/?q={SECRET_TITLE}",
        "/notices/feed/",
        "/notices/export.csv",
        "/notices/export.json",
        "/api/v1/notices/",
        "/api/v1/holidays/",
        "/sitemap.xml",
        "/llms.txt",
        "/llms-full.txt",
    ):
        response = client.get(url)
        body = b"".join(response.streaming_content) if response.streaming else response.content
        assert response.status_code == 200, url
        assert str(pid).encode() not in body, url
        # The search page echoes the query back into the search box, so only check the title elsewhere.
        if "?q=" not in url:
            assert SECRET_TITLE.encode() not in body, url


def test_malformed_ids_are_plain_404s(client, db):
    for url in (
        "/notices/not-a-uuid/",
        "/notices/1/",
        "/desk/notices/1/",
        "/notices/../etc/passwd",
        "/api/v1/notices/1/",
    ):
        assert client.get(url).status_code in (302, 404), url


def test_private_pages_are_never_cached_or_indexed(client, draft):
    reviewer = User.objects.create_user("rita", password="a-long-test-password")
    reviewer.user_permissions.add(*Permission.objects.filter(codename__in=["add_notice", "change_notice"]))
    client.force_login(reviewer)
    for url in ("/desk/", f"/desk/notices/{draft.public_id}/"):
        response = client.get(url)
        assert response.status_code == 200, url
        assert "no-store" in response.headers["Cache-Control"], url
        assert "noindex" in response.content.decode(), url
    assert "Disallow: /desk/" in client.get("/robots.txt").content.decode()
