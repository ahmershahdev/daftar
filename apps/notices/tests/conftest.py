import pytest
from django.core.cache import cache

from apps.notices.models import Country, Issuer
from apps.notices.samplepdf import text_pdf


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
