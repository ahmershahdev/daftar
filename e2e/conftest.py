import os
import secrets

import pytest
from django.contrib.auth.models import Permission, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from apps.notices import services
from apps.notices.models import Country, Holiday, Issuer, Notice
from apps.notices.samplepdf import text_pdf

# Playwright's sync API runs an event loop in this thread; the ORM calls made by fixtures are still synchronous.
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

PASSWORD = secrets.token_urlsafe(18)


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    settings.CLAMAV = {**settings.CLAMAV, "HOST": "127.0.0.1", "PORT": 1, "TIMEOUT": 0.2, "REQUIRED": False}


@pytest.fixture
def notice_pdf():
    return text_pdf("State Bank of Pakistan: bank holiday for Eid-ul-Adha, 26 to 28 May 2026.")


@pytest.fixture
def published(transactional_db, notice_pdf, monkeypatch):
    from apps.notices import wayback

    monkeypatch.setattr(wayback, "save", lambda url: "")
    country = Country.objects.create(code="PK", name="Pakistan")
    issuer = Issuer.objects.create(country=country, name="State Bank of Pakistan", slug="sbp", kind="central_bank")
    notice, _ = services.ingest(
        SimpleUploadedFile("eid.pdf", notice_pdf, "application/pdf"),
        title="Bank holiday for Eid-ul-Adha 2026",
        issuer=issuer,
        issued_on=timezone.datetime(2026, 5, 22).date(),
        scope=Notice.Scope.BANKS,
    )
    Holiday.objects.create(notice=notice, name="Eid-ul-Adha", starts_on="2026-05-26", ends_on="2026-05-28")
    Notice.objects.filter(pk=notice.pk).update(status=Notice.Status.PUBLISHED, published_at=timezone.now())
    notice.refresh_from_db()
    return notice


@pytest.fixture
def reviewer(transactional_db):
    user = User.objects.create_user("reviewer", email="reviewer@example.org", password=PASSWORD, is_staff=True)
    codenames = ["add_notice", "change_notice", "publish_notice"]
    user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
    return user


@pytest.fixture
def errors(page):
    found = []
    page.on("console", lambda msg: msg.type == "error" and found.append(msg.text))
    page.on("pageerror", lambda exc: found.append(str(exc)))
    return found
