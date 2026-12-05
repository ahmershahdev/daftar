from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from apps.notices.views import register

admin.site.site_header = "Daftar"
admin.site.site_title = "Daftar admin"
admin.site.index_title = "Archive"

urlpatterns = [
    path(settings.ADMIN_URL, admin.site.urls),
    path("desk/", include("apps.notices.urls")),
    path("notices/", register, name="register"),
    path("", include("apps.core.urls")),
]

handler403 = "apps.core.views.permission_denied"
handler404 = "apps.core.views.page_not_found"
handler500 = "apps.core.views.server_error"
