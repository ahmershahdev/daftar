import hashlib
import re
from dataclasses import replace

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import Count
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import patch_vary_headers
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST, require_safe

from apps.core.security.ratelimit import ratelimit
from apps.core.security.safe_http import FetchError
from apps.core.seo import Meta

from . import og, review, services
from .forms import HolidayFormSet, IngestForm, NoticeEditForm, SearchForm, TransitionForm, holidays_from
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


def staff_permission(perm):
    """Signed-out visitors go to the sign-in page; signed-in users without the permission get a 403."""

    def decorator(view):
        return login_required(permission_required(perm, raise_exception=True)(view))

    return decorator


can_add = staff_permission("notices.add_notice")
can_change = staff_permission("notices.change_notice")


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
    status = request.GET.get("status", "")
    notices = Notice.objects.select_related("issuer__country").defer("text", "search_vector", "search_folded")
    if status in Notice.Status.values:
        notices = notices.filter(status=status)
    counts = dict(Notice.objects.values_list("status").annotate(n=Count("pk")))
    tabs = [("", _("All"), sum(counts.values()))] + [
        (value, label, counts.get(value, 0)) for value, label in Notice.Status.choices
    ]
    context = {
        "meta": _meta("Desk · Daftar", "/desk/"),
        "notices": notices.order_by("-updated_at")[:50],
        "tabs": tabs,
        "status": status,
    }
    return render(request, "notices/desk.html", context)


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
            if created:
                review.record_created(notice, request.user)
            return redirect(f"{notice_url(notice)}{'' if created else '?duplicate=1'}")
    meta = _meta("Add a notice · Daftar", "/desk/new/", (("Add a notice", "/desk/new/"),))
    return render(request, "notices/new.html", {"meta": meta, "form": form}, status=400 if form.errors else 200)


def notice_url(notice):
    return reverse("notices:detail", args=[notice.public_id])


@require_safe
@can_add
def detail(request, public_id):
    notice = get_object_or_404(Notice.objects.select_related("issuer__country", "amends"), public_id=public_id)
    if request.htmx:
        return render(request, "notices/_status.html", {"notice": notice})
    path = notice_url(notice)
    meta = _meta("Notice · Daftar", path, (("Notice", path),))
    context = {
        "meta": meta,
        "notice": notice,
        "duplicate": "duplicate" in request.GET,
        "actions": review.available(notice, request.user),
        "revisions": notice.revisions.order_by("-version", "-pk"),
        "holidays": notice.holidays.all(),
    }
    return render(request, "notices/detail.html", context)


@can_change
@ratelimit("desk-edit", limit=60, window=600)
def edit(request, public_id):
    notice = get_object_or_404(Notice.objects.select_related("amends"), public_id=public_id)
    initial_days = [{"name": h.name, "starts_on": h.starts_on, "ends_on": h.ends_on} for h in notice.holidays.all()]
    form = NoticeEditForm(request.POST or None, instance=notice)
    days = HolidayFormSet(request.POST or None, initial=initial_days, prefix="h")
    if request.method == "POST" and form.is_valid() and days.is_valid():
        try:
            _notice, changed = review.edit(
                notice.pk,
                request.user,
                form.cleaned_data["version"],
                form.changes(),
                holidays_from(days),
                form.cleaned_data["note"],
            )
        except services.StaleEdit:
            form.add_error(None, _("Someone else saved this notice while you were editing. Reload and try again."))
        except review.ReviewError as exc:
            form.add_error("note", str(exc))
        else:
            messages.success(request, _("Changes saved.") if changed else _("Nothing changed."))
            return redirect(notice_url(notice))
    path = f"{notice_url(notice)}edit/"
    meta = _meta("Edit notice · Daftar", path, (("Notice", notice_url(notice)), ("Edit", path)))
    context = {"meta": meta, "notice": notice, "form": form, "days": days}
    return render(request, "notices/edit.html", context, status=400 if request.method == "POST" else 200)


@require_POST
@can_add
def change_status(request, public_id, action):
    notice = get_object_or_404(Notice, public_id=public_id)
    form = TransitionForm(request.POST)
    if not form.is_valid():
        messages.error(request, _("The request was incomplete. Reload and try again."))
        return redirect(notice_url(notice))
    try:
        review.transition(notice.pk, action, request.user, form.cleaned_data["version"], form.cleaned_data["note"])
    except services.StaleEdit:
        messages.error(request, _("Someone else changed this notice first. Check it and try again."))
    except review.ReviewError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, _("Done: %(action)s.") % {"action": review.TRANSITIONS[action].label})
    return redirect(notice_url(notice))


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
def notice(request, public_id, slug=""):
    n = _public(public_id)
    if slug != n.slug:
        query = request.GET.urlencode()
        return redirect(n.get_absolute_url() + (f"?{query}" if query else ""), permanent=True)
    amendments = n.amendments.filter(status=Notice.Status.PUBLISHED).select_related("issuer").order_by("issued_on")
    context = {
        "meta": notice_meta(n),
        "notice": n,
        "holidays": n.holidays.all(),
        "amendments": list(amendments),
        "amends": n.amends if n.amends and n.amends.is_public else None,
        "history": review.public_history(n),
    }
    return render(request, "notices/notice.html", context)


@require_safe
@ratelimit("public-document", limit=30, window=60, methods=("GET", "HEAD"))
def public_document(request, public_id):
    return _document_response(_public(public_id))


@require_safe
@ratelimit("og-image", limit=60, window=60, methods=("GET", "HEAD"))
def og_image(request, public_id):
    n = _public(public_id)
    key = f"og:v1:{n.public_id}:{n.version}:{n.status}:{n.updated_at.timestamp()}"
    png = cache.get(key)
    if png is None:
        png = og.render(n)
        cache.set(key, png, 60 * 60 * 24 * 7)
    response = HttpResponse(png, content_type="image/png")
    response.headers["Cache-Control"] = "public, max-age=86400"
    response.headers["ETag"] = f'"{hashlib.sha256(key.encode()).hexdigest()[:20]}"'
    return response


VERIFY = Meta(
    title=_("Verify a holiday notice · Daftar"),
    description=_(
        "Check whether a PDF matches an archived official notice. The SHA-256 fingerprint is computed "
        "in your browser; the file is never uploaded."
    ),
    path="/verify/",
    breadcrumbs=((_("Verify"), "/verify/"),),
    i18n=True,
)
SHA256 = re.compile(r"^[0-9a-f]{64}$")


@require_safe
@ratelimit("verify", limit=60, window=60, methods=("GET", "HEAD"))
def verify(request):
    raw = request.GET.get("sha256", "").strip().lower()
    context = {"meta": VERIFY, "sha256": raw[:64], "checked": bool(raw)}
    if raw:
        context["valid"] = bool(SHA256.match(raw))
        if context["valid"]:
            context["match"] = (
                Notice.objects.select_related("issuer__country")
                .filter(sha256=raw, status__in=[Notice.Status.PUBLISHED, Notice.Status.WITHDRAWN])
                .first()
            )
    response = render(request, "notices/verify.html", context)
    if raw:
        response.headers["X-Robots-Tag"] = "noindex"
    return response
