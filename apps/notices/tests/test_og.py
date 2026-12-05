import io

from PIL import Image

from apps.notices.models import Holiday, Notice

from .factories import make


def test_each_notice_has_its_own_preview_card(client, issuer):
    notice = make(issuer, "Eid ul-Fitr holidays 2026")
    Holiday.objects.create(notice=notice, name="Eid ul-Fitr", starts_on="2026-03-20", ends_on="2026-03-23")
    page = client.get(notice.get_absolute_url()).content.decode()
    image_url = f"http://localhost:8000/notices/{notice.public_id}/og.png"
    assert f'<meta property="og:image" content="{image_url}">' in page
    assert f'<meta name="twitter:image" content="{image_url}">' in page
    assert "Daftar: Eid ul-Fitr holidays 2026, issued by Cabinet Division" in page

    response = client.get(f"/notices/{notice.public_id}/og.png")
    assert response.status_code == 200 and response["Content-Type"] == "image/png"
    assert "public" in response["Cache-Control"] and response["ETag"]
    assert Image.open(io.BytesIO(response.content)).size == (1200, 630)


def test_cards_handle_long_and_right_to_left_titles(client, issuer):
    for title in ("Notification " * 22, "عید الفطر کی تعطیلات"):
        notice = make(issuer, title)
        assert client.get(f"/notices/{notice.public_id}/og.png").status_code == 200


def test_drafts_have_no_card(client, issuer):
    draft = make(issuer, "Draft", status=Notice.Status.DRAFT)
    assert client.get(f"/notices/{draft.public_id}/og.png").status_code == 404


def test_other_pages_keep_the_site_card(client, db):
    page = client.get("/about/").content.decode()
    assert '<meta property="og:image" content="http://localhost:8000/static/img/og.png">' in page
