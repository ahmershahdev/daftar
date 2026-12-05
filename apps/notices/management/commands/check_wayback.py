from django.core.management.base import BaseCommand, CommandError

from apps.notices import wayback


class Command(BaseCommand):
    help = "Check that the Wayback Machine keys in .env are accepted by archive.org."

    def handle(self, *args, **options):
        try:
            quota = wayback.check_keys()
        except wayback.WaybackError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"The keys work. Captures available now: {quota.get('available', '?')}, "
                f"in progress: {quota.get('processing', 0)}."
            )
        )
