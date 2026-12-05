import os
import secrets

from cryptography.fernet import Fernet

# Tests never read .env: every run gets throwaway keys, so real credentials cannot leak into a test.
os.environ.setdefault("DJANGO_SECRET_KEY", secrets.token_urlsafe(50))
os.environ.setdefault("FIELD_ENCRYPTION_KEYS", Fernet.generate_key().decode())
os.environ.setdefault("POSTGRES_PASSWORD", "daftar-dev")
os.environ.setdefault("CLAMAV_REQUIRED", "false")
os.environ.setdefault("REVIEW_REQUIRE_SECOND_PERSON", "false")
for name in ("RESEND_API_KEY", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "WAYBACK_ACCESS_KEY", "WAYBACK_SECRET_KEY"):
    os.environ.pop(name, None)

from .base import *  # noqa: F403

DEBUG = False
TASKS = {"default": {"BACKEND": "django.tasks.backends.immediate.ImmediateBackend"}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
STORAGES["staticfiles"] = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTOREFRESH = True
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # speed only; never outside tests
RATE_LIMITS = []
TWO_FACTOR_REQUIRED_FOR_STAFF = False
