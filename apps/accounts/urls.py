from django.urls import path, re_path

from . import views

app_name = "accounts"

urlpatterns = [
    path("security/", views.security, name="security"),
    path("password/forgot/", views.forgot_password, name="forgot_password"),
    path("password/reset/", views.reset_password, name="reset_password"),
    path("password/change/", views.change_password, name="change_password"),
    path("sessions/sign-out-others/", views.revoke_other_sessions, name="revoke_other_sessions"),
    re_path(r"^sessions/(?P<sid>[A-Za-z0-9_-]{20,64})/sign-out/$", views.revoke_session, name="revoke_session"),
    path("two-factor/setup/", views.two_factor_setup, name="two_factor_setup"),
    path("two-factor/verify/", views.two_factor_verify, name="two_factor_verify"),
    re_path(r"^two-factor/(?P<action>recovery|reset|disable)/$", views.two_factor_manage, name="two_factor_manage"),
]
