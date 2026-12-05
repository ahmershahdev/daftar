from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError

from apps.core.security.uploads import sha256

from .models import Country, Holiday, Issuer, Notice, Revision


@admin.register(Country)
class CountryAdmin(admin.ModelAdmin):
    list_display = ["code", "name"]
    search_fields = ["name", "code"]


@admin.register(Issuer)
class IssuerAdmin(admin.ModelAdmin):
    list_display = ["name", "country", "kind"]
    list_filter = ["country", "kind"]
    search_fields = ["name"]
    prepopulated_fields = {"slug": ["name"]}


class HolidayInline(admin.TabularInline):
    model = Holiday
    extra = 0

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class NoticeForm(forms.ModelForm):
    class Meta:
        model = Notice
        fields = [
            "title",
            "issuer",
            "reference_number",
            "issued_on",
            "scope",
            "status",
            "amends",
            "source_url",
            "wayback_url",
            "document",
            "text",
            "submitter_contact",
        ]

    def clean_document(self):
        upload = self.cleaned_data["document"]
        if "document" in self.changed_data:
            digest = sha256(upload)
            if Notice.objects.filter(sha256=digest).exclude(pk=self.instance.pk).exists():
                raise ValidationError("This exact file is already archived.")
            self.instance.sha256 = digest
        return upload


@admin.register(Notice)
class NoticeAdmin(admin.ModelAdmin):
    form = NoticeForm
    list_display = ["title", "issuer", "issued_on", "scope", "status"]
    list_filter = ["status", "scope", "issuer__country"]
    search_fields = ["title", "reference_number"]
    date_hierarchy = "issued_on"
    autocomplete_fields = ["issuer", "amends"]
    readonly_fields = ["public_id", "sha256", "version", "created_at", "updated_at"]
    inlines = [HolidayInline]
    list_select_related = ["issuer__country"]

    # Edits go through the desk so every change lands in the notice's history.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Revision)
class RevisionAdmin(admin.ModelAdmin):
    list_display = ["notice", "version", "action", "editor_name", "created_at"]
    list_filter = ["action"]
    search_fields = ["notice__title", "editor_name", "note"]
    list_select_related = ["notice"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
