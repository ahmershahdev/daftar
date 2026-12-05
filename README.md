<p align="center">
  <img src="static/img/logo.svg" width="96" height="96" alt="Daftar logo: a D-shaped register page inside a seal">
</p>

<h1 align="center">Daftar</h1>

<p align="center"><em>The official word, kept and verifiable.</em></p>

<p align="center">
  <a href="https://github.com/ahmershahdev/daftar/actions/workflows/ci.yml"><img src="https://github.com/ahmershahdev/daftar/actions/workflows/ci.yml/badge.svg" alt="CI status"></a>
  <a href="LICENSE.txt"><img src="https://img.shields.io/badge/licence-MIT-A6301C" alt="MIT licence"></a>
</p>

Daftar (دفتر, "office" or "register") is an open, searchable archive of official government circulars and holiday
notices from Pakistan and the Gulf.

The decisions behind public holidays (cabinet and civil-service circulars, gazettes, central-bank and stock-exchange
notices) are scattered PDFs and press posts that move or disappear. Daftar keeps a copy of each one with its Wayback
snapshot and SHA-256, records who issued it and who it applies to, links amendments to the notice they replace, and
makes the text searchable in English, Urdu and Arabic.

## Status

Reviewers can add a notice from a link or an upload on the desk (`/desk/`). Daftar validates and scans it,
fingerprints it, links a Wayback snapshot and extracts its text in the background. A second person reviews and
publishes it, and every change is kept in its history. Published notices are
searchable at `/notices/` in English, Urdu and Arabic, each with its own page, and are available through a JSON API,
an Atom feed, CSV and JSON exports, and citation files.

| Milestone | State |
| --- | --- |
| Models, admin, security, design system | Done |
| URL fetch, Wayback archiving, text extraction (PDF text and OCR) | Done |
| Full-text search (English), trigram search (Urdu, Arabic) | Done |
| Public notice pages | Done |
| Translations (Urdu, Arabic, right-to-left) | Done |
| JSON API | Done |
| Atom feeds, CSV export, citations | Done |
| Review workflow with edit history | Done |

## Stack

Django 6.1 templates and forms with HTMX, PostgreSQL with `django.contrib.postgres`, Redis cache, Django's tasks
framework, ClamAV, WhiteNoise, Docker Compose and GitHub Actions. Python 3.14, managed with [uv](https://docs.astral.sh/uv/).

## Quick start

```sh
git clone https://github.com/ahmershahdev/daftar.git && cd daftar
docker compose up -d db redis          # Postgres 18 and Redis on localhost
uv sync
uv run python manage.py migrate
uv run python manage.py seed_issuers      # 7 countries, 25 issuing bodies
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

Open http://localhost:8000 and sign in, then go to `/desk/`. Published notices are searchable at `/notices/`. Background tasks run inline in development; in
production the `worker` service runs `manage.py db_worker`. Development settings disable the virus-scanner requirement; run
`docker compose --profile full up -d clamav` to scan uploads locally.

Tests and linting:

```sh
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## API

A read-only JSON API at `/api/v1/` serves published notices. It needs no key, allows cross-origin requests,
responses are cacheable for five minutes, and each client IP may make 120 requests a minute.

| Endpoint | Returns |
| --- | --- |
| `GET /api/v1/notices/` | Published notices, 20 per page. Accepts the register's filters: `q`, `country`, `issuer` (id), `scope`, `issued_from`, `issued_to`, `sort` (`relevance`, `newest`, `oldest`). Follow `next` for the next page. |
| `GET /api/v1/notices/<id>/` | One notice with its SHA-256, holidays, amendment links, extracted text and a link to the original file. Withdrawn notices are included, marked by `status`. |
| `GET /api/v1/holidays/?year=2026&country=PK` | Holidays from published notices that fall in a year, filterable by `country` and `scope`. |
| `GET /api/v1/issuers/?country=PK` | Issuing bodies, with the ids the `issuer` filter takes. |

A holiday whose notice was later amended lists the amending notices in `superseded_by`. The amendment may move or
cancel the holiday, so check `superseded_by` before relying on the dates.

```sh
curl 'https://daftar.example.org/api/v1/holidays/?year=2026&country=PK'
```

Errors are JSON as well: `{"error": "...", "fields": {...}}` with status 400 or 404.

### Feeds and exports

- **Atom feed:** `/notices/feed/` lists the 50 most recently added notices. Add `country`, `issuer` or `scope` to
  follow only those, for example `/notices/feed/?country=PK`.
- **CSV and JSON:** `/notices/export.csv` and `/notices/export.json` download every notice matching the register's
  filters, up to 10,000 rows. CSV cells that a spreadsheet would run as a formula are prefixed with `'`.
- **Citations:** every notice page offers BibTeX (`/notices/<id>/cite.bib`) and CSL-JSON (`/notices/<id>/cite.json`)
  for Zotero and other reference managers. Both include the SHA-256.

## Review workflow

Every notice moves through **draft → in review → published**, and can later be **withdrawn** and **restored**.

| Role | Django permissions | Can |
| --- | --- | --- |
| Reviewer | `add_notice`, `change_notice` | Add notices, edit drafts and notices in review, send them for review |
| Publisher | the above and `publish_notice` | Publish, send back to draft, withdraw, restore, correct public notices |

- **Four-eyes rule:** whoever added or edited a version cannot publish it. `REVIEW_REQUIRE_SECOND_PERSON=false`
  turns this off for one-person archives; development settings turn it off by default.
- **History:** each change is a `Revision` row with the editor, a field-by-field diff and a note. A database trigger
  rejects any update or delete, so the history cannot be rewritten, even from the Django shell.
- **Public corrections:** correcting a published notice needs a reason. The notice page and the API show the dates,
  the fields that changed and the reason, without editors' names.
- Sending back, withdrawing and restoring need a reason. Edits use optimistic locking, so two people saving at once
  cannot overwrite each other. The Django admin is read-only for notices so that nothing skips the history.

### Google sign-in

Staff can sign in with Google as well as with a password. It is off until both keys are set, and nobody can create
an account through it: a Google account gets in only if its verified address matches exactly one active Daftar user.

1. In Google Cloud Console, create an OAuth client of type **Web application**.
2. Add the redirect URI `<SITE_URL>/accounts/google/login/callback/`, for example
   `https://daftar.example.org/accounts/google/login/callback/` (or `http://localhost:8000/...` locally).
3. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `.env`. Optionally set `GOOGLE_ALLOWED_DOMAINS`.
4. Give each staff user, in the admin, the email address of their Google account.

## Project layout

```
config/            settings (base, dev, test, prod), URLs, WSGI/ASGI
apps/core/         pages, SEO helpers, sitemap, error views
apps/core/security rate limiting, headers, upload scanning, field encryption
apps/notices/      Country, Issuer, Notice, Holiday, Revision models, ingest and review services, API, feeds
templates/         base layout, partials (header, footer, button, logo), pages
static/            css/app.css, js/app.js, self-hosted fonts, brand images
```

## Security

| Concern | How it is handled |
| --- | --- |
| Passwords | Argon2id first in `PASSWORD_HASHERS`; 12-character minimum |
| Google sign-in | Staff only, no sign-up; OAuth with PKCE and state, started by a POST; verified address must match one active user |
| CSRF | Django middleware, HttpOnly `__Host-` cookie in production, token sent as a header for HTMX |
| XSS | Strict CSP with per-request nonces and `strict-dynamic`, no inline styles or `unsafe-*` |
| SQL injection | ORM with bound parameters only; ruff's `S608` rule flags string-built SQL |
| Uploads | Size limit, extension allow-list, magic-byte check, PDF active-content scan, image verification, ClamAV |
| Race conditions | Unique SHA-256 constraint with idempotent ingest, optimistic locking and row locks on edits, atomic rate counters |
| Audit trail | Append-only revision history enforced by a database trigger; publishing needs a second person |
| Encryption | HTTPS with HSTS preload; contact details encrypted at rest with rotating Fernet keys |
| Rate limiting | Per-IP fixed windows in Redis; tighter limits on sign-in and ingest |
| SSRF | Link fetching resolves DNS itself, refuses private and reserved addresses, connects to the checked IP, re-checks every redirect, caps size and type |
| Headers | HSTS, COOP, CORP, Permissions-Policy, Referrer-Policy, `X-Frame-Options: DENY`, `nosniff` |

Report vulnerabilities privately, as described in [SECURITY.md](SECURITY.md).

## Contributing

Notices, translations and code are all welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Longer guides live in the [wiki](https://github.com/ahmershahdev/daftar/wiki).

## Licence

[MIT](LICENSE.txt)
