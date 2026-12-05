from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection, transaction

from apps.core.security import crypto
from apps.core.security.fields import EncryptedTextField


def encrypted_columns():
    for model in apps.get_models():
        for field in model._meta.concrete_fields:
            if isinstance(field, EncryptedTextField):
                yield model._meta.db_table, model._meta.pk.column, field.column


class Command(BaseCommand):
    help = (
        "Re-encrypt every encrypted field with the newest key in FIELD_ENCRYPTION_KEYS. "
        "Run after putting a new key first; remove the old key only once this has finished."
    )

    def handle(self, *args, **options):
        q = connection.ops.quote_name
        for table, pk, column in encrypted_columns():
            done = 0
            # Table and column names come from model metadata and are quoted; values are bound parameters.
            select = f"SELECT {q(pk)}, {q(column)} FROM {q(table)} WHERE {q(column)} <> ''"  # noqa: S608  # nosec B608
            update = f"UPDATE {q(table)} SET {q(column)} = %s WHERE {q(pk)} = %s"  # noqa: S608  # nosec B608
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(select)
                for row_id, token in cursor.fetchall():
                    rotated = crypto.rotate(token)
                    if rotated != token:
                        with connection.cursor() as writer:
                            writer.execute(update, [rotated, row_id])
                        done += 1
            self.stdout.write(f"{table}.{column}: re-encrypted {done} row(s)")
        self.stdout.write(self.style.SUCCESS("Every encrypted value now uses the newest key."))
