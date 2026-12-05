from django.core.management.base import BaseCommand, CommandError

from apps.accounts.audit import verify_chain


class Command(BaseCommand):
    help = "Check that no audit event has been edited, deleted or inserted out of order."

    def handle(self, *args, **options):
        ok, checked, bad = verify_chain()
        if not ok:
            raise CommandError(f"Audit log chain is broken at event {bad} (after {checked} good events).")
        self.stdout.write(self.style.SUCCESS(f"Audit log intact: {checked} events verified."))
