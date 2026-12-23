# Changelog

All notable changes to MerchNado are documented in this file.

## [0.2.0] - 2026-12-23

### Security
- Upgraded `Pillow` constraint from `>=11,<13` (12.3.0) to `>=13.0.0,<14`, resolving 42 known vulnerabilities and mitigating `CVE-2026-137940` via strict `Image.open(..., formats=...)` allowlists.
- Replaced `urllib.request.urlopen` calls across `app.py`, `automation.py`, `discovery.py`, and `social.py` with `net.py` (`http.client` + strict URL/scheme validation, bounded reads, credential/control-char blocking, link-local/metadata IP blocking, and same-host HTTPS redirect enforcement).
- Added strict HTTP security headers (`Content-Security-Policy` without `'unsafe-inline'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, COOP/CORP, `Cache-Control: no-store`).
- Added `HttpOnly`, `SameSite=Lax`, and configurable `Secure` cookie flags for Flask sessions.
- Added `Origin` / `Referer` header verification alongside session CSRF tokens, and sliding-window rate limiting on authentication failures, AI generation, and write/import endpoints.
- Added UUID format validation, path containment checks (`is_relative_to`), SQLite `LIKE` wildcard escaping, and `GITHUB_REPOSITORY` format validation.
- Enforced loopback-only startup in `app.py` unless `STUDIO_PASSWORD` is configured, and fixed empty-string host matching in `MERCHNADO_ALLOWED_HOSTS`.

### Reliability & Packaging
- Fixed SQLite connection leaks by making `db()` a closing context manager with `PRAGMA journal_mode=WAL`, `busy_timeout=5000`, `foreign_keys=ON`, and `synchronous=NORMAL`.
- Added `/healthz` liveness/readiness endpoint checking SQLite connectivity and data directory writability.
- Bounded in-memory discovery cache (`_MAX_CACHE_ENTRIES = 256`, TTL 900s) and cleaned up orphaned/replaced PNG artwork files.
- Added `gunicorn` production WSGI server, hardened non-root `Dockerfile`, `.dockerignore`, `docker-compose.yml` (`read_only`, `cap_drop: ALL`, `no-new-privileges`, `tmpfs`, resource limits), `.env.example`, and `pyproject.toml`.

### Quality, Testing & Documentation
- Refactored inline styles and scripts out of `templates/dashboard.html` and `templates/discovery.html` into `static/styles.css` and `static/app.js`; improved accessibility labels and `:focus-visible` states across templates and `studio.html`.
- Expanded automated test suite from 2 to 25 tests across `test_app.py`, `test_discovery.py`, and `test_cli.py`.
- Updated CI workflows (`app-test.yml`, `check.yml`) with `pull_request` triggers, `ruff`, `bandit`, `pip-audit`, and Docker/Compose validation.
- Added `SECURITY.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `docs/ARCHITECTURE.md`, and updated `README.md`.

## [0.1.0] - Initial Release

- Local Flask creative approval studio (`app.py`), SQLite persistence, OpenAI image generation to 5000x5500 PNG canvas, and approved ZIP export.
- Permitted marketplace discovery (`discovery.py`) with Etsy v3 API, opt-in direct host lookup, saved HTML snapshot upload, and JSON import.
- GitHub Actions `generate.yml` manual artwork workflow (`automation.py`), CSV observation ranker (`research.py`), dry-run Bluesky adapter (`social.py`), and offline `studio.html` prototype.
