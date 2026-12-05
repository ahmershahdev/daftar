from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import m2m_changed, post_save, pre_save
from django.dispatch import receiver
from django.utils.translation import gettext as _

from . import alerts, audit, sessions
from .devices import describe

User = get_user_model()
WATCHED = ("is_active", "is_staff", "is_superuser", "email", "password")


def _method(request):
    path = request.path if request else ""
    if path.startswith("/accounts/google/"):
        return "google"
    return "admin" if "/login/" in path and not path.startswith("/accounts/") else "password"


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    if request is None:
        return
    key = sessions.device_key(request)
    new_device = sessions.is_new_device(user, key)
    method = _method(request)
    sessions.start(request, user, method)
    device = describe(request.META.get("HTTP_USER_AGENT", ""))
    audit.record("login", request=request, actor=user, method=method, device=key, device_label=device)
    if new_device:
        alerts.security_notice(
            user,
            _("New sign-in to your account"),
            _("Your Daftar account was signed in from %(device)s.") % {"device": device},
        )


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if request is None or user is None:
        return
    if sid := request.session.get("sid"):
        sessions.revoke(user, sid)
    audit.record("logout", request=request, actor=user)


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    username = str(credentials.get("username", ""))[:150]
    audit.record("login_failed", request=request, target=username)


@receiver(pre_save, sender=User)
def remember_old_values(sender, instance, **kwargs):
    if instance.pk:
        old = User.objects.filter(pk=instance.pk).values(*WATCHED).first()
        instance._before = old or {}


@receiver(post_save, sender=User)
def on_user_saved(sender, instance, created, **kwargs):
    before = getattr(instance, "_before", None)
    if created or not before:
        return
    changed = {f for f in WATCHED if before.get(f) != getattr(instance, f)}
    if "password" in changed:
        sessions.revoke_all(instance, keep_sid=getattr(instance, "_keep_sid", None))
        audit.record("password_changed", actor=instance, target=instance.get_username())
    if "is_active" in changed and not instance.is_active:
        sessions.revoke_all(instance)
        audit.record("user_disabled", target=instance.get_username())
    privileges = changed & {"is_staff", "is_superuser", "is_active"}
    if privileges:
        audit.record(
            "privileges_changed",
            target=instance.get_username(),
            **{f: [before[f], getattr(instance, f)] for f in sorted(privileges)},
        )
        alerts.security_notice(
            instance,
            _("Your account access changed"),
            _("An administrator changed these settings on your account: %(fields)s.")
            % {"fields": ", ".join(sorted(f.replace("is_", "") for f in privileges))},
            admins=True,
        )
    if "email" in changed:
        audit.record("email_changed", target=instance.get_username())


@receiver(m2m_changed, sender=User.groups.through)
@receiver(m2m_changed, sender=User.user_permissions.through)
def on_permissions_changed(sender, instance, action, pk_set, **kwargs):
    if action not in ("post_add", "post_remove", "post_clear") or not isinstance(instance, User):
        return
    kind = "groups" if sender is User.groups.through else "permissions"
    audit.record(
        "privileges_changed", target=instance.get_username(), change=action[5:], kind=kind, ids=sorted(pk_set or [])
    )
    instance._perm_cache = None
    alerts.security_notice(
        instance,
        _("Your account access changed"),
        _("An administrator changed the %(kind)s on your account.") % {"kind": kind},
        admins=True,
    )
