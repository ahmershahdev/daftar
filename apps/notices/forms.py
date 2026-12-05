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


class NoticeEditForm(forms.ModelForm):
    amends_id = forms.UUIDField(
        label=_("Amends notice (ID)"),
        required=False,
        help_text=_("The ID from the public page of the notice this one changes."),
    )
    note = forms.CharField(
        label=_("Reason for the change"),
        required=False,
        max_length=1000,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    version = forms.IntegerField(widget=forms.HiddenInput)

    class Meta:
        model = Notice
        fields = ["title", "issuer", "issued_on", "scope", "reference_number", "source_url", "text"]
        widgets = {
            "issued_on": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "text": forms.Textarea(attrs={"rows": 12, "dir": "auto"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["issuer"].queryset = Issuer.objects.select_related("country")
        if self.instance.amends_id and not self.is_bound:
            self.initial["amends_id"] = self.instance.amends.public_id
        self.initial.setdefault("version", self.instance.version)

    def clean_amends_id(self):
        value = self.cleaned_data["amends_id"]
        if value is None:
            return None
        if value == self.instance.public_id:
            raise forms.ValidationError(_("A notice cannot amend itself."))
        target = Notice.objects.filter(public_id=value).first()
        if target is None:
            raise forms.ValidationError(_("No notice has this ID."))
        return target

    def changes(self):
        data = {name: self.cleaned_data[name] for name in self.Meta.fields}
        data["amends"] = self.cleaned_data["amends_id"]
        return data


class HolidayForm(forms.Form):
    name = forms.CharField(label=_("Holiday"), max_length=200)
    starts_on = forms.DateField(label=_("From"), widget=forms.DateInput(attrs={"type": "date"}))
    ends_on = forms.DateField(label=_("To"), widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        data = super().clean()
        if data.get("starts_on") and data.get("ends_on") and data["ends_on"] < data["starts_on"]:
            self.add_error("ends_on", _("The end date is before the start date."))
        return data


HolidayFormSet = forms.formset_factory(HolidayForm, extra=1, can_delete=True, max_num=60, validate_max=True)


def holidays_from(formset):
    return [
        {k: f.cleaned_data[k] for k in ("name", "starts_on", "ends_on")}
        for f in formset.forms
        if f.cleaned_data and not f.cleaned_data.get("DELETE")
    ]


class TransitionForm(forms.Form):
    version = forms.IntegerField(widget=forms.HiddenInput)
    note = forms.CharField(required=False, max_length=1000, widget=forms.Textarea(attrs={"rows": 2}))
