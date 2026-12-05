from allauth.socialaccount.providers.google import views as google_views
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_safe

from .security.ratelimit import ratelimit
from .seo import Meta

HOME = Meta(
    title=_("Daftar: Pakistan & Gulf holiday notices archive"),
    description=_(
        "An open archive of official holiday circulars from Pakistan and the Gulf, each kept with its "
        "Wayback snapshot, SHA-256 fingerprint and searchable text."
    ),
    path="/",
    i18n=True,
)
ABOUT = Meta(
    title=_("About Daftar: why official notices need an archive"),
    description=_(
        "Why Daftar keeps verifiable copies of government holiday circulars, how each document is "
        "fingerprinted, and how you can contribute."
    ),
    path="/about/",
    breadcrumbs=((_("About"), "/about/"),),
    i18n=True,
)
LOGIN = Meta(
    title="Sign in · Daftar",
    description="Reviewer sign-in for the Daftar archive of Pakistani and Gulf government holiday notices.",
    path="/accounts/login/",
    robots="noindex, nofollow",
    breadcrumbs=(("Sign in", "/accounts/login/"),),
)

PRINCIPLES = [
    (
        _("Kept"),
        _("Every circular is stored with a Wayback snapshot, so a moved or deleted link is never the end of it."),
    ),
    (_("Verifiable"), _("A SHA-256 fingerprint proves the file you read is the file that was issued.")),
    (_("Connected"), _("Amendments link back to the notice they replace, so the latest word is always clear.")),
    (_("Readable"), _("Full text in English, Urdu and Arabic, searchable by issuer, scope and date.")),
]
COVERAGE = [
    ("PK", _("Pakistan"), "Cabinet Division, Establishment Division, State Bank, PSX"),
    ("AE", _("United Arab Emirates"), "FAHR, Central Bank of the UAE, DFM, ADX"),
    ("SA", _("Saudi Arabia"), "HRSD, SAMA, Tadawul"),
    ("QA", _("Qatar"), "Amiri Diwan, QCB, QSE"),
    ("KW", _("Kuwait"), "Civil Service Commission, CBK, Boursa Kuwait"),
    ("BH", _("Bahrain"), "Prime Minister's Court, CBB, Bahrain Bourse"),
    ("OM", _("Oman"), "Ministry of Labour, CBO, MSX"),
]


@require_safe
def home(request):
    return render(request, "core/home.html", {"meta": HOME, "principles": PRINCIPLES, "coverage": COVERAGE})


@require_safe
def about(request):
    return render(request, "core/about.html", {"meta": ABOUT})


@method_decorator(ratelimit("login", limit=5, window=300), name="post")
class LoginView(auth_views.LoginView):
    template_name = "registration/login.html"
    redirect_authenticated_user = True
    extra_context = {"meta": LOGIN}

    def get_context_data(self, **kwargs):
        return super().get_context_data(google_signin=settings.GOOGLE_SIGNIN_ENABLED, **kwargs)


def google_start(request):
    if request.method != "POST":
        return redirect("login")
    return google_views.oauth2_login(request)


@require_safe
def google_cancelled(request):
    messages.info(request, _("Google sign-in was cancelled."))
    return redirect("login")


@require_safe
@cache_control(max_age=86400, public=True)
def robots_txt(request):
    lines = [
        "User-agent: *",
        "Disallow: /accounts/",
        "Disallow: /desk/",
        "Disallow: /media/",
        "",
        f"Sitemap: {request.build_absolute_uri(reverse('sitemap'))}",
    ]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain; charset=utf-8")


@require_safe
@cache_control(max_age=86400, public=True)
def security_txt(request):
    body = (
        "Contact: https://github.com/ahmershahdev/daftar/security/advisories/new\n"
        "Expires: 2027-12-31T23:59:59Z\n"
        "Preferred-Languages: en, ur\n"
        "Policy: https://github.com/ahmershahdev/daftar/blob/main/SECURITY.md\n"
    )
    return HttpResponse(body, content_type="text/plain; charset=utf-8")


def _error_meta(title, path):
    return Meta(
        title=title,
        description=_("This page of the Daftar archive of government holiday notices could not be shown."),
        path=path,
        robots="noindex, nofollow",
    )


def page_not_found(request, exception):
    return render(
        request, "errors/404.html", {"meta": _error_meta(_("Page not found · Daftar"), request.path)}, status=404
    )


def server_error(request):
    return render(
        request, "errors/500.html", {"meta": _error_meta(_("Something went wrong · Daftar"), "/")}, status=500
    )


def permission_denied(request, exception):
    return render(
        request, "errors/403.html", {"meta": _error_meta(_("Access denied · Daftar"), request.path)}, status=403
    )


def csrf_failure(request, reason=""):
    return render(
        request,
        "errors/403.html",
        {"meta": _error_meta(_("Session expired · Daftar"), request.path), "csrf": True},
        status=403,
    )
