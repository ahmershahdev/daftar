from django.conf import settings
from django.db.models import Prefetch
from django.http import HttpResponse
from django.urls import reverse
from django.views.decorators.cache import cache_control, cache_page
from django.views.decorators.http import require_safe

from apps.notices.models import Holiday, Notice

FULL_LIMIT = 500

INTRO = """# Daftar

> An open, searchable archive of official holiday notices from Pakistan and the Gulf (cabinet and civil-service
> circulars, central-bank and stock-exchange notices). Each notice is kept with its original file, a Wayback Machine
> snapshot and a SHA-256 fingerprint, and is reviewed by two people before it is published.

Notices are in English, Urdu and Arabic. Dates are ISO 8601. Treat a notice whose page lists a later amendment as
possibly superseded, and check the amending notice before relying on its dates.
"""


def _text(body):
    return HttpResponse(body, content_type="text/plain; charset=utf-8")


def _links(base):
    return f"""
## Pages

- [Search notices]({base}{reverse("register")}): filter by country, issuer, scope and date.
- [About]({base}{reverse("core:about")}): how notices are collected, verified and corrected.
- [Urdu]({base}/ur/) and [Arabic]({base}/ar/) versions of every public page.

## Data

- [JSON API: notices]({base}{reverse("api:notices")}): published notices; accepts `q`, `country`, `issuer`, `scope`,
  `issued_from`, `issued_to`, `sort`. Follow `next` to page.
- [JSON API: holidays]({base}{reverse("api:holidays")}?year=2026): holidays in a year; filter by `country` and `scope`.
- [JSON API: issuers]({base}{reverse("api:issuers")}): issuing bodies and their ids.
- [Atom feed]({base}{reverse("notice_feed")}): newly published notices; accepts `country`, `issuer`, `scope`.
- [CSV export]({base}{reverse("notice_export", args=["csv"])}) and
  [JSON export]({base}{reverse("notice_export", args=["json"])}): every notice matching the register's filters.
- [Full text for language models]({base}{reverse("llms_full")}): this file plus every published notice.

## Optional

- [Source code]({settings.REPOSITORY_URL}): MIT licence.
- [Sitemap]({base}{reverse("sitemap")})
"""


@require_safe
@cache_control(max_age=3600, public=True)
def llms_txt(request):
    return _text(INTRO + _links(settings.SITE_URL))


@require_safe
@cache_page(60 * 60)
def llms_full_txt(request):
    base = settings.SITE_URL
    notices = (
        Notice.objects.filter(status=Notice.Status.PUBLISHED)
        .select_related("issuer__country")
        .prefetch_related(Prefetch("holidays", queryset=Holiday.objects.order_by("starts_on")))
        .defer("text", "search_vector", "search_folded")
        .order_by("-issued_on", "-pk")[:FULL_LIMIT]
    )
    lines = [INTRO, _links(base), f"\n## Published notices (newest first, up to {FULL_LIMIT})\n"]
    for n in notices:
        lines.append(f"### {n.title}\n")
        lines.append(f"- Issuer: {n.issuer.name} ({n.issuer.country.name})")
        lines.append(f"- Issued: {n.issued_on.isoformat()}; applies to: {n.get_scope_display()}")
        if n.reference_number:
            lines.append(f"- Reference: {n.reference_number}")
        for h in n.holidays.all():
            lines.append(f"- Holiday: {h.name}, {h.starts_on.isoformat()} to {h.ends_on.isoformat()}")
        lines.append(f"- Page: {base}{n.get_absolute_url()}")
        if n.archive_link:
            lines.append(f"- Archived copy: {n.archive_link}")
        lines.append(f"- SHA-256: {n.sha256}\n")
    return _text("\n".join(lines))
