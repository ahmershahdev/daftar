from django.contrib import admin, messages
from django.contrib.admin import ActionLocation
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.forms import UserChangeForm, UserCreationForm

from . import audit, sessions
from .forms import validate_unique_email
from .models import AuditEvent, TOTPDevice, UserSession

User = get_user_model()


class UniqueEmailMixin:
    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip()
        validate_unique_email(email, exclude_pk=self.instance.pk)
        return email


class CreateForm(UniqueEmailMixin, UserCreationForm):
    class Meta(UserCreationForm.Meta):
        fields = ("username", "email")


class ChangeForm(UniqueEmailMixin, UserChangeForm):
    pass


admin.site.unregister(User)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    add_form = CreateForm
    form = ChangeForm
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("username", "email", "password1", "password2")}),)
    list_display = ("username", "email", "is_active", "is_staff", "two_factor", "last_login")
    actions = ("sign_out_everywhere", "reset_two_factor")

    @admin.display(boolean=True, description="Two-factor")
    def two_factor(self, obj):
        return TOTPDevice.objects.filter(user=obj, confirmed_at__isnull=False).exists()

    @admin.action(description="Sign out of every browser")
    def sign_out_everywhere(self, request, queryset):
        for user in queryset:
            sessions.revoke_all(user)
            audit.record("sessions_revoked", request=request, target=user.get_username(), by_admin=True)
        self.message_user(request, "Selected users were signed out everywhere.", messages.SUCCESS)

    @admin.action(description="Reset two-factor (user must set it up again)")
    def reset_two_factor(self, request, queryset):
        for user in queryset:
            TOTPDevice.objects.filter(user=user).delete()
            user.recovery_codes.all().delete()
            sessions.revoke_all(user)
            audit.record("two_factor_disabled", request=request, target=user.get_username(), by_admin=True)
        self.message_user(request, "Two-factor was reset and those users were signed out.", messages.SUCCESS)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(UserSession)
class UserSessionAdmin(ReadOnlyAdmin):
    list_display = ("user", "device", "method", "ip", "created_at", "last_seen")
    list_filter = ("method",)
    search_fields = ("user__username", "ip")
    actions = ("sign_out",)

    @admin.action(description="Sign out selected browsers")
    def sign_out(self, request, queryset):
        count = queryset.count()
        for record in queryset:
            audit.record("session_revoked", request=request, target=record.user.get_username(), by_admin=True)
        queryset.delete()
        self.message_user(request, f"{count} browser(s) signed out.", messages.SUCCESS)

    def get_actions(self, request, action_location=ActionLocation.CHANGE_LIST):
        actions = super().get_actions(request, action_location)
        actions.pop("delete_selected", None)
        return actions


@admin.register(AuditEvent)
class AuditEventAdmin(ReadOnlyAdmin):
    list_display = ("created_at", "action", "actor_name", "target", "ip")
    list_filter = ("action",)
    search_fields = ("actor_name", "target", "ip")
    readonly_fields = [f.name for f in AuditEvent._meta.fields]

    def has_delete_permission(self, request, obj=None):
        return False
