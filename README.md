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
makes the text searchable in English, Urdu and Arabic. Anyone can check a PDF they were sent against the archive
without uploading it.

<p align="center">
  <img src="docs/screenshots/home-light.png" width="49%" alt="Daftar home page in the light theme">
  <img src="docs/screenshots/home-ur-dark.png" width="49%" alt="Daftar home page in Urdu, right to left, in the dark theme">
</p>
<p align="center">
  <img src="docs/screenshots/notice-light.png" width="49%" alt="A notice page with its holidays, record and SHA-256 proof">
  <img src="docs/screenshots/verify-dark.png" width="49%" alt="The verify page, which fingerprints a file in the browser">
</p>
<p align="center">
  <img src="docs/screenshots/register-light.png" width="70%" alt="The searchable register of notices with filters and exports">
  <img src="docs/screenshots/mobile-notice-dark.png" width="27%" alt="A notice page on a phone in the dark theme">
</p>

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
| Accounts: password reset codes, sessions, two-factor sign-in, audit log | Done |
| Public SHA-256 verification page, link preview images, offline page | Done |

## Stack

Django 6.1 templates and forms with HTMX, PostgreSQL with `django.contrib.postgres`, Redis cache, Django's tasks
framework, ClamAV, WhiteNoise, Docker Compose and GitHub Actions. Python 3.14, managed with [uv](https://docs.astral.sh/uv/).

## Architecture

```mermaid
flowchart LR
    visitor([Visitor]) -->|HTTPS| web
    staff([Reviewer / publisher]) -->|HTTPS, 2FA| web
    subgraph app [Docker Compose]
        web[Django web<br/>WhiteNoise, CSP, rate limits]
        worker[Task worker<br/>db_worker]
        sandbox[[Extraction sandbox<br/>child process, rlimits, no secrets]]
        db[(PostgreSQL 18<br/>FTS, trigram, append-only triggers)]
        redis[(Redis<br/>cache, rate counters)]
        clamav[ClamAV]
        media[(Media volume<br/>original documents)]
    end
    web --> db
    web --> redis
    web -->|scan uploads| clamav
    web --> media
    web -->|enqueue| db
    worker --> db
    worker --> media
    worker --> sandbox
    worker -->|save snapshot| wayback[(Wayback Machine)]
    web -->|fetch notice link, SSRF-checked| source[(Issuer websites)]
    web -->|codes and alerts| resend[(Resend SMTP)]
```

A notice goes through these steps:

```mermaid
sequenceDiagram
    actor R as Reviewer
    participant W as Web
    participant DB as PostgreSQL
    participant K as Worker
    actor P as Publisher
    R->>W: Upload a PDF or paste a link
    W->>W: Size, type, magic bytes, active content, ClamAV
    W->>DB: Notice (draft) + SHA-256 + Revision
    W-->>K: archive_notice, extract_text
    K->>K: Wayback snapshot, then parse in sandbox (text or OCR)
    K->>DB: wayback_url, text
    R->>W: Send for review
    P->>W: Publish (must be a different person)
    W->>DB: Revision + audit event
```

### Data model

```mermaid
erDiagram
    Country ||--o{ Issuer : has
    Issuer ||--o{ Notice : issues
    Notice ||--o{ Holiday : announces
    Notice ||--o{ Revision : "history (append-only)"
    Notice |o--o{ Notice : amends
    User ||--o{ Revision : edits
    User ||--o{ UserSession : "signed in on"
    User ||--o| TOTPDevice : "two-factor"
    User ||--o{ RecoveryCode : has
    User ||--o{ EmailCode : "reset codes"
    User |o--o{ AuditEvent : "acts in"

    Country { char code PK "ISO 3166-1" string name }
    Issuer { int id PK string name string slug string kind url website }
    Notice {
        uuid public_id string title string status date issued_on string scope
        char sha256 UK string source_url string wayback_url file document
        text text tsvector search_vector text submitter_contact "encrypted"
        int version "optimistic lock"
    }
    Holiday { int id PK string name date starts_on date ends_on }
    Revision { int id PK int version string action json changes text note }
    UserSession { string sid UK datetime last_seen inet ip string user_agent }
    TOTPDevice { text secret "encrypted" int last_step "replay guard" }
    RecoveryCode { string code_hash datetime used_at }
    EmailCode { string code_hash datetime expires_at int attempts }
    AuditEvent { string action string target json data char prev_hash char hash }
```

## Quick start

```sh
git clone https://github.com/ahmershahdev/daftar.git && cd daftar
uv sync
uv run python scripts/make_env.py        # writes .env with fresh secrets; add your own API keys
docker compose up -d db redis          # Postgres 18 and Redis; Compose reads the password from .env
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
uv run pytest --cov          # 100% line coverage is required
uv run pytest e2e            # browser journeys (uv run playwright install chromium first)
python scripts/smoke.py http://127.0.0.1:8000
uv run ruff check . && uv run ruff format --check .
```

Load and stress tests run the production image in Docker; see [docs/testing.md](docs/testing.md).

## Checking a document

`/verify/` tells anyone whether a file is a notice in the archive. The browser computes the file's SHA-256 with Web
Crypto, so the file is never uploaded, and the page looks the fingerprint up among published and withdrawn notices.
A fingerprint can also be pasted, which works without JavaScript and from scripts:

```sh
sha256sum notice.pdf
curl 'https://daftar.example.org/verify/?sha256=<hash>'
```

## Accounts

There is no public sign-up: staff accounts are created in the admin.

- **Forgot password:** a random 6-digit code is emailed (through Resend when `RESEND_API_KEY` is set, to the console
  otherwise). Only an HMAC of it is stored; it expires after 10 minutes, works once and stops working after 5 wrong
  guesses. The form answers the same whether or not the address exists.
- **Two-factor sign-in:** authenticator-app codes (TOTP, RFC 6238) with 10 single-use recovery codes. Staff must set
  it up before they can use the desk (`TWO_FACTOR_REQUIRED_FOR_STAFF`).
- **Sessions:** `/accounts/security/` lists every signed-in browser and can sign any of them out. Changing or resetting
  a password signs out the others, and a disabled account loses all its sessions. Sessions end after 30 idle
  minutes (`SESSION_IDLE_TIMEOUT`) or 8 hours.
- **Alerts:** email for a sign-in from a new device, password or two-factor changes, recovery-code use and permission
  changes (also sent to `DJANGO_ADMINS`).
- **Audit log:** sign-ins, failures, security changes and notice review actions go to a hash-chained table that the
  database will not let anyone edit or delete. `manage.py verify_audit_log` recomputes the chain.
- Admins can sign a user out everywhere or reset their two-factor from the user list.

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
apps/core/security rate limiting, headers, upload scanning, SSRF-safe fetching, field encryption
apps/accounts/     password reset codes, sessions, two-factor, audit log, security alerts
apps/notices/      Country, Issuer, Notice, Holiday, Revision models, ingest and review services, API, feeds,
                   extraction sandbox, link preview images, verify page
docs/              operations guide, screenshots
templates/         base layout, partials (header, footer, button, logo), pages
static/            css/app.css, js/app.js, self-hosted fonts, brand images
```

## Security

| Concern | How it is handled |
| --- | --- |
| Passwords | Argon2id first in `PASSWORD_HASHERS`; 12-character minimum, three character types or a 16+ character passphrase, common-password list |
| Accounts | Unique email ignoring case (database index); emailed reset codes are random, hashed, single-use and expire in 10 minutes |
| Two-factor | TOTP with replay protection and hashed single-use recovery codes; required for staff |
| Sessions | Listed per browser and revocable by the user or an admin; idle and absolute timeouts; other sessions end on password change |
| Google sign-in | Staff only, no sign-up; OAuth with PKCE and state, started by a POST; verified address must match one active user |
| CSRF | Django middleware, HttpOnly `__Host-` cookie in production, token sent as a header for HTMX |
| XSS | Strict CSP with per-request nonces and `strict-dynamic`, no inline styles or `unsafe-*` |
| SQL injection | ORM with bound parameters only; ruff's `S608` rule flags string-built SQL |
| Uploads | Size limit, extension allow-list, magic-byte check, PDF active-content scan, image verification, ClamAV |
| Race conditions | Unique SHA-256 constraint with idempotent ingest, optimistic locking and row locks on edits, atomic rate counters |
| Audit trail | Append-only revision history and a hash-chained security audit log, both enforced by database triggers; publishing needs a second person |
| Encryption | HTTPS with HSTS preload; contact details encrypted at rest with rotating Fernet keys |
| Rate limiting | Per-IP fixed windows in Redis; tighter limits on sign-in, password reset (also per address), two-factor, ingest and the API |
| Document parsing | PDF and OCR run in a child process with a timeout, memory, CPU and file-size limits, and no secrets in its environment |
| SSRF | Link fetching resolves DNS itself, refuses private and reserved addresses, connects to the checked IP, re-checks every redirect, ignores proxy variables, caps size and type; regression tests cover encoded IPs, IPv6 forms, cloud metadata and DNS rebinding |
| Secrets | No keys in the repository; `.env` is git-ignored, tests and CI generate throwaway keys; gitleaks scans the full history |
| Supply chain | Locked dependencies, Dependabot, pip-audit, Bandit, CodeQL and a Trivy image scan on every pull request and weekly |
| Headers | HSTS, COOP, CORP, Permissions-Policy, Referrer-Policy, `X-Frame-Options: DENY`, `nosniff` |

Running it in production (database roles, encrypted backups, key rotation) is covered in
[docs/operations.md](docs/operations.md). Report vulnerabilities privately, as described in [SECURITY.md](SECURITY.md).

## Contributing

Notices, translations and code are all welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[code of conduct](CODE_OF_CONDUCT.md). Longer guides live in the [wiki](https://github.com/ahmershahdev/daftar/wiki).

## Licence

[MIT](LICENSE.txt)
