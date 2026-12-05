from django.urls import path, re_path

from . import api

app_name = "api"

urlpatterns = [
    path("notices/", api.notices, name="notices"),
    path("notices/<uuid:public_id>/", api.notice, name="notice"),
    path("issuers/", api.issuers, name="issuers"),
    path("holidays/", api.holidays, name="holidays"),
    re_path(r"^.*$", api.not_found),
]
