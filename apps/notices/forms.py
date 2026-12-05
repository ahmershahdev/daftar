from django import forms
from django.utils.translation import gettext_lazy as _

from apps.core.security.uploads import SafeUploadValidator

from .models import Country, Issuer, Notice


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


class SearchForm(forms.Form):
    SORTS = [("relevance", _("Best match")), ("newest", _("Newest first")), ("oldest", _("Oldest first"))]

    q = forms.CharField(
        label=_("Search"),
        required=False,
        max_length=200,
        widget=forms.SearchInput(attrs={"placeholder": _("Eid ul-Fitr, عید الفطر, circular number…"), "dir": "auto"}),
    )
    country = forms.ModelChoiceField(
        label=_("Country"), queryset=Country.objects.all(), required=False, empty_label=_("All countries")
    )
    issuer = forms.ModelChoiceField(
        label=_("Issued by"),
        queryset=Issuer.objects.select_related("country"),
        required=False,
        empty_label=_("Any issuer"),
    )
    scope = forms.ChoiceField(label=_("Applies to"), choices=[("", _("Anyone")), *Notice.Scope.choices], required=False)
    issued_from = forms.DateField(label=_("From"), required=False, widget=forms.DateInput(attrs={"type": "date"}))
    issued_to = forms.DateField(label=_("To"), required=False, widget=forms.DateInput(attrs={"type": "date"}))
    sort = forms.ChoiceField(label=_("Sort"), choices=SORTS, required=False)

    def clean(self):
        data = super().clean()
        start, end = data.get("issued_from"), data.get("issued_to")
        if start and end and start > end:
            self.add_error("issued_to", _("The end date is before the start date."))
        return data

    def is_filtered(self):
        return any(v for k, v in self.cleaned_data.items() if k != "sort")
