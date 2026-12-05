import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode
from django.utils.translation import gettext as _

from . import sessions, totp
from .policy import requires_two_factor

ALWAYS_ALLOWED = ("/static/", "/media/", "/healthz", "/sw.js", "/favicon", "/robots.txt")


def _go(request, url):
    if request.headers.get("HX-Request") == "true":
        response = HttpResponse(status=204)
        response.headers["HX-Redirect"] = url
        return response
    return redirect(url)


def _with_next(name, request):
    return f"{reverse(name)}?{urlencode({'next': request.get_full_path()})}"


class AccountSecurityMiddleware:
    """Enforces session revocation, idle and absolute timeouts, and two-factor sign-in for every request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        checked = request.user.is_authenticated and not request.path.startswith(ALWAYS_ALLOWED)
        if checked and (response := self._check(request)):
            return response
        return self.get_response(request)

    def _sign_out(self, request, message):
        logout(request)
        messages.info(request, message)
        return _go(request, _with_next("login", request))

    def _check(self, request):
        user, session = request.user, request.session
        record = sessions.current(request)
        if record is None:
            if "sid" in session:
                return self._sign_out(request, _("You were signed out of this browser from another session."))
            record = sessions.start(request, user, "existing")

        now = int(time.time())
        if now - session.get("login_at", now) > settings.SESSION_COOKIE_AGE:
            return self._sign_out(request, _("Your session ended. Please sign in again."))
        if now - session.get("seen_at", now) > settings.SESSION_IDLE_TIMEOUT:
            return self._sign_out(request, _("You were signed out after a period of inactivity."))
        if now - session.get("seen_at", 0) > 60:
            session["seen_at"] = now
        sessions.touch(record)

        two_factor_paths = (reverse("accounts:two_factor_verify"), reverse("accounts:two_factor_setup"))
        if request.path in (*two_factor_paths, reverse("logout")):
            return None
        if not session.get("otp_ok"):
            if totp.is_enabled(user):
                return _go(request, _with_next("accounts:two_factor_verify", request))
            if requires_two_factor(user):
                return _go(request, _with_next("accounts:two_factor_setup", request))
        return None
