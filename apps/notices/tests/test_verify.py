from apps.notices.models import Notice

from .factories import make


def test_a_matching_fingerprint_names_the_notice(client, issuer):
    notice = make(issuer, "Eid holidays")
    page = client.get(f"/verify/?sha256={notice.sha256.upper()}").content.decode()
    assert "This file is in the archive, unchanged." in page and notice.get_absolute_url() in page


def test_drafts_and_unknown_fingerprints_do_not_match(client, issuer):
    draft = make(issuer, "Draft", status=Notice.Status.DRAFT)
    for digest in (draft.sha256, "0" * 64):
        page = client.get(f"/verify/?sha256={digest}").content.decode()
        assert "No archived notice has this fingerprint." in page and "Draft" not in page


def test_malformed_input_is_explained(client, db):
    page = client.get("/verify/?sha256=<script>alert(1)</script>").content.decode()
    assert "That is not a SHA-256 fingerprint." in page and "<script>alert" not in page


def test_the_page_is_public_and_results_are_not_indexed(client, db):
    response = client.get("/verify/")
    assert response.status_code == 200 and "X-Robots-Tag" not in response.headers
    assert client.get("/ur/verify/").status_code == 200
    assert client.get("/verify/?sha256=abc").headers["X-Robots-Tag"] == "noindex"
