import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from config.env import load_dotenv

ENV_FILE = Path(__file__).resolve().parent.parent.parent / ".env"
if not ENV_FILE.exists():
    raise ImproperlyConfigured("No .env file. Create one with: uv run python scripts/make_env.py")
load_dotenv(ENV_FILE)
os.environ.setdefault("CLAMAV_REQUIRED", "false")
os.environ.setdefault("REVIEW_REQUIRE_SECOND_PERSON", "false")

from .base import *  # noqa: F403

DEBUG = True
TASKS = {"default": {"BACKEND": "django.tasks.backends.immediate.ImmediateBackend"}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
STORAGES["staticfiles"] = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTOREFRESH = True
WHITENOISE_MAX_AGE = 0
MIDDLEWARE = [*MIDDLEWARE, "apps.core.debug.FriendlyNotFoundMiddleware"]
