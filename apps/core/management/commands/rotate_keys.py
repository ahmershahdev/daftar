from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import connection, transaction
from psycopg import sql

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
        for table, pk, column in encrypted_columns():
            done = 0
            names = {"table": sql.Identifier(table), "pk": sql.Identifier(pk), "column": sql.Identifier(column)}
            select = sql.SQL("SELECT {pk}, {column} FROM {table} WHERE {column} <> ''").format(**names)
            update = sql.SQL("UPDATE {table} SET {column} = %s WHERE {pk} = %s").format(**names)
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
