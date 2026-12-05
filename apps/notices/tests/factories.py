import datetime
import hashlib
import itertools

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage

from apps.notices.models import Notice

_seq = itertools.count()


def make(issuer, title="Notice", text="", status=Notice.Status.PUBLISHED, content=None, **extra):
    n = next(_seq)
    sha = hashlib.sha256(f"{title}{n}".encode()).hexdigest()
    name = f"documents/{sha[:2]}/{sha}.pdf"
    if content is not None:
        name = default_storage.save(name, ContentFile(content))
    defaults = {"issued_on": datetime.date(2026, 3, 18), "scope": Notice.Scope.ALL_GOVERNMENT}
    return Notice.objects.create(
        title=title, text=text, issuer=issuer, status=status, sha256=sha, document=name, **{**defaults, **extra}
    )
