import hashlib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from apps.core.security.ratelimit import hit
from apps.core.seo import Meta

from . import alerts, audit, codes, sessions, totp
from .forms import CodeForm, ForgotPasswordForm, ResetPasswordForm
from .models import AuditEvent, EmailCode, TOTPDevice, UserSession
from .policy import requires_two_factor

User = get_user_model()


def _meta(title, path, description, crumb):
    return Meta(
        title=title, description=description, path=path, robots="noindex, nofollow", breadcrumbs=((crumb, path),)
    )


FORGOT = _meta(
    gettext_lazy("Forgot password · Daftar"),
    "/accounts/password/forgot/",
    gettext_lazy("Reset the password for your Daftar reviewer account with a one-time code sent by email."),
    gettext_lazy("Forgot password"),
)
RESET = _meta(
    gettext_lazy("Choose a new password · Daftar"),
    "/accounts/password/reset/",
    gettext_lazy("Enter the code from your email and choose a new password for your Daftar reviewer account."),
    gettext_lazy("New password"),
)
SECURITY = _meta(
    gettext_lazy("Account security · Daftar"),
    "/accounts/security/",
    gettext_lazy("Manage your Daftar password, two-factor sign-in and the browsers signed in to your account."),
    gettext_lazy("Account security"),
)
CHANGE = _meta(
    gettext_lazy("Change password · Daftar"),
    "/accounts/password/change/",
    gettext_lazy("Change the password of your Daftar reviewer account. Other browsers are signed out afterwards."),
    gettext_lazy("Change password"),
)
SETUP = _meta(
    gettext_lazy("Set up two-factor sign-in · Daftar"),
    "/accounts/two-factor/setup/",
    gettext_lazy("Protect your Daftar account with an authenticator app that gives a new code every 30 seconds."),
    gettext_lazy("Two-factor sign-in"),
)
VERIFY = _meta(
    gettext_lazy("Two-factor sign-in · Daftar"),
    "/accounts/two-factor/verify/",
    gettext_lazy("Enter the code from your authenticator app, or a recovery code, to finish signing in to Daftar."),
    gettext_lazy("Two-factor sign-in"),
)


def _safe_next(request, fallback="core:home"):
    target = request.POST.get("next") or request.GET.get("next")
    if target and url_has_allowed_host_and_scheme(target, {request.get_host()}, require_https=request.is_secure()):
        return target
    return redirect(fallback).url


def _blocked(scope, ident, limit, window):
    key = hashlib.blake2b(f"{scope}|{ident}".encode(), digest_size=12).hexdigest()
    allowed, _reset = hit(key, limit, window)
    return not allowed


@never_cache
@require_http_methods(["GET", "POST"])
def forgot_password(request):
    form = ForgotPasswordForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        # The same answer whether or not the address exists, so the form cannot be used to find accounts.
        if user and not _blocked("reset-email", email, 3, 15 * 60):
            alerts.password_reset_code(user, codes.issue(user, EmailCode.Purpose.PASSWORD_RESET))
            audit.record("password_reset_requested", request=request, actor=user)
        request.session["reset_email"] = email
        messages.info(request, _("If an account uses that address, we have sent it a 6-digit code."))
        return redirect("accounts:reset_password")
    return render(request, "accounts/forgot.html", {"form": form, "meta": FORGOT})


@never_cache
@require_http_methods(["GET", "POST"])
def reset_password(request):
    email = request.session.get("reset_email")
    if not email:
        return redirect("accounts:forgot_password")
    user = User.objects.filter(email__iexact=email, is_active=True).first()
    form = ResetPasswordForm(user or User(), request.POST or None)
    if request.method == "POST" and form.is_valid():
        if user and codes.consume(user, EmailCode.Purpose.PASSWORD_RESET, form.cleaned_data["code"]):
            with transaction.atomic():
                form.save()
                audit.record("password_reset", request=request, actor=user)
            alerts.security_notice(user, _("Your password was changed"), _("Your Daftar password was reset."))
            request.session.pop("reset_email", None)
            messages.success(request, _("Password changed. Sign in with your new password."))
            return redirect("login")
        audit.record("password_reset_failed", request=request, target=email)
        form.add_error("code", _("That code is wrong or has expired. Request a new one if you need to."))
    return render(request, "accounts/reset.html", {"form": form, "email": email, "meta": RESET})


METHOD_LABELS = {
    "password": gettext_lazy("Password"),
    "google": gettext_lazy("Google"),
    "admin": gettext_lazy("Admin sign-in"),
    "existing": gettext_lazy("Password"),
}
ACTION_LABELS = {
    "login": gettext_lazy("Signed in"),
    "logout": gettext_lazy("Signed out"),
    "password_changed": gettext_lazy("Password changed"),
    "password_reset": gettext_lazy("Password reset"),
    "password_reset_requested": gettext_lazy("Password reset requested"),
    "two_factor_enabled": gettext_lazy("Two-factor turned on"),
    "two_factor_disabled": gettext_lazy("Two-factor turned off"),
    "two_factor_verified": gettext_lazy("Two-factor code accepted"),
    "two_factor_failed": gettext_lazy("Wrong two-factor code"),
    "recovery_codes_regenerated": gettext_lazy("New recovery codes"),
    "session_revoked": gettext_lazy("Browser signed out"),
    "sessions_revoked": gettext_lazy("Other browsers signed out"),
}


@require_safe
@never_cache
@login_required
def security(request):
    record = sessions.current(request)
    browsers = list(UserSession.objects.filter(user=request.user))
    for s in browsers:
        s.method_label = METHOD_LABELS.get(s.method, s.method)
        s.recent = (timezone.now() - s.last_seen).total_seconds() < 120
    events = list(AuditEvent.objects.filter(actor=request.user).order_by("-id")[:10])
    for e in events:
        e.label = ACTION_LABELS.get(e.action, e.action.replace("_", " ").capitalize())
    context = {
        "meta": SECURITY,
        "sessions": browsers,
        "current_sid": record.sid if record else None,
        "two_factor": totp.is_enabled(request.user),
        "two_factor_required": requires_two_factor(request.user),
        "recovery_left": totp.remaining_recovery_codes(request.user),
        "events": events,
    }
    return render(request, "accounts/security.html", context)


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def change_password(request):
    form = PasswordChangeForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.user
        user._keep_sid = request.session.get("sid")
        form.save()
        update_session_auth_hash(request, user)
        alerts.security_notice(user, _("Your password was changed"), _("Your Daftar password was changed."))
        messages.success(request, _("Password changed. Your other browsers have been signed out."))
        return redirect("accounts:security")
    return render(request, "accounts/password_change.html", {"form": form, "meta": CHANGE})


@login_required
@require_POST
def revoke_session(request, sid):
    if sessions.revoke(request.user, sid):
        audit.record("session_revoked", request=request)
        messages.success(request, _("That browser has been signed out."))
    return redirect("accounts:security")


@login_required
@require_POST
def revoke_other_sessions(request):
    count = sessions.revoke_all(request.user, keep_sid=request.session.get("sid"))
    audit.record("sessions_revoked", request=request, count=count)
    messages.success(request, _("Every other browser has been signed out."))
    return redirect("accounts:security")


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def two_factor_setup(request):
    user = request.user
    if totp.is_enabled(user):
        return redirect("accounts:security")
    device, _created = TOTPDevice.objects.get_or_create(user=user, defaults={"secret": totp.new_secret()})
    form = CodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        step = totp.matching_step(device.secret, form.cleaned_data["code"])
        if step is not None:
            device.confirmed_at = timezone.now()
            device.last_step = step
            device.save(update_fields=["confirmed_at", "last_step"])
            recovery = totp.new_recovery_codes(user)
            request.session.cycle_key()
            request.session["otp_ok"] = True
            audit.record("two_factor_enabled", request=request)
            alerts.security_notice(
                user, _("Two-factor sign-in turned on"), _("An authenticator app now protects your Daftar account.")
            )
            context = {"meta": SETUP, "codes": recovery, "next": _safe_next(request, "accounts:security")}
            return render(request, "accounts/recovery_codes.html", context)
        form.add_error("code", _("That code did not match. Check the time on your phone and try the newest code."))
    uri = totp.provisioning_uri(user, device.secret)
    context = {
        "meta": SETUP,
        "form": form,
        "qr": totp.qr_data_uri(uri),
        "secret": " ".join(device.secret[i : i + 4] for i in range(0, len(device.secret), 4)),
        "required": requires_two_factor(user),
        "next": request.GET.get("next", ""),
    }
    return render(request, "accounts/two_factor_setup.html", context)


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def two_factor_verify(request):
    user = request.user
    if request.session.get("otp_ok") or not totp.is_enabled(user):
        return redirect(_safe_next(request))
    form = CodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if _blocked("otp", user.pk, settings.TWO_FACTOR_MAX_ATTEMPTS, 5 * 60):
            form.add_error("code", _("Too many wrong codes. Wait a few minutes and try again."))
        else:
            code = form.cleaned_data["code"]
            used_recovery = False
            ok = totp.verify(user, code)
            if not ok and "-" in code and totp.use_recovery_code(user, code):
                ok = used_recovery = True
            if ok:
                request.session.cycle_key()
                request.session["otp_ok"] = True
                audit.record("two_factor_verified", request=request, recovery=used_recovery)
                if used_recovery:
                    alerts.security_notice(
                        user,
                        _("A recovery code was used"),
                        _("A recovery code was used to sign in. %(left)d remain.")
                        % {"left": totp.remaining_recovery_codes(user)},
                    )
                return redirect(_safe_next(request))
            audit.record("two_factor_failed", request=request)
            form.add_error("code", _("That code did not match. Try the newest code from your app."))
    context = {"meta": VERIFY, "form": form, "next": request.GET.get("next", "")}
    return render(request, "accounts/two_factor_verify.html", context)


@login_required
@require_POST
def two_factor_manage(request, action):
    user = request.user
    form = CodeForm(request.POST)
    if not (form.is_valid() and totp.verify(user, form.cleaned_data["code"])):
        messages.error(request, _("Enter a current code from your authenticator app to confirm."))
        return redirect("accounts:security")
    if action == "recovery":
        audit.record("recovery_codes_regenerated", request=request)
        context = {"meta": SETUP, "codes": totp.new_recovery_codes(user), "next": redirect("accounts:security").url}
        return render(request, "accounts/recovery_codes.html", context)
    if action == "reset" or (action == "disable" and not requires_two_factor(user)):
        TOTPDevice.objects.filter(user=user).delete()
        user.recovery_codes.all().delete()
        request.session["otp_ok"] = False
        audit.record("two_factor_disabled", request=request, reset=action == "reset")
        alerts.security_notice(
            user, _("Two-factor sign-in turned off"), _("The authenticator app was removed from your account.")
        )
        if action == "reset":
            return redirect("accounts:two_factor_setup")
        messages.success(request, _("Two-factor sign-in is off."))
    return redirect("accounts:security")
