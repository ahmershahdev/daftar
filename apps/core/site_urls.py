from allauth.socialaccount.providers.google.provider import GoogleProvider
from allauth.socialaccount.providers.oauth2.urls import default_urlpatterns
from django.contrib.auth import views as auth_views
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path
from django.views.decorators.cache import cache_page

from . import llms, offline, views
from .sitemaps import NoticeSitemap, StaticSitemap

urlpatterns = [
    path("accounts/login/", views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/google/login/", views.google_start, name="google_login"),
    path("accounts/", include("apps.accounts.urls")),
    # Only Google's login and callback routes: allauth's sign-up, password and connection pages stay unrouted.
    path("accounts/", include(default_urlpatterns(GoogleProvider))),
    path("accounts/google/cancelled/", views.google_cancelled, name="socialaccount_login_cancelled"),
    path("accounts/google/error/", views.google_cancelled, name="socialaccount_login_error"),
    path("sw.js", offline.service_worker, name="service_worker"),
    path("healthz", offline.healthz, name="healthz"),
    path("robots.txt", views.robots_txt, name="robots"),
    path("llms.txt", llms.llms_txt, name="llms"),
    path("llms-full.txt", llms.llms_full_txt, name="llms_full"),
    path(".well-known/security.txt", views.security_txt, name="security_txt"),
    path(
        "sitemap.xml",
        cache_page(60 * 60)(sitemap),
        {"sitemaps": {"static": StaticSitemap, "notices": NoticeSitemap}},
        name="sitemap",
    ),
]
