import io

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from apps.core.security import crypto, uploads
from apps.core.security.ratelimit import hit

PDF = b"%PDF-1.7\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def png_bytes():
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def validator(settings):
    settings.CLAMAV = {**settings.CLAMAV, "HOST": "127.0.0.1", "PORT": 1, "TIMEOUT": 0.2, "REQUIRED": False}
    return uploads.SafeUploadValidator()


def test_accepts_clean_pdf_and_png(validator):
    validator(SimpleUploadedFile("notice.pdf", PDF))
    validator(SimpleUploadedFile("scan.png", png_bytes()))


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("notice.exe", PDF, "Only"),
        ("notice.pdf", b"MZ\x90\x00" + PDF, "do not match"),
        ("scan.png", PDF, "do not match"),
        ("notice.pdf", PDF.replace(b"/Catalog", b"/Catalog/OpenAction<</S/JavaScript/JS(x)>>"), "scripts"),
        ("notice.pdf", PDF[:-7], "truncated"),
    ],
)
def test_rejects_bad_uploads(validator, name, data, message):
    with pytest.raises(ValidationError, match=message):
        validator(SimpleUploadedFile(name, data))


def test_rejects_oversized(validator, settings):
    settings.UPLOAD_MAX_BYTES = 10
    with pytest.raises(ValidationError, match="larger"):
        validator(SimpleUploadedFile("notice.pdf", PDF))


def test_fails_closed_when_scanner_required_and_down(validator, settings):
    settings.CLAMAV = {**settings.CLAMAV, "REQUIRED": True}
    with pytest.raises(ValidationError, match="scanner"):
        validator(SimpleUploadedFile("notice.pdf", PDF))


def test_infected_file_rejected(validator, monkeypatch):
    monkeypatch.setattr(uploads.clamav, "scan", lambda f: "Eicar-Signature")
    with pytest.raises(ValidationError, match="malicious"):
        validator(SimpleUploadedFile("notice.pdf", PDF))


def test_strip_image_metadata_reencodes():
    out = uploads.strip_image_metadata(io.BytesIO(png_bytes()), "image/png")
    assert out.read(8) == b"\x89PNG\r\n\x1a\n"


def test_encryption_round_trip_and_tamper():
    token = crypto.encrypt("reviewer@example.org")
    assert "reviewer" not in token
    assert crypto.decrypt(token) == "reviewer@example.org"
    with pytest.raises(ValueError):
        crypto.decrypt(token[:-4] + "AAAA")


def test_rate_limit_window():
    results = [hit("unit-test", limit=3, window=60)[0] for _ in range(5)]
    assert results == [True, True, True, False, False]


@pytest.mark.django_db
def test_security_headers_and_csp_nonce(client):
    response = client.get("/")
    csp = response.headers["Content-Security-Policy"]
    assert "'nonce-" in csp and "unsafe-inline" not in csp
    nonce = csp.split("'nonce-")[1].split("'")[0]
    assert f'nonce="{nonce}"' in response.content.decode()
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "camera=()" in response.headers["Permissions-Policy"]


@pytest.mark.django_db
def test_nonce_changes_per_request(client):
    first = client.get("/").headers["Content-Security-Policy"]
    second = client.get("/").headers["Content-Security-Policy"]
    assert first != second


@pytest.mark.django_db
def test_login_requires_csrf():
    from django.test import Client

    response = Client(enforce_csrf_checks=True).post("/accounts/login/", {"username": "a", "password": "b"})
    assert response.status_code == 403


@pytest.mark.django_db
@override_settings(RATE_LIMITS=[{"prefix": "/accounts/login/", "methods": ["POST"], "limit": 2, "window": 60}])
def test_login_is_rate_limited(client):
    codes = [client.post("/accounts/login/", {"username": "x", "password": "y"}).status_code for _ in range(4)]
    assert codes[-1] == 429


def test_passwords_hash_with_argon2():
    from django.conf import settings as dj

    from config.settings import base

    assert base.PASSWORD_HASHERS[0].endswith("Argon2PasswordHasher")
    assert dj.SESSION_COOKIE_HTTPONLY and dj.CSRF_COOKIE_HTTPONLY
