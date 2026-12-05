from dataclasses import replace

from django.contrib.auth.decorators import permission_required
from django.core.exceptions import ValidationError
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST, require_safe

from apps.core.security.ratelimit import ratelimit
from apps.core.security.safe_http import FetchError
from apps.core.seo import Meta

from . import services
from .forms import IngestForm, SearchForm
from .models import Notice
from .search import search
from .seo import notice_meta

REGISTER = Meta(
    title=_("Search official holiday notices · Daftar"),
    description=_(
        "Search official holiday notices from Pakistan and the Gulf by issuer, country, scope and date, "
        "in English, Urdu and Arabic."
    ),
    path="/notices/",
    breadcrumbs=((_("Notices"), "/notices/"),),
    i18n=True,
)

can_add = permission_required("notices.add_notice", raise_exception=True)
can_change = permission_required("notices.change_notice", raise_exception=True)


def _meta(title, path, crumbs=()):
    return Meta(
        title=title,
        description="Reviewer desk of the Daftar archive, used to add and check official holiday notices.",
        path=path,
        robots="noindex, nofollow",
        breadcrumbs=(("Desk", "/desk/"), *crumbs),
    )


@require_safe
@can_add
def desk(request):
    notices = (
        Notice.objects.select_related("issuer__country")
        .defer("text", "search_vector", "search_folded")
        .order_by("-created_at")[:50]
    )
    return render(request, "notices/desk.html", {"meta": _meta("Desk · Daftar", "/desk/"), "notices": notices})


@can_add
@ratelimit("desk-ingest", limit=20, window=600)
def new(request):
    form = IngestForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        fields = form.catalogue_fields()
        try:
            if form.cleaned_data["url"]:
                notice, created = services.ingest_url(form.cleaned_data["url"], **fields)
            else:
                notice, created = services.ingest(form.cleaned_data["document"], **fields)
        except FetchError as exc:
            form.add_error("url", str(exc))
        except ValidationError as exc:
            form.add_error("url", exc)
        else:
            return redirect(f"{notice_url(notice)}{'' if created else '?duplicate=1'}")
    meta = _meta("Add a notice · Daftar", "/desk/new/", (("Add a notice", "/desk/new/"),))
    return render(request, "notices/new.html", {"meta": meta, "form": form}, status=400 if form.errors else 200)


def notice_url(notice):
    return f"/desk/n/{notice.public_id}/"


@require_safe
@can_add
def detail(request, public_id):
    notice = get_object_or_404(Notice.objects.select_related("issuer__country"), public_id=public_id)
    if request.htmx:
        return render(request, "notices/_status.html", {"notice": notice})
    path = notice_url(notice)
    meta = _meta("Notice · Daftar", path, (("Notice", path),))
    context = {"meta": meta, "notice": notice, "duplicate": "duplicate" in request.GET}
    return render(request, "notices/detail.html", context)


@require_POST
@can_change
def reprocess(request, public_id):
    notice = get_object_or_404(Notice, public_id=public_id)
    services.reprocess(notice.pk)
    return redirect(notice_url(notice))


@require_safe
@can_add
def document(request, public_id):
    return _document_response(get_object_or_404(Notice, public_id=public_id))


def _document_response(notice):
    response = FileResponse(
        notice.document.open("rb"),
        as_attachment=True,
        filename=f"{notice.sha256[:12]}.{notice.document.name.rsplit('.', 1)[-1]}",
        content_type=notice.mime_type or "application/octet-stream",
    )
    # Even if a browser renders it inline, the file cannot run script or reach the site's origin.
    response.headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response


@require_safe
@ratelimit("search", limit=60, window=60, methods=("GET", "HEAD"))
def register(request):
    form = SearchForm(request.GET)
    cursor = request.GET.get("cursor")
    page = search(form.cleaned_data, cursor) if form.is_valid() else None
    # Result pages are endless permutations of the same records; only the plain register is worth indexing.
    meta = (
        REGISTER
        if form.is_valid() and not form.is_filtered() and not cursor
        else replace(REGISTER, robots="noindex, follow")
    )

    if request.htmx and cursor:
        template = "notices/_page.html"
    elif request.htmx:
        template = "notices/_results.html"
    else:
        template = "notices/register.html"
    context = {"meta": meta, "form": form, "page": page, "cursor": cursor}
    response = render(request, template, context, status=400 if form.errors else 200)
    patch_vary_headers(response, ["HX-Request"])
    return response


def _public(public_id):
    notices = Notice.objects.select_related("issuer__country", "amends__issuer").filter(
        status__in=[Notice.Status.PUBLISHED, Notice.Status.WITHDRAWN]
    )
    return get_object_or_404(notices, public_id=public_id)


@require_safe
def notice(request, public_id):
    n = _public(public_id)
    amendments = n.amendments.filter(status=Notice.Status.PUBLISHED).select_related("issuer").order_by("issued_on")
    context = {
        "meta": notice_meta(n),
        "notice": n,
        "holidays": n.holidays.all(),
        "amendments": list(amendments),
        "amends": n.amends if n.amends and n.amends.is_public else None,
    }
    return render(request, "notices/notice.html", context)


@require_safe
@ratelimit("public-document", limit=30, window=60, methods=("GET", "HEAD"))
def public_document(request, public_id):
    return _document_response(_public(public_id))
