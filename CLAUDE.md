# Daftar: notes for AI assistants

Read CONTRIBUTING.md first; its house rules apply to every change.

- Comments: only where the code cannot explain itself (security reasoning, non-obvious constraints, workarounds).
  Never restate code, never leave commented-out code, never add banner comments in Python.
- Stack: Django 6.1, PostgreSQL, Redis, HTMX, uv. Run `uv run pytest` and `uv run ruff check .` before finishing.
- CSP is strict: no inline scripts without `nonce="{{ csp_nonce }}"`, no `style=""` attributes.
- Public pages need an `apps.core.seo.Meta` (title max 60, description 50 to 160, one `<h1>`).
- Use logical CSS properties so right-to-left Urdu and Arabic work.
