import io

import pytest
from cryptography.fernet import Fernet
from django.core.management import call_command
from django.db import connection

from apps.core.security import crypto
from apps.notices.models import Country, Issuer
from apps.notices.tests.factories import make


@pytest.mark.django_db
def test_rotate_keys_moves_every_value_to_the_newest_key(settings):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    settings.FIELD_ENCRYPTION_KEYS = [old]
    crypto._fernet.cache_clear()
    country = Country.objects.create(code="PK", name="Pakistan")
    issuer = Issuer.objects.create(country=country, name="Cabinet Division", slug="cabinet", kind="cabinet")
    notice = make(issuer, "Eid holiday", submitter_contact="person@example.org")

    settings.FIELD_ENCRYPTION_KEYS = [new, old]
    crypto._fernet.cache_clear()
    call_command("rotate_keys", stdout=io.StringIO())

    settings.FIELD_ENCRYPTION_KEYS = [new]
    crypto._fernet.cache_clear()
    notice.refresh_from_db()
    assert notice.submitter_contact == "person@example.org"
    with connection.cursor() as cur:
        cur.execute("SELECT submitter_contact FROM notices_notice WHERE id = %s", [notice.pk])
        assert "person@example.org" not in cur.fetchone()[0]
    crypto._fernet.cache_clear()
