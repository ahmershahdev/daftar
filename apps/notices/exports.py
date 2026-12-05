import csv
import datetime
import json
import uuid

from django.conf import settings
from django.contrib.syndication.views import Feed
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import F
from django.http import Http404, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils.feedgenerator import Atom1Feed
from django.utils.http import urlencode
from django.views.decorators.http import require_safe

from apps.core.security.ratelimit import ratelimit

from .forms import SearchForm
from .models import Notice
from .search import matching

EXPORT_LIMIT = 10_000
FEED_SIZE = 50
FEED_FILTERS = ("country", "issuer", "scope")
EXPORT_FIELDS = (
    "public_id",
    "title",
    "reference_number",
    "issued_on",
    "scope",
    "source_url",
    "wayback_url",
    "sha256",
    "issuer__name",
    "issuer__country__code",
)
COLUMNS = (
    "id",
    "title",
    "reference_number",
    "issued_on",
    "country",
    "issuer",
    "scope",
    "url",
    "source_url",
    "archive_url",
    "sha256",
)


def _row(notice):
    return {
        "id": str(notice.public_id),
        "title": notice.title,
        "reference_number": notice.reference_number,
        "issued_on": notice.issued_on.isoformat(),
        "country": notice.issuer.country_id,
        "issuer": notice.issuer.name,
        "scope": notice.scope,
        "url": settings.SITE_URL + notice.get_absolute_url(),
        "source_url": notice.source_link,
        "archive_url": notice.archive_link,
        "sha256": notice.sha256,
    }


def _spreadsheet_safe(value):
    # A cell starting with one of these is run as a formula by Excel and LibreOffice (CSV injection).
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


class _Echo:
    def write(self, value):
        return value


@require_safe
@ratelimit("export", limit=10, window=60, methods=("GET", "HEAD"))
def export(request, fmt):
    form = SearchForm(request.GET)
    if not form.is_valid():
        return HttpResponse(form.errors.as_text(), status=400, content_type="text/plain; charset=utf-8")
    rows = (_row(n) for n in matching(form.cleaned_data, fields=EXPORT_FIELDS)[:EXPORT_LIMIT].iterator(chunk_size=500))
    stamp = datetime.date.today().isoformat()
    if fmt == "csv":
        writer = csv.writer(_Echo())

        def lines():
            yield "﻿" + writer.writerow(COLUMNS)
            for row in rows:
                yield writer.writerow([_spreadsheet_safe(row[c]) for c in COLUMNS])

        response = StreamingHttpResponse(lines(), content_type="text/csv; charset=utf-8")
    else:

        def chunks():
            yield "["
            for i, row in enumerate(rows):
                yield ("," if i else "") + json.dumps(row, ensure_ascii=False)
            yield "]"

        response = StreamingHttpResponse(chunks(), content_type="application/json; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="daftar-notices-{stamp}.{fmt}"'
    return response


class NoticeFeed(Feed):
    feed_type = Atom1Feed
    title = "Daftar: official holiday notices"
    subtitle = "Newly published holiday notices from Pakistan and the Gulf, each with its Wayback snapshot and SHA-256."
    language = "en"
    author_name = "Daftar"

    def get_object(self, request):
        form = SearchForm({k: request.GET[k] for k in FEED_FILTERS if k in request.GET})
        if not form.is_valid():
            raise Http404("Invalid feed filter.")
        return form.cleaned_data

    @staticmethod
    def _query(params):
        filters = {k: getattr(params[k], "pk", params[k]) for k in FEED_FILTERS if params.get(k)}
        return f"?{urlencode(filters)}" if filters else ""

    def link(self, params):
        return "/notices/" + self._query(params)

    def feed_url(self, params):
        return "/notices/feed/" + self._query(params)

    def items(self, params):
        return (
            matching(params, fields=(*EXPORT_FIELDS, "published_at", "updated_at"))
            .order_by(F("published_at").desc(nulls_last=True), "-pk")
            .prefetch_related("holidays")[:FEED_SIZE]
        )

    def item_title(self, notice):
        return notice.title

    def item_description(self, notice):
        holidays = "; ".join(f"{h.name}: {h.starts_on:%Y-%m-%d} to {h.ends_on:%Y-%m-%d}" for h in notice.holidays.all())
        parts = [
            f"{notice.issuer.name} ({notice.issuer.country_id}), issued {notice.issued_on:%Y-%m-%d}.",
            f"Applies to: {notice.get_scope_display()}.",
            f"Holidays: {holidays}." if holidays else "",
            f"SHA-256: {notice.sha256}",
        ]
        return " ".join(p for p in parts if p)

    def item_link(self, notice):
        return notice.get_absolute_url()

    def item_guid(self, notice):
        return f"urn:uuid:{notice.public_id}"

    item_guid_is_permalink = False

    def item_pubdate(self, notice):
        return notice.published_at

    def item_updateddate(self, notice):
        return notice.updated_at

    def item_author_name(self, notice):
        return notice.issuer.name

    def item_categories(self, notice):
        return [notice.issuer.country_id, notice.scope]


def _citable(public_id):
    try:
        public_id = uuid.UUID(public_id)
    except ValueError:
        raise Http404("No such notice.") from None
    notices = Notice.objects.select_related("issuer__country").filter(
        status__in=[Notice.Status.PUBLISHED, Notice.Status.WITHDRAWN]
    )
    return get_object_or_404(notices, public_id=public_id)


def csl(notice, accessed):
    item = {
        "id": f"daftar-{notice.sha256[:12]}",
        "type": "document",
        "title": notice.title,
        "author": [{"literal": notice.issuer.name}],
        "publisher": notice.issuer.name,
        "publisher-place": notice.issuer.country.name,
        "issued": {"date-parts": [[notice.issued_on.year, notice.issued_on.month, notice.issued_on.day]]},
        "accessed": {"date-parts": [[accessed.year, accessed.month, accessed.day]]},
        "URL": settings.SITE_URL + notice.get_absolute_url(),
        "note": f"SHA-256: {notice.sha256}",
    }
    if notice.reference_number:
        item["number"] = notice.reference_number
    if notice.archive_link:
        item["archive"] = "Wayback Machine"
        item["archive_location"] = notice.archive_link
    return item


_BIBTEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "^": r"\^{}",
    "~": r"\~{}",
}


def _bib(value):
    return "".join(_BIBTEX_ESCAPES.get(ch, ch) for ch in str(value))


def bibtex(notice, accessed):
    note = f"SHA-256: {notice.sha256}"
    if notice.reference_number:
        note = f"No. {notice.reference_number}. {note}"
    fields = [
        ("title", notice.title),
        ("author", notice.issuer.name),
        ("organization", notice.issuer.name),
        ("address", notice.issuer.country.name),
        ("date", notice.issued_on.isoformat()),
        ("year", notice.issued_on.year),
        ("url", settings.SITE_URL + notice.get_absolute_url()),
        ("urldate", accessed.isoformat()),
        ("note", note),
    ]
    # Double braces keep an institution's name from being split into first and last names.
    body = ",\n".join(
        f"  {key} = {{{{{_bib(value)}}}}}" if key == "author" else f"  {key} = {{{_bib(value)}}}"
        for key, value in fields
    )
    return f"@misc{{daftar-{notice.sha256[:12]},\n{body}\n}}\n"


@require_safe
def citation(request, public_id, fmt):
    notice = _citable(public_id)
    today = datetime.date.today()
    if fmt == "bib":
        response = HttpResponse(bibtex(notice, today), content_type="application/x-bibtex; charset=utf-8")
    else:
        body = json.dumps([csl(notice, today)], ensure_ascii=False, indent=2, cls=DjangoJSONEncoder)
        response = HttpResponse(body, content_type="application/vnd.citationstyles.csl+json; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="daftar-{notice.sha256[:12]}.{fmt}"'
    return response
