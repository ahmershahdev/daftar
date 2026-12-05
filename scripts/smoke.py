"""Smoke test for a running Daftar site: python scripts/smoke.py https://daftar.example.org [--insecure]

--insecure accepts a self-signed certificate (local Docker and CI only).

Uses only the standard library, so it runs on any machine with Python. Exits non-zero if any check fails.
"""

import json
import ssl
import sys
import time
import urllib.error
import urllib.request

HEADERS = ("content-security-policy", "x-content-type-options", "referrer-policy", "cross-origin-opener-policy")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


opener = urllib.request.build_opener(NoRedirect)
if "--insecure" in sys.argv:
    # Opt-in for local Docker and CI, where the certificate is self-signed; real sites are always verified.
    unverified = ssl.create_default_context()  # NOSONAR
    unverified.check_hostname = False  # NOSONAR
    unverified.verify_mode = ssl.CERT_NONE  # NOSONAR
    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=unverified))


def get(base, path):
    request = urllib.request.Request(base + path, headers={"User-Agent": "daftar-smoke/1"})  # noqa: S310
    started = time.monotonic()
    try:
        with opener.open(request, timeout=20) as response:
            body, status, headers = response.read(), response.status, response.headers
    except urllib.error.HTTPError as exc:
        body, status, headers = exc.read(), exc.code, exc.headers
    return status, headers, body.decode("utf-8", "replace"), (time.monotonic() - started) * 1000


def checks(base):
    status, _headers, body, _ms = get(base, "/api/v1/notices/")
    notice = (json.loads(body)["results"] or [None])[0] if status == 200 else None
    yield "/healthz", lambda s, h, b: s in (200, 204)
    yield "/", lambda s, h, b: s == 200 and b.count("<h1") == 1 and all(h.get(x) for x in HEADERS)
    yield "/notices/", lambda s, h, b: s == 200 and 'id="results"' in b
    yield "/notices/?q=eid", lambda s, h, b: s == 200
    yield "/ur/", lambda s, h, b: s == 200 and 'dir="rtl"' in b
    yield "/ar/notices/", lambda s, h, b: s == 200 and 'lang="ar"' in b
    yield "/verify/", lambda s, h, b: s == 200
    yield "/about/", lambda s, h, b: s == 200
    yield "/offline/", lambda s, h, b: s == 200
    yield "/sw.js", lambda s, h, b: s == 200 and "javascript" in h.get("content-type", "")
    yield "/robots.txt", lambda s, h, b: s == 200 and "Sitemap:" in b
    yield "/sitemap.xml", lambda s, h, b: s == 200 and "<urlset" in b
    yield "/llms.txt", lambda s, h, b: s == 200
    yield "/notices/feed/", lambda s, h, b: s == 200 and "<feed" in b
    yield "/notices/export.csv", lambda s, h, b: s == 200 and "title" in b[:300]
    yield "/api/v1/holidays/?year=2026", lambda s, h, b: s == 200 and "results" in b
    yield "/api/v1/issuers/", lambda s, h, b: s == 200
    yield "/static/css/app.css", lambda s, h, b: s == 200
    yield "/this-page-does-not-exist/", lambda s, h, b: s == 404 and "<h1" in b
    yield "/desk/", lambda s, h, b: s == 302 and "/accounts/login/" in h.get("location", "")
    yield "/accounts/security/", lambda s, h, b: s == 302
    if notice:
        page = notice["url"].split("://", 1)[-1].split("/", 1)[1]
        yield "/" + page, lambda s, h, b: s == 200 and "SHA-256" in b
        yield f"/notices/{notice['id']}/document/", lambda s, h, b: s == 200
        yield f"/notices/{notice['id']}/og.png", lambda s, h, b: s == 200 and h.get("content-type") == "image/png"


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    base = (args[0] if args else "http://127.0.0.1:8000").rstrip("/")
    failures = 0
    for path, ok in checks(base):
        try:
            status, headers, body, ms = get(base, path)
            passed = ok(status, headers, body)
        except Exception as exc:  # every failure is reported, not raised
            status, ms, passed = type(exc).__name__, 0, False
        failures += not passed
        print(f"{'ok  ' if passed else 'FAIL'} {status!s:>4} {ms:6.0f} ms  {path}")
    print(f"\n{failures} failed" if failures else "\nAll smoke checks passed.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
