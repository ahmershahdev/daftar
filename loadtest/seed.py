# Run by run.sh inside the web container (python manage.py shell -c "<this file>").
# Builds a realistic archive (about 300 published notices) and the staff accounts the simulation signs in with.
import datetime
import hashlib
import os
import random

from django.contrib.auth.models import Permission, User
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.utils import timezone

from apps.notices.models import Holiday, Issuer, Notice, Revision
from apps.notices.samplepdf import text_pdf

call_command("seed_issuers")
rng = random.Random(7)
issuers = list(Issuer.objects.all())
names = [
    "Eid ul-Fitr",
    "Eid ul-Adha",
    "Ashura",
    "Eid Milad-un-Nabi",
    "Independence Day",
    "Pakistan Day",
    "Labour Day",
    "Iqbal Day",
    "Quaid-e-Azam Day",
    "National Day",
    "Christmas",
    "Bank holiday",
]
urdu = ["عید الفطر کی تعطیلات", "عید الاضحیٰ کی تعطیلات", "یوم آزادی کی تعطیل", "عاشورہ کی تعطیلات"]
created = 0
for i in range(300 - Notice.objects.filter(title__startswith="Load test").count()):
    name = rng.choice(names)
    year = rng.choice([2023, 2024, 2025, 2026])
    start = datetime.date(year, rng.randint(1, 12), rng.randint(1, 26))
    title = f"Load test {i}: {name} holidays {year}"
    text = f"{rng.choice(issuers).name} notifies {name} holidays. " + rng.choice(urdu) + " " + "Lorem ipsum " * 40
    pdf = text_pdf(title)
    notice = Notice(
        title=title,
        issuer=rng.choice(issuers),
        issued_on=start - datetime.timedelta(days=rng.randint(2, 20)),
        scope=rng.choice(Notice.Scope.values),
        sha256=hashlib.sha256(pdf).hexdigest(),
        mime_type="application/pdf",
        scan_result="skipped",
        text=text,
        text_method=Notice.TextMethod.PDF_TEXT,
        reference_number=f"No.{rng.randint(1, 99)}-{year}",
        archive_status=Notice.Job.SKIPPED,
        extraction_status=Notice.Job.DONE,
        status=Notice.Status.PUBLISHED,
        published_at=timezone.now(),
    )
    notice.document.save(f"load-{notice.sha256[:16]}.pdf", ContentFile(pdf), save=False)
    notice.save()
    days = rng.randint(1, 4)
    Holiday.objects.create(notice=notice, name=name, starts_on=start, ends_on=start + datetime.timedelta(days=days - 1))
    Revision.objects.create(notice=notice, version=notice.version, action=Revision.Action.PUBLISHED)
    created += 1

password = os.environ["LOADTEST_STAFF_PASSWORD"]
perms = {"reviewer": ["add_notice", "change_notice"], "publisher": ["add_notice", "change_notice", "publish_notice"]}
for role, codenames in perms.items():
    for n in range(1, 4):
        user, _ = User.objects.get_or_create(username=f"{role}{n}", defaults={"email": f"{role}{n}@example.invalid"})
        user.is_staff = True
        user.set_password(password)
        user.save()
        user.user_permissions.set(Permission.objects.filter(codename__in=codenames))
print(f"Seeded {created} notices; {Notice.objects.count()} in total.")
