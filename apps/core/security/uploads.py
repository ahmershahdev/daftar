import hashlib
import io
import logging
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.deconstruct import deconstructible
from django.utils.translation import gettext_lazy as _
from PIL import Image

from . import clamav

log = logging.getLogger("django.security.uploads")

SIGNATURES = {
    "application/pdf": (b"%PDF-",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/webp": (b"RIFF",),
}
EXTENSIONS = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}
# PDF names that run code or carry payloads. Names inside compressed object streams are left to ClamAV.
PDF_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia|XFA)\b")
Image.MAX_IMAGE_PIXELS = 60_000_000


def sniff(head: bytes):
    for mime, magics in SIGNATURES.items():
        if any(head.startswith(m) for m in magics):
            if mime == "image/webp" and head[8:12] != b"WEBP":
                continue
            return mime
    return None


def sha256(fileobj) -> str:
    digest = hashlib.sha256()
    fileobj.seek(0)
    for chunk in iter(lambda: fileobj.read(1024 * 1024), b""):
        digest.update(chunk)
    fileobj.seek(0)
    return digest.hexdigest()


def strip_image_metadata(fileobj, mime):
    """Re-encode an image to drop EXIF/GPS and compress it; returns a new BytesIO."""
    fmt = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}[mime]
    with Image.open(fileobj) as img:
        img.load()
        out = io.BytesIO()
        options = {"optimize": True}
        if fmt in {"JPEG", "WEBP"}:
            options["quality"] = 85
        img.convert("RGBA" if fmt != "JPEG" and img.mode in {"RGBA", "LA", "P"} else "RGB").save(out, fmt, **options)
    out.seek(0)
    return out


@deconstructible
class SafeUploadValidator:
    """Size, extension, magic-byte, structure and antivirus checks, cheapest first."""

    def __init__(self, allowed=("pdf", "png", "jpg", "jpeg", "webp"), max_bytes=None):
        self.allowed = tuple(allowed)
        self.max_bytes = max_bytes

    def __call__(self, upload):
        limit = self.max_bytes or settings.UPLOAD_MAX_BYTES
        if upload.size > limit:
            raise ValidationError(_("File is larger than %(mb)d MB."), params={"mb": limit // (1024 * 1024)})

        ext = upload.name.rsplit(".", 1)[-1].lower() if "." in upload.name else ""
        if ext not in self.allowed:
            raise ValidationError(_("Only %(types)s files are accepted."), params={"types": ", ".join(self.allowed)})

        upload.seek(0)
        head = upload.read(16)
        upload.seek(0)
        mime = sniff(head)
        if mime is None or mime != EXTENSIONS[ext]:
            raise ValidationError(_("The file's contents do not match its extension."))

        if mime == "application/pdf":
            self._check_pdf(upload)
        else:
            self._check_image(upload)

        try:
            signature = clamav.scan(upload)
        except clamav.ScannerUnavailable as exc:
            log.error("Virus scanner unavailable: %s", exc)
            if settings.CLAMAV["REQUIRED"]:
                raise ValidationError(
                    _("Uploads are paused while the virus scanner is offline. Try again shortly.")
                ) from exc
            signature = None
            upload.scan_result = "skipped"
        else:
            upload.scan_result = "clean"
        if signature:
            log.warning("Rejected infected upload %r: %s", upload.name, signature)
            raise ValidationError(_("This file was flagged as malicious and was not stored."))

    def _check_pdf(self, upload):
        upload.seek(0)
        data = upload.read()
        upload.seek(0)
        if b"%%EOF" not in data[-2048:]:
            raise ValidationError(_("The PDF is truncated or damaged."))
        if PDF_ACTIVE.search(data):
            raise ValidationError(_("PDFs with scripts, attachments or auto-run actions are not accepted."))

    def _check_image(self, upload):
        try:
            with Image.open(upload) as img:
                img.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValidationError(_("The image is damaged or too large to process.")) from exc
        finally:
            upload.seek(0)

    def __eq__(self, other):
        return isinstance(other, SafeUploadValidator) and (self.allowed, self.max_bytes) == (
            other.allowed,
            other.max_bytes,
        )
