import io
import socket
import threading

import httpx
import pytest
from allauth.core.exceptions import ImmediateHttpResponse
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.cache import SessionStore
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory
from PIL import Image

from apps.core import auth, seo, views
from apps.core.security import clamav, crypto, net, ratelimit, safe_http, uploads
from config import env


def request_with_messages(path="/"):
    request = RequestFactory().get(path)
    request.session = SessionStore()
    request._messages = FallbackStorage(request)
    return request


def test_sign_up_is_closed_and_google_errors_redirect(db):
    assert auth.ClosedAccountAdapter().is_open_for_signup(None) is False
    assert auth.StaffGoogleAdapter().is_open_for_signup(None, None) is False
    with pytest.raises(ImmediateHttpResponse):
        auth.StaffGoogleAdapter().on_authentication_error(request_with_messages(), "google")


def clamd(reply):
    server = socket.create_server(("127.0.0.1", 0))

    def answer():
        conn, _addr = server.accept()
        with conn:
            received = b""
            while not (len(received) > 20 and received.endswith(b"\0\0\0\0")):
                received += conn.recv(65536)
            conn.sendall(reply)
        server.close()

    threading.Thread(target=answer, daemon=True).start()
    return server.getsockname()[1]


@pytest.mark.parametrize(
    ("reply", "expected"),
    [(b"stream: OK\0", None), (b"stream: Eicar-Signature FOUND\0", "Eicar-Signature")],
)
def test_clamav_replies(settings, reply, expected):
    settings.CLAMAV = {**settings.CLAMAV, "HOST": "127.0.0.1", "PORT": clamd(reply), "TIMEOUT": 5}
    assert clamav.scan(io.BytesIO(b"data")) == expected


def test_clamav_unexpected_reply(settings):
    settings.CLAMAV = {
        **settings.CLAMAV,
        "HOST": "127.0.0.1",
        "PORT": clamd(b"stream: size limit exceeded ERROR"),
        "TIMEOUT": 5,
    }
    with pytest.raises(clamav.ScannerUnavailable, match="ERROR"):
        clamav.scan(io.BytesIO(b"data"))


def test_encryption_needs_keys(settings):
    settings.FIELD_ENCRYPTION_KEYS = []
    crypto._fernet.cache_clear()
    try:
        with pytest.raises(ImproperlyConfigured, match="FIELD_ENCRYPTION_KEYS"):
            crypto._fernet()
    finally:
        crypto._fernet.cache_clear()


def test_client_ip_trusts_only_configured_proxies(settings):
    settings.TRUSTED_PROXY_COUNT = 1
    request = RequestFactory().get("/", HTTP_X_FORWARDED_FOR="198.51.100.1, 203.0.113.7", REMOTE_ADDR="10.0.0.2")
    assert net.client_ip(request) == "203.0.113.7"


def test_rate_counter_recovers_when_the_key_expires(monkeypatch):
    calls = []
    monkeypatch.setattr(ratelimit.cache, "add", lambda *a, **k: calls.append(a) and False)
    monkeypatch.setattr(ratelimit.cache, "incr", lambda key: (_ for _ in ()).throw(ValueError()))
    assert ratelimit.hit("k", 5, 60)[0] is True and len(calls) == 2


def test_view_rate_limit_blocks(rf, db):
    view = ratelimit.ratelimit("test-scope", limit=1, window=60)(lambda request: "ok")
    request = rf.post("/x", REMOTE_ADDR="203.0.113.50")
    assert view(request) == "ok"
    assert view(request).status_code == 429


def mock_fetch(monkeypatch, handler):
    monkeypatch.setattr(safe_http, "_transport", lambda: httpx.MockTransport(handler))
    monkeypatch.setattr(safe_http, "resolve_public", lambda host, port: "203.0.113.10")


def test_fetch_follows_redirects_and_checks_each_hop(monkeypatch):
    def handler(request):
        if request.url.path == "/old":
            return httpx.Response(302, headers={"location": "/new.pdf"})
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.7")

    mock_fetch(monkeypatch, handler)
    fetched = safe_http.fetch("https://example.org/old", allowed_types=["application/pdf"])
    assert fetched.url.endswith("/new.pdf") and fetched.content == b"%PDF-1.7"


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(404), "HTTP 404"),
        (httpx.Response(200, headers={"content-type": "text/html"}), "Unsupported content type"),
        (httpx.Response(200, headers={"content-type": "application/pdf", "content-length": "999999"}), "larger"),
        (httpx.Response(200, headers={"content-type": "application/pdf"}, content=iter([b"x" * 2000])), "larger"),
        (httpx.Response(302, headers={"location": "/again"}), "Too many redirects"),
    ],
)
def test_fetch_refusals(monkeypatch, response, message):
    mock_fetch(monkeypatch, lambda request: response)
    with pytest.raises(safe_http.FetchError, match=message):
        safe_http.fetch("https://example.org/a", max_bytes=1000, allowed_types=["application/pdf"])


def test_fetch_wraps_transport_errors(monkeypatch):
    def handler(request):
        raise httpx.ConnectError("refused")

    mock_fetch(monkeypatch, handler)
    with pytest.raises(safe_http.FetchError, match="ConnectError"):
        safe_http.fetch("https://example.org/a")


def image_bytes(fmt, mode="RGB"):
    out = io.BytesIO()
    Image.new(mode, (8, 8)).save(out, fmt)
    return out.getvalue()


def test_upload_helpers():
    assert uploads.sniff(b"RIFF\0\0\0\0WAVE") is None
    assert uploads.sniff(image_bytes("WEBP")[:16]) == "image/webp"
    for fmt, mime in (("JPEG", "image/jpeg"), ("WEBP", "image/webp")):
        with Image.open(uploads.strip_image_metadata(io.BytesIO(image_bytes(fmt)), mime)) as img:
            assert img.format == fmt
    first, second = uploads.SafeUploadValidator(), uploads.SafeUploadValidator()
    assert first == second
    assert uploads.SafeUploadValidator() != "something else"


def test_damaged_images_are_refused():
    upload = SimpleUploadedFile("x.png", image_bytes("PNG")[:40], "image/png")
    with pytest.raises(ValidationError, match="damaged"):
        uploads.SafeUploadValidator()._check_image(upload)


def test_meta_description_length_is_enforced():
    with pytest.raises(ImproperlyConfigured, match="Description"):
        seo.Meta(title="Daftar", description="Too short", path="/")


def test_server_error_page(rf):
    response = views.server_error(rf.get("/"))
    assert response.status_code == 500


def test_env_helpers(monkeypatch):
    monkeypatch.delenv("DAFTAR_MISSING", raising=False)
    with pytest.raises(ImproperlyConfigured):
        env.env("DAFTAR_MISSING")
    assert env.env_bool("DAFTAR_MISSING", True) is True


def test_llms_full_lists_reference_and_archive(client, db):
    from apps.notices.models import Country, Issuer
    from apps.notices.tests.factories import make

    issuer = Issuer.objects.create(
        country=Country.objects.create(code="PK", name="Pakistan"), name="SBP", slug="sbp", kind="bank"
    )
    make(issuer, "Eid", reference_number="ECD/38", wayback_url="https://web.archive.org/web/2026/https://x.org/a.pdf")
    body = client.get("/llms-full.txt").content.decode()
    assert "Reference: ECD/38" in body and "Archived copy:" in body


def test_unresolvable_hosts_are_refused(monkeypatch):
    def fail(*args, **kwargs):
        raise socket.gaierror("no such host")

    monkeypatch.setattr(safe_http.socket, "getaddrinfo", fail)
    with pytest.raises(safe_http.FetchError, match="could not be resolved"):
        safe_http.resolve_public("nowhere.invalid", 443)
