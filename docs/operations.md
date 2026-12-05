# Running Daftar in production

This guide covers what the code cannot enforce on its own: database roles, backups, keys and routine checks.
Settings are read from the environment; `.env.example` lists every one.

## Database roles

Use two PostgreSQL roles. The application never needs to change the schema, so it should not be able to.

| Role | Used by | Can |
| --- | --- | --- |
| `daftar_owner` | `manage.py migrate`, run by hand or in the deploy step | Owns the tables, creates and alters them, creates triggers |
| `daftar_app` | the `web` and `worker` containers | `SELECT`, `INSERT`, `UPDATE`, `DELETE` on the tables, use sequences |

```sql
CREATE ROLE daftar_owner LOGIN PASSWORD '<long random>';
CREATE ROLE daftar_app LOGIN PASSWORD '<different long random>';
CREATE DATABASE daftar OWNER daftar_owner;
\c daftar
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO daftar_app;
ALTER DEFAULT PRIVILEGES FOR ROLE daftar_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO daftar_app;
ALTER DEFAULT PRIVILEGES FOR ROLE daftar_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO daftar_app;
```

Run migrations as the owner (`POSTGRES_USER=daftar_owner POSTGRES_PASSWORD=... uv run python manage.py migrate`) and
the app as `daftar_app`. This matters for the history: the notice revision table and the security audit log reject
`UPDATE` and `DELETE` through triggers, and only a table's owner can disable a trigger. Because the application role
does not own them, a compromised web process cannot rewrite either history.

Also:

- Keep PostgreSQL off the public internet (Compose binds it to `127.0.0.1`), and require TLS if it runs on another host.
- Set `statement_timeout` for `daftar_app` (for example `ALTER ROLE daftar_app SET statement_timeout = '15s'`).

## Backups

What to back up:

1. The database (`pg_dump`).
2. The media volume: the original documents. Their SHA-256 is in the database, so a restore can be verified.
3. The secrets: `DJANGO_SECRET_KEY` and `FIELD_ENCRYPTION_KEYS`. Keep these in a password manager or secret store,
   **not** next to the backups: a backup without the encryption keys cannot reveal the encrypted fields, and a stolen
   backup bundled with its keys would.

A nightly encrypted backup with [age](https://age-encryption.org) (the private key stays offline):

```sh
#!/bin/sh
set -eu
stamp=$(date -u +%Y%m%dT%H%M%SZ)
docker compose exec -T db pg_dump -U daftar_owner -Fc daftar \
  | age -r "$BACKUP_AGE_RECIPIENT" > "backups/db-$stamp.dump.age"
docker run --rm -v daftar_media:/media:ro alpine tar -C /media -cf - . \
  | age -r "$BACKUP_AGE_RECIPIENT" > "backups/media-$stamp.tar.age"
```

Copy the files off the server (object storage with versioning and an object lock, or a second machine), keep at
least 30 daily and 12 monthly copies, and **test a restore every quarter**:

```sh
age -d -i backup-key.txt db-<stamp>.dump.age | pg_restore -U daftar_owner -d daftar_restore --no-owner
uv run python manage.py verify_audit_log     # against the restored database
```

## Keys

| Key | Rotate | How |
| --- | --- | --- |
| `FIELD_ENCRYPTION_KEYS` | yearly, or at once if exposed | Generate a key (`uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`), put it **first** in the comma-separated list, deploy, run `manage.py rotate_keys`, then remove the old key and deploy again. Old data stays readable throughout, because every key in the list can decrypt. |
| `DJANGO_SECRET_KEY` | if exposed | Replace it and deploy. Every session, password-reset code and signed search cursor becomes invalid; users sign in again. |
| Database passwords | yearly, or when someone with access leaves | `ALTER ROLE ... PASSWORD`, update `.env`, restart. |
| `RESEND_API_KEY`, Google OAuth secret, Wayback keys | if exposed or when staff change | Create a new one at the provider, update `.env`, restart, then revoke the old one. |
| Staff two-factor | when a phone is lost | The user signs in with a recovery code and moves to a new phone, or an admin uses **Reset two-factor**. |

`scripts/make_env.py` generates a fresh `.env` with new secrets for a new environment; never copy one environment's
`.env` to another.

## Routine checks

- `manage.py verify_audit_log` weekly (a cron job or CI against a restored backup). It exits non-zero if any audit
  event was altered or removed.
- Watch the Security workflow and Dependabot pull requests; merge security updates promptly.
- Read the email alerts sent to `DJANGO_ADMINS` about permission changes.
- Check `/healthz` from an uptime monitor.
