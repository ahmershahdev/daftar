import hashlib
import json

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import translation
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .seo import Meta

OFFLINE = Meta(
    title=_("You are offline · Daftar"),
    description=_(
        "Daftar cannot reach the internet right now. This page reloads by itself as soon as your connection is back."
    ),
    path="/offline/",
    robots="noindex, nofollow",
)
PRECACHE_ASSETS = (
    "css/app.css",
    "js/app.js",
    "js/vendor/htmx.min.js",
    "img/favicon.svg",
    "fonts/geist-latin-wght-normal.woff2",
    "fonts/geist-mono-latin-wght-normal.woff2",
    "fonts/instrument-serif-latin-400-normal.woff2",
)


@require_safe
def offline(request):
    return render(request, "offline.html", {"meta": OFFLINE})


@require_safe
@never_cache
def healthz(request):
    return HttpResponse(status=204)


def _offline_urls():
    urls = {}
    for code, _name in settings.LANGUAGES:
        with translation.override(code):
            urls[code] = reverse("core:offline")
    return urls


@require_safe
@never_cache
def service_worker(request):
    offline_urls = _offline_urls()
    assets = [static(path) for path in PRECACHE_ASSETS]
    template = (settings.BASE_DIR / "templates" / "offline.html").read_bytes()
    version = hashlib.sha256(json.dumps([assets, offline_urls]).encode() + template).hexdigest()[:12]
    context = {
        "version": version,
        "assets": json.dumps(assets),
        "offline_urls": json.dumps(offline_urls),
        "private": json.dumps(["/desk/", "/accounts/", f"/{settings.ADMIN_URL}", "/api/", "/healthz", "/media/"]),
        "static_url": settings.STATIC_URL,
    }
    response = render(request, "sw.js", context, content_type="text/javascript; charset=utf-8")
    response.headers["Service-Worker-Allowed"] = "/"
    return response
