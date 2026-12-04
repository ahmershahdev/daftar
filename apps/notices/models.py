import uuid

from django.core.validators import RegexValidator, URLValidator
from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _

from apps.core.security.fields import EncryptedTextField
from apps.core.security.uploads import SafeUploadValidator

https_only = URLValidator(schemes=["https", "http"])
sha256_hex = RegexValidator(r"^[0-9a-f]{64}$", _("Must be a lowercase SHA-256 hex digest."))


def document_path(instance, filename):
    # Content-addressed; the uploaded name never reaches the filesystem.
    ext = filename.rsplit(".", 1)[-1].lower()
    return f"documents/{instance.sha256[:2]}/{instance.sha256}.{ext}"


class Country(models.Model):
    code = models.CharField(
        primary_key=True, max_length=2, validators=[RegexValidator(r"^[A-Z]{2}$", _("ISO 3166-1 alpha-2"))]
    )
    name = models.CharField(max_length=80, unique=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = _("countries")

    def __str__(self):
        return self.name


class Issuer(models.Model):
    class Kind(models.TextChoices):
        CABINET = "cabinet", _("Cabinet / Prime Minister's office")
        CIVIL_SERVICE = "civil_service", _("Civil service / establishment")
        CENTRAL_BANK = "central_bank", _("Central bank")
        EXCHANGE = "exchange", _("Stock exchange")
        MINISTRY = "ministry", _("Ministry or department")
        PROVINCIAL = "provincial", _("Provincial or emirate government")
        OTHER = "other", _("Other")

    country = models.ForeignKey(Country, on_delete=models.PROTECT, related_name="issuers")
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    website = models.URLField(blank=True, validators=[https_only])

    class Meta:
        ordering = ["country", "name"]
        constraints = [models.UniqueConstraint(fields=["country", "slug"], name="issuer_unique_slug_per_country")]

    def __str__(self):
        return f"{self.name} ({self.country_id})"


class Notice(models.Model):
    class Scope(models.TextChoices):
        ALL_GOVERNMENT = "all_government", _("All government offices")
        BANKS = "banks", _("Banks")
        EXCHANGE = "exchange", _("Stock exchange")
        MINISTRY = "ministry", _("One ministry or department")
        PROVINCE = "province", _("One province or emirate")
        PUBLIC = "public", _("General public")

    class Status(models.TextChoices):
        DRAFT = "draft", _("Draft")
        REVIEW = "review", _("In review")
        PUBLISHED = "published", _("Published")
        WITHDRAWN = "withdrawn", _("Withdrawn")

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    title = models.CharField(max_length=300)
    issuer = models.ForeignKey(Issuer, on_delete=models.PROTECT, related_name="notices")
    reference_number = models.CharField(max_length=120, blank=True)
    issued_on = models.DateField()
    scope = models.CharField(max_length=20, choices=Scope.choices)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    amends = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="amendments")

    source_url = models.URLField(max_length=1000, blank=True, validators=[https_only])
    wayback_url = models.URLField(max_length=1000, blank=True, validators=[https_only])
    document = models.FileField(upload_to=document_path, validators=[SafeUploadValidator()])
    sha256 = models.CharField(max_length=64, unique=True, validators=[sha256_hex], editable=False)
    text = models.TextField(blank=True)

    submitter_contact = EncryptedTextField(blank=True, help_text=_("Stored encrypted; never shown publicly."))

    # Incremented on every save; see services.update_notice for the compare-and-swap.
    version = models.PositiveIntegerField(default=1, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-issued_on", "-id"]
        indexes = [models.Index(fields=["issuer", "-issued_on"]), models.Index(fields=["status", "-issued_on"])]
        constraints = [
            models.CheckConstraint(condition=~Q(amends=F("id")), name="notice_cannot_amend_itself"),
        ]

    def __str__(self):
        return self.title


class Holiday(models.Model):
    notice = models.ForeignKey(Notice, on_delete=models.CASCADE, related_name="holidays")
    name = models.CharField(max_length=200)
    starts_on = models.DateField()
    ends_on = models.DateField()

    class Meta:
        ordering = ["starts_on"]
        constraints = [
            models.CheckConstraint(condition=Q(ends_on__gte=F("starts_on")), name="holiday_ends_after_start"),
        ]

    def __str__(self):
        return f"{self.name} ({self.starts_on:%Y-%m-%d})"
