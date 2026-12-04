from django.db import models

from . import crypto


class EncryptedTextField(models.TextField):
    """Text stored as Fernet ciphertext (AES-128-CBC + HMAC-SHA256). Not searchable or orderable."""

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value in (None, ""):
            return value
        return crypto.encrypt(value)

    def from_db_value(self, value, expression, connection):
        if value in (None, ""):
            return value
        return crypto.decrypt(value)
