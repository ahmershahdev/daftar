import uuid

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.contrib.postgres.search import SearchVector, SearchVectorField
from django.core.validators import RegexValidator, URLValidator
from django.db import models
from django.db.models import F, Func, Q, Value
from django.db.models.functions import Concat, Left, Lower
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

from apps.core.security.fields import EncryptedTextField
from apps.core.security.uploads import SafeUploadValidator

from .textfold import FOLD_FROM, FOLD_TO

https_only = URLValidator(schemes=["https", "http"])
sha256_hex = RegexValidator(r"^[0-9a-f]{64}$", _("Must be a lowercase SHA-256 hex digest."))


# A tsvector cannot exceed 1 MB, and an over-long OCR dump would make the whole row fail to save.
SEARCH_TEXT_CHARS = 200_000


def document_path(instance, filename):
    # Content-addressed; the uploaded name never reaches the filesystem.
    ext = filename.rsplit(".", 1)[-1].lower()
    return f"documents/{instance.sha256[:2]}/{instance.sha256}.{ext}"


SLUG_MAX = 80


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

    class Job(models.TextChoices):
        PENDING = "pending", _("Pending")
        RUNNING = "running", _("Running")
        DONE = "done", _("Done")
        FAILED = "failed", _("Failed")
        SKIPPED = "skipped", _("Skipped")

    class TextMethod(models.TextChoices):
        PDF_TEXT = "pdf_text", _("Embedded PDF text")
        OCR = "ocr", _("OCR")
        NONE = "none", _("No text found")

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
    mime_type = models.CharField(max_length=40, blank=True, editable=False)
    scan_result = models.CharField(
        max_length=10, choices=[("clean", _("Clean")), ("skipped", _("Not scanned"))], blank=True, editable=False
    )
    text = models.TextField(blank=True)
    text_method = models.CharField(max_length=10, choices=TextMethod.choices, blank=True, editable=False)

    archive_status = models.CharField(max_length=10, choices=Job.choices, default=Job.PENDING, editable=False)
    extraction_status = models.CharField(max_length=10, choices=Job.choices, default=Job.PENDING, editable=False)
    processing_error = models.TextField(blank=True, editable=False)

    search_vector = models.GeneratedField(
        expression=SearchVector("title", "reference_number", weight="A", config="english")
        + SearchVector(Left("text", SEARCH_TEXT_CHARS), weight="B", config="english"),
        output_field=SearchVectorField(),
        db_persist=True,
    )
    search_folded = models.GeneratedField(
        expression=Func(
            Lower(Concat("title", Value(" "), "reference_number", Value(" "), Left("text", SEARCH_TEXT_CHARS))),
            Value(FOLD_FROM),
            Value(FOLD_TO),
            function="translate",
        ),
        output_field=models.TextField(),
        db_persist=True,
    )

    submitter_contact = EncryptedTextField(blank=True, help_text=_("Stored encrypted; never shown publicly."))

    # Incremented on every save; see services.update_notice for the compare-and-swap.
    version = models.PositiveIntegerField(default=1, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-issued_on", "-id"]
        indexes = [
            models.Index(fields=["issuer", "-issued_on"]),
            models.Index(fields=["status", "-issued_on"]),
            GinIndex(fields=["search_vector"], name="notice_search_vector"),
            GinIndex(OpClass("search_folded", name="gin_trgm_ops"), name="notice_search_folded_trgm"),
        ]
        constraints = [
            models.CheckConstraint(condition=~Q(amends=F("id")), name="notice_cannot_amend_itself"),
        ]
        permissions = [("publish_notice", "Can publish, withdraw and restore notices")]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        if slug := self.slug:
            return reverse("notice", args=[self.public_id, slug])
        return reverse("notice", args=[self.public_id])

    @property
    def slug(self):
        """Readable part of the public URL. The UUID alone identifies the notice; the slug only follows the title."""
        slug = slugify(self.title)
        if len(slug) > SLUG_MAX:
            slug = slug[:SLUG_MAX].rsplit("-", 1)[0]
        # /notices/<uuid>/document/ is the PDF download, so a title that slugifies to "document" gets no slug.
        return "" if slug == "document" else slug

    @property
    def is_public(self):
        return self.status in (self.Status.PUBLISHED, self.Status.WITHDRAWN)

    @property
    def source_link(self):
        return _web_url(self.source_url)

    @property
    def archive_link(self):
        return _web_url(self.wayback_url)


def _web_url(url):
    # Rows saved without full_clean() never ran the URL validator, so a javascript: link must not reach an href.
    return url if url.startswith(("https://", "http://")) else ""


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

    @property
    def days(self):
        return (self.ends_on - self.starts_on).days + 1


class Revision(models.Model):
    """One entry in a notice's history. Rows are never changed or deleted; a database trigger enforces it."""

    class Action(models.TextChoices):
        CREATED = "created", _("Added")
        EDITED = "edited", _("Edited")
        SUBMITTED = "submitted", _("Sent for review")
        RETURNED = "returned", _("Sent back to draft")
        PUBLISHED = "published", _("Published")
        WITHDRAWN = "withdrawn", _("Withdrawn")
        RESTORED = "restored", _("Restored")

    notice = models.ForeignKey(Notice, on_delete=models.PROTECT, related_name="revisions")
    version = models.PositiveIntegerField()
    action = models.CharField(max_length=10, choices=Action.choices)
    editor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    # Kept separately so the history still names the editor after their account is deleted.
    editor_name = models.CharField(max_length=150, blank=True)
    changes = models.JSONField(default=dict, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["notice", "version", "pk"]
        indexes = [models.Index(fields=["notice", "-created_at"])]

    def __str__(self):
        return f"{self.notice_id} v{self.version} {self.action}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Revisions are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Revisions are append-only.")
