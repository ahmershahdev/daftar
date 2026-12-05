# Contributing to Daftar

Thank you for helping keep the official record. There are three ways to contribute.

## Submit a notice

Open an issue with the **Submit a notice** template. Link the original source (ministry site, gazette, central bank
or exchange) rather than a news article whenever the original exists. If the notice amends an earlier one, say which.

## Translate

The public pages are in English, Urdu and Arabic: English at `/`, Urdu under `/ur/` and Arabic under `/ar/`.
Translations live in `locale/<lang>/LC_MESSAGES/django.po`, and the compiled `.mo` files are committed, so you
can run the site without installing gettext. Urdu and Arabic are right-to-left: the CSS uses logical properties
(`margin-inline`, `inset-inline-start`), so avoid `left`/`right`.

After changing a string, refresh the catalogs, fill in the new `msgstr` entries, then compile. Both commands
need GNU gettext. If you don't have it (on Windows, for example), run them in Docker:

```sh
uv run python manage.py makemessages -l ur -l ar --no-obsolete --ignore='.venv/*'
uv run python manage.py compilemessages --ignore='.venv/*'

# without gettext installed
docker run --rm -v "$PWD:/src" -w /src -e UV_PROJECT_ENVIRONMENT=/tmp/venv ghcr.io/astral-sh/uv:python3.14-bookworm-slim   sh -c "apt-get update -qq && apt-get install -y -qq gettext && uv sync --frozen -q &&          uv run --no-sync python manage.py makemessages -l ur -l ar --no-obsolete --ignore='.venv/*' &&          uv run --no-sync python manage.py compilemessages --ignore='.venv/*'"
```

Keep page titles at 60 characters or fewer and descriptions between 50 and 160 in every language;
`apps/core/tests/test_i18n.py` checks this. Native speakers reviewing the existing Urdu and Arabic wording is one
of the most useful contributions you can make.

## Write code

### Set up

```sh
docker compose up -d db redis
uv sync
uv run python manage.py migrate
uv run python manage.py runserver
```

### Before you open a pull request

```sh
uv run ruff check . && uv run ruff format --check .
uv run pytest
uv run python manage.py makemigrations --check --dry-run
```

CI runs the same commands plus `check --deploy`.

### House rules

- **Comments explain why, never what.** Add a comment only where the code cannot say it: a security reason, a
  non-obvious constraint, a workaround. No commented-out code, no restating the line below, no section banners in
  Python.
- **No raw SQL built from strings.** Use the ORM or `cursor.execute(sql, params)`.
- **No inline `<script>` or `style=""`.** The CSP blocks them. Scripts take `nonce="{{ csp_nonce }}"`; per-element
  values go through `data-*` attributes and are applied from `static/js/app.js`.
- **Every public page gets a `Meta`** from `apps/core/seo.py`: title up to 60 characters, description 50 to 160,
  exactly one `<h1>`.
- **Uploads go through `SafeUploadValidator`**, and documents are stored by `services.ingest`, which handles
  duplicates and concurrent uploads.
- **Animations respect `prefers-reduced-motion`** and never block content.
- Keep pull requests focused. One change, its tests, and a short description of why.

### Commit messages

Imperative mood, under 72 characters for the subject: `Add trigram index for Urdu titles`.

## Code of conduct

This project follows the [code of conduct](CODE_OF_CONDUCT.md). By taking part you agree to it.
