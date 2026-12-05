from django.urls import path

from . import offline, views

app_name = "core"

urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("offline/", offline.offline, name="offline"),
]
