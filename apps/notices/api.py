import datetime
import functools

from django import forms
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Prefetch
from django.http import JsonResponse
from django.urls import reverse
from django.utils.http import urlencode
from django.views.decorators.http import require_safe

from apps.core.security.ratelimit import ratelimit

from . import review
from .forms import SearchForm
from .models import Country, Holiday, Issuer, Notice
from .search import search

HOLIDAY_LIMIT = 1000


def _absolute(path):
    return settings.SITE_URL + path


def _json(data, status=200):
    response = JsonResponse(data, status=status, encoder=DjangoJSONEncoder, json_dumps_params={"ensure_ascii": False})
    # Everything here is published, credential-free data meant to be used from other sites.
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
    if status == 200:
        response.headers["Cache-Control"] = "public, max-age=300"
    return response


def _error(status, message, fields=None):
    body = {"error": message}
    if fields:
        body["fields"] = {name: [str(e) for e in errors] for name, errors in fields.items()}
    return _json(body, status=status)


def endpoint(view):
    @require_safe
    @ratelimit("api", limit=120, window=60, methods=("GET", "HEAD"))
    @functools.wraps(view)
    def wrapped(request, *args, **kwargs):
        return view(request, *args, **kwargs)

    return wrapped


def issuer_data(issuer):
    return {
        "id": issuer.pk,
        "name": issuer.name,
        "slug": issuer.slug,
        "kind": issuer.kind,
        "country": issuer.country_id,
        "website": issuer.website or None,
    }


def notice_summary(notice):
    return {
        "id": notice.public_id,
        "title": notice.title,
        "reference_number": notice.reference_number or None,
        "issued_on": notice.issued_on,
        "scope": notice.scope,
        "issuer": {"id": notice.issuer_id, "name": notice.issuer.name, "country": notice.issuer.country_id},
        "url": _absolute(notice.get_absolute_url()),
        "api_url": _absolute(reverse("api:notice", args=[notice.public_id])),
        "source_url": notice.source_link or None,
        "archive_url": notice.archive_link or None,
    }


def _link(notice):
    return {"id": notice.public_id, "title": notice.title, "issued_on": notice.issued_on}


@endpoint
def notices(request):
    form = SearchForm(request.GET)
    if not form.is_valid():
        return _error(400, "Invalid query.", form.errors)
    page = search(form.cleaned_data, request.GET.get("cursor"), snippets=False)
    next_url = None
    if page.next_cursor:
        query = {k: v for k, v in request.GET.items() if k != "cursor"}
        next_url = _absolute(f"{request.path}?{urlencode({**query, 'cursor': page.next_cursor})}")
    return _json({"results": [notice_summary(n) for n in page.notices], "next": next_url})


@endpoint
def notice(request, public_id):
    published = Notice.objects.filter(status=Notice.Status.PUBLISHED)
    found = (
        Notice.objects.filter(public_id=public_id, status__in=[Notice.Status.PUBLISHED, Notice.Status.WITHDRAWN])
        .select_related("issuer__country", "amends")
        .prefetch_related("holidays", Prefetch("amendments", queryset=published.order_by("issued_on")))
        .first()
    )
    if found is None:
        return _error(404, "No published notice has this id.")
    data = notice_summary(found)
    data.update(
        {
            "status": found.status,
            "issuer": issuer_data(found.issuer),
            "sha256": found.sha256,
            "mime_type": found.mime_type or None,
            "document_url": _absolute(reverse("notice_document", args=[found.public_id])),
            "holidays": [
                {"name": h.name, "starts_on": h.starts_on, "ends_on": h.ends_on, "days": h.days}
                for h in found.holidays.all()
            ],
            "amends": _link(found.amends) if found.amends and found.amends.is_public else None,
            "amended_by": [_link(a) for a in found.amendments.all()],
            "text": found.text or None,
            "text_method": found.text_method or None,
            "published_at": found.published_at,
            "updated_at": found.updated_at,
            "history": [
                {"action": h["action"], "at": h["at"], "fields": h["fields"], "note": h["note"] or None}
                for h in review.public_history(found)
            ],
        }
    )
    return _json(data)


@endpoint
def issuers(request):
    rows = Issuer.objects.select_related("country").order_by("country_id", "name")
    if request.GET.get("country"):
        rows = rows.filter(country_id=request.GET["country"].upper())
    return _json({"results": [issuer_data(i) for i in rows]})


class HolidayQuery(forms.Form):
    year = forms.IntegerField(min_value=1947, max_value=2100, required=False)
    country = forms.ModelChoiceField(queryset=Country.objects.all(), required=False)
    scope = forms.ChoiceField(choices=Notice.Scope.choices, required=False)


@endpoint
def holidays(request):
    form = HolidayQuery(request.GET)
    if not form.is_valid():
        return _error(400, "Invalid query.", form.errors)
    year = form.cleaned_data["year"] or datetime.date.today().year
    rows = (
        Holiday.objects.filter(
            notice__status=Notice.Status.PUBLISHED,
            starts_on__lte=datetime.date(year, 12, 31),
            ends_on__gte=datetime.date(year, 1, 1),
        )
        .select_related("notice__issuer")
        .prefetch_related(
            Prefetch(
                "notice__amendments",
                queryset=Notice.objects.filter(status=Notice.Status.PUBLISHED).only(
                    "public_id", "title", "issued_on", "amends"
                ),
            )
        )
        .order_by("starts_on", "pk")
    )
    if form.cleaned_data["country"]:
        rows = rows.filter(notice__issuer__country=form.cleaned_data["country"])
    if form.cleaned_data["scope"]:
        rows = rows.filter(notice__scope=form.cleaned_data["scope"])
    rows = list(rows[: HOLIDAY_LIMIT + 1])
    if len(rows) > HOLIDAY_LIMIT:
        return _error(400, f"More than {HOLIDAY_LIMIT} holidays match. Narrow the query by country or scope.")
    results = []
    for h in rows:
        superseded_by = [_link(a) for a in h.notice.amendments.all()]
        results.append(
            {
                "name": h.name,
                "starts_on": h.starts_on,
                "ends_on": h.ends_on,
                "days": h.days,
                "country": h.notice.issuer.country_id,
                "scope": h.notice.scope,
                "notice": _link(h.notice) | {"url": _absolute(h.notice.get_absolute_url())},
                # A later published notice may move or cancel this holiday; clients must check it.
                "superseded_by": superseded_by,
            }
        )
    return _json({"year": year, "results": results})


@require_safe
def not_found(request, exception=None):
    return _error(404, "Unknown API endpoint.")
