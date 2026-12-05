from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm
from django.utils.translation import gettext_lazy as _

User = get_user_model()


class ForgotPasswordForm(forms.Form):
    email = forms.EmailField(label=_("Email address"), max_length=254)


class ResetPasswordForm(SetPasswordForm):
    code = forms.CharField(label=_("Code from the email"), max_length=12)
    field_order = ["code", "new_password1", "new_password2"]


class CodeForm(forms.Form):
    code = forms.CharField(label=_("Code"), max_length=20)


def validate_unique_email(email, exclude_pk=None):
    if not email:
        return
    taken = User.objects.filter(email__iexact=email).exclude(pk=exclude_pk).exists()
    if taken:
        raise forms.ValidationError(_("Another account already uses this email address."))
