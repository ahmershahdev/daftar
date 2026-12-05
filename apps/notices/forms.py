from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.security.uploads import SafeUploadValidator

from .models import Issuer, Notice


class IngestForm(forms.Form):
    url = forms.URLField(
        label=_("Link to the notice"),
        required=False,
        max_length=1000,
        assume_scheme="https",
        widget=forms.URLInput(attrs={"placeholder": "https://", "autocomplete": "off", "spellcheck": "false"}),
    )
    document = forms.FileField(
        label=_("Or upload the file"),
        required=False,
        validators=[SafeUploadValidator()],
        widget=forms.ClearableFileInput(attrs={"accept": ".pdf,.png,.jpg,.jpeg,.webp"}),
    )
    title = forms.CharField(label=_("Title"), max_length=300)
    issuer = forms.ModelChoiceField(label=_("Issued by"), queryset=Issuer.objects.select_related("country"))
    issued_on = forms.DateField(label=_("Date issued"), widget=forms.DateInput(attrs={"type": "date"}))
    scope = forms.ChoiceField(label=_("Applies to"), choices=Notice.Scope.choices)
    reference_number = forms.CharField(label=_("Reference number"), max_length=120, required=False)

    def clean(self):
        data = super().clean()
        if bool(data.get("url")) == bool(data.get("document")):
            raise forms.ValidationError(_("Give either a link or a file, not both."))
        return data

    def catalogue_fields(self):
        keys = ("title", "issuer", "issued_on", "scope", "reference_number")
        return {k: self.cleaned_data[k] for k in keys}
