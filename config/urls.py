from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.urls import include, path, re_path

from apps.notices.exports import NoticeFeed, citation, export
from apps.notices.views import notice, og_image, public_document, register, verify

admin.site.site_header = "Daftar"
admin.site.site_title = "Daftar admin"
admin.site.index_title = "Archive"

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("desk/", include("apps.notices.urls")),
    path("api/v1/", include("apps.notices.api_urls")),
    path("notices/<uuid:public_id>/document/", public_document, name="notice_document"),
    path("notices/<uuid:public_id>/og.png", og_image, name="notice_og_image"),
    re_path(r"^notices/(?P<public_id>[0-9a-f-]{36})/cite\.(?P<fmt>bib|json)$", citation, name="notice_citation"),
    path("notices/feed/", NoticeFeed(), name="notice_feed"),
    re_path(r"^notices/export\.(?P<fmt>csv|json)$", export, name="notice_export"),
    path("", include("apps.core.site_urls")),
]
# English stays unprefixed so existing links keep working; Urdu and Arabic live under /ur/ and /ar/.
urlpatterns += i18n_patterns(
    path("", include("apps.core.urls")),
    path("notices/", register, name="register"),
    path("verify/", verify, name="verify"),
    path("notices/<uuid:public_id>/", notice, name="notice"),
    path("notices/<uuid:public_id>/<slug:slug>/", notice, name="notice"),
    prefix_default_language=False,
)

handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.page_not_found"
handler500 = "apps.core.views.server_error"
