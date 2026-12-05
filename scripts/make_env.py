"""Create a local .env for development with freshly generated secrets.

Usage: uv run python scripts/make_env.py
"""

import secrets
import sys
from pathlib import Path

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / ".env"

LOCAL = {
    "DJANGO_SECRET_KEY": secrets.token_urlsafe(50),
    "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
    "DJANGO_CSRF_TRUSTED_ORIGINS": "http://localhost:8000,http://127.0.0.1:8000",
    "DJANGO_ADMIN_URL": "admin/",
    "SITE_URL": "http://localhost:8000",
    "TRUSTED_PROXY_COUNT": "0",
    "POSTGRES_PASSWORD": secrets.token_urlsafe(24),
    "FIELD_ENCRYPTION_KEYS": Fernet.generate_key().decode(),
    "DEFAULT_FROM_EMAIL": "Daftar <noreply@localhost>",
    "REVIEW_REQUIRE_SECOND_PERSON": "false",
    "CLAMAV_REQUIRED": "false",
}


def main():
    if TARGET.exists():
        sys.exit(".env already exists; delete it first if you really want a new one.")
    lines = []
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        key = line.split("=", 1)[0]
        lines.append(f"{key}={LOCAL[key]}" if "=" in line and not line.startswith("#") and key in LOCAL else line)
    TARGET.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {TARGET.name} with new secrets. Add RESEND_API_KEY and Google keys if you use them.")


if __name__ == "__main__":
    main()
