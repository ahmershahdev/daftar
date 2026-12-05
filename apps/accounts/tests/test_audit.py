import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.db.utils import InternalError, ProgrammingError

from apps.accounts import audit
from apps.accounts.models import AuditEvent


def test_events_form_a_hash_chain(member):
    first = audit.record("login", actor=member)
    second = audit.record("logout", actor=member)
    assert first.prev_hash == audit.GENESIS and second.prev_hash == first.hash
    assert audit.verify_chain() == (True, 2, None)
    call_command("verify_audit_log")


def test_the_database_refuses_edits_and_deletes(member):
    event = audit.record("login", actor=member)
    with pytest.raises(ValueError):
        event.save()
    with pytest.raises(ValueError):
        event.delete()
    for sql in ("UPDATE accounts_auditevent SET action = 'x'", "DELETE FROM accounts_auditevent"):
        with pytest.raises((InternalError, ProgrammingError)), transaction.atomic(), connection.cursor() as cur:
            cur.execute(sql)


def test_tampering_is_detected_even_if_the_trigger_is_bypassed(member):
    audit.record("login", actor=member)
    middle = audit.record("password_changed", actor=member)
    audit.record("logout", actor=member)
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cur.execute("ALTER TABLE accounts_auditevent DISABLE TRIGGER accounts_auditevent_append_only")
        cur.execute("UPDATE accounts_auditevent SET action = 'login' WHERE id = %s", [middle.pk])
        cur.execute("ALTER TABLE accounts_auditevent ENABLE TRIGGER accounts_auditevent_append_only")
    assert audit.verify_chain() == (False, 1, middle.pk)
    with pytest.raises(CommandError, match="broken"):
        call_command("verify_audit_log")


def test_deleting_a_user_keeps_their_events(member):
    audit.record("login", actor=member)
    member.delete()
    event = AuditEvent.objects.get()
    assert event.actor_id is None and event.actor_name == "rita"
    assert audit.verify_chain()[0]
