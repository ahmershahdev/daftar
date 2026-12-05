from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.shortcuts import redirect
from django.utils.translation import gettext as _


class ClosedAccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request):
        return False


def refuse(request, message):
    messages.error(request, message)
    raise ImmediateHttpResponse(redirect("login"))


class StaffGoogleAdapter(DefaultSocialAccountAdapter):
    """Let a Google account in only when it belongs to an active staff account that already exists."""

    def is_open_for_signup(self, request, sociallogin):
        return False

    def pre_social_login(self, request, sociallogin):
        if sociallogin.is_existing:
            user = sociallogin.user
        else:
            emails = [e.email.lower() for e in sociallogin.email_addresses if e.verified]
            # Matching on a verified address only: an unverified one could belong to anybody.
            if not emails:
                refuse(request, _("Google did not confirm an email address for this account."))
            users = list(get_user_model().objects.filter(email__iexact=emails[0], is_active=True)[:2])
            if len(users) != 1:
                refuse(request, _("No reviewer account uses this Google address. Ask an administrator to add you."))
            user = users[0]
        email = (user.email or "").lower()
        domain = email.rpartition("@")[2]
        if settings.GOOGLE_ALLOWED_DOMAINS and domain not in settings.GOOGLE_ALLOWED_DOMAINS:
            refuse(request, _("Google sign-in is not allowed for this email domain."))
        if not user.is_active:
            refuse(request, _("This account is disabled."))
        if not sociallogin.is_existing:
            sociallogin.connect(request, user)

    def on_authentication_error(self, request, provider, error=None, exception=None, extra_context=None):
        refuse(request, _("Google sign-in did not complete. Try again."))
