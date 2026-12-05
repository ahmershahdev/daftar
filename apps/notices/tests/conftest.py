import pytest
from django.core.cache import cache

from apps.notices.models import Country, Issuer


def text_pdf(text="Public holiday on account of Eid ul-Fitr"):
    stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n" % len(stream) + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


@pytest.fixture
def pdf_bytes():
    return text_pdf()


@pytest.fixture(autouse=True)
def no_network(monkeypatch, settings, tmp_path):
    from apps.notices import wayback

    settings.MEDIA_ROOT = tmp_path
    settings.CLAMAV = {**settings.CLAMAV, "HOST": "127.0.0.1", "PORT": 1, "TIMEOUT": 0.2, "REQUIRED": False}
    monkeypatch.setattr(wayback, "save", lambda url: "https://web.archive.org/web/20261205000000/" + url)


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
