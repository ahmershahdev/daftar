from django.urls import path

from . import views

app_name = "notices"

urlpatterns = [
    path("", views.desk, name="desk"),
    path("new/", views.new, name="new"),
    path("notices/<uuid:public_id>/", views.detail, name="detail"),
    path("notices/<uuid:public_id>/edit/", views.edit, name="edit"),
    path("notices/<uuid:public_id>/status/<slug:action>/", views.change_status, name="change_status"),
    path("notices/<uuid:public_id>/reprocess/", views.reprocess, name="reprocess"),
    path("notices/<uuid:public_id>/document/", views.document, name="document"),
]
