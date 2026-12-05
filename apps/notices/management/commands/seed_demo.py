import datetime
import hashlib

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.notices.models import Holiday, Issuer, Notice, Revision
from apps.notices.samplepdf import text_pdf

LABEL = "Sample notice for local development. Not an official document."

SAMPLES = [
    (
        "cabinet-division",
        "Eid ul-Fitr holidays 2026",
        "all_government",
        (2026, 3, 18),
        [("Eid ul-Fitr", (2026, 3, 20), (2026, 3, 23))],
    ),
    (
        "state-bank-of-pakistan",
        "Bank holiday for Eid ul-Fitr 2026",
        "banks",
        (2026, 3, 18),
        [("Eid ul-Fitr", (2026, 3, 20), (2026, 3, 23))],
    ),
    (
        "pakistan-stock-exchange",
        "Market closure for Eid ul-Fitr 2026",
        "exchange",
        (2026, 3, 19),
        [("Eid ul-Fitr", (2026, 3, 20), (2026, 3, 23))],
    ),
    (
        "cabinet-division",
        "Independence Day holiday 2026",
        "public",
        (2026, 8, 10),
        [("Independence Day", (2026, 8, 14), (2026, 8, 14))],
    ),
    (
        "federal-authority-for-government-human-resources",
        "Eid al-Adha holidays for federal government 2026",
        "all_government",
        (2026, 5, 20),
        [("Eid al-Adha", (2026, 5, 26), (2026, 5, 29))],
    ),
    (
        "ministry-of-human-resources-and-emiratisation",
        "Private sector holiday for Eid al-Adha 2026",
        "public",
        (2026, 5, 21),
        [("Eid al-Adha", (2026, 5, 26), (2026, 5, 29))],
    ),
    (
        "ministry-of-human-resources-and-social-development",
        "Saudi National Day holiday 2026",
        "public",
        (2026, 9, 15),
        [("National Day", (2026, 9, 23), (2026, 9, 23))],
    ),
    (
        "amiri-diwan",
        "Qatar National Day holiday 2026",
        "all_government",
        (2026, 12, 10),
        [("National Day", (2026, 12, 18), (2026, 12, 18))],
    ),
]


class Command(BaseCommand):
    help = "Create clearly labelled sample notices for local development. Refuses to run unless DEBUG is on."

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo only runs with DEBUG on; sample notices must never reach production.")
        created = 0
        for slug, title, scope, issued, days in SAMPLES:
            title = f"[Sample] {title}"
            if Notice.objects.filter(title=title).exists():
                continue
            issuer = Issuer.objects.get(slug=slug)
            text = f"{LABEL}\n\n{issuer.name}: {title}. " + " ".join(
                f"{name}: {datetime.date(*a):%d %B %Y} to {datetime.date(*b):%d %B %Y}." for name, a, b in days
            )
            pdf = text_pdf(f"{title} - {LABEL}")
            digest = hashlib.sha256(pdf).hexdigest()
            now = timezone.now()
            notice = Notice(
                title=title,
                issuer=issuer,
                issued_on=datetime.date(*issued),
                scope=scope,
                sha256=digest,
                mime_type="application/pdf",
                scan_result="clean",
                text=text,
                text_method=Notice.TextMethod.PDF_TEXT,
                archive_status=Notice.Job.SKIPPED,
                extraction_status=Notice.Job.DONE,
                status=Notice.Status.PUBLISHED,
                published_at=now,
            )
            notice.document.save(f"sample-{digest[:12]}.pdf", ContentFile(pdf), save=False)
            notice.save()
            Holiday.objects.bulk_create(
                Holiday(notice=notice, name=name, starts_on=datetime.date(*a), ends_on=datetime.date(*b))
                for name, a, b in days
            )
            Revision.objects.create(notice=notice, version=notice.version, action=Revision.Action.CREATED, note=LABEL)
            Revision.objects.create(notice=notice, version=notice.version, action=Revision.Action.PUBLISHED, note=LABEL)
            created += 1
        self.stdout.write(self.style.SUCCESS(f"Created {created} sample notices."))
