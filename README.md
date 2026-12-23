![MerchNado](merchnado-cover.png)

# MerchNado

[![Studio application tests](https://github.com/cuzzaintit321/merchnado/actions/workflows/app-test.yml/badge.svg)](https://github.com/cuzzaintit321/merchnado/actions/workflows/app-test.yml)
[![Validate studio](https://github.com/cuzzaintit321/merchnado/actions/workflows/check.yml/badge.svg)](https://github.com/cuzzaintit321/merchnado/actions/workflows/check.yml)

Research. Create. Approve. Repeat.

MerchNado is an AI-assisted print-on-demand creative studio and permitted marketplace intelligence workspace. It combines a private Flask approval studio, print-ready PNG artwork generation, permitted marketplace research and snapshot import tools, a manual observation CLI, a dry-run-by-default Bluesky publishing adapter, and a standalone offline browser prototype (`studio.html`).

## Features

- **Creative Approval Studio (`app.py`)**: Upload or generate apparel concepts, track review statuses (`Pending`, `Approved`, `Revise`, `Rejected`), store revision notes in WAL-backed SQLite, download individual PNG assets, and export approved catalogs as a ZIP archive (`/export`).
- **AI Artwork Generation (`app.py`, `automation.py`)**: Calls OpenAI Images API (`gpt-image-1` by default) to generate transparent PNG artwork, validates alpha transparency, composites onto a `5000 x 5500` print canvas, and creates artifact-linked GitHub review issues via manual `workflow_dispatch`.
- **Permitted Marketplace Discovery (`discovery.py`)**: Supports official Etsy v3 API lookup, explicit operator-configured SearXNG JSON search, opt-in direct host lookup (`MERCHNADO_ALLOWED_HOSTS` with `robots.txt` and challenge stop checks), saved HTML snapshot uploads, and JSON capture imports.
- **Standalone Prototype (`studio.html`)**: Open `studio.html` directly in a browser for an offline `localStorage`-backed concept queue and SVG preview exporter.
- **CLI Research & Social Tools (`research.py`, `social.py`)**: Aggregate manually recorded CSV observations (`research/observations.csv`) and validate Bluesky preview posts with dry-run enabled by default.

## Installation

### Local Python Setup (Python 3.12+)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-app.txt
python -m unittest discover -s . -p "test_*.py" -v
python app.py
```

Or run `./start.sh` to create `.venv`, install dependencies, run the full test suite, and launch the studio on `http://127.0.0.1:8085`.

### Docker & Docker Compose

1. Copy `.env.example` to `.env` and set strong random values for `STUDIO_PASSWORD` and `SESSION_SECRET`:
   ```bash
   cp .env.example .env
   ```
2. Build and start the hardened container (binds `127.0.0.1:8085` only, runs as non-root UID `10001`, `read_only` root filesystem, `cap_drop: ALL`, `no-new-privileges`):
   ```bash
   docker compose up --build -d
   ```

## Configuration

See [`.env.example`](.env.example) for all supported environment variables:

| Variable | Purpose | Default |
| --- | --- | --- |
| `STUDIO_PASSWORD` | Enables HTTP Basic Auth (`admin` user) and non-loopback access | Unset (loopback only) |
| `SESSION_SECRET` | Flask session signing key (recommended 64-char hex) | Random per process |
| `MERCHNADO_COOKIE_SECURE` | Set `true` behind HTTPS termination | `false` |
| `STUDIO_HOST` | Bind host (`app.py` refuses non-loopback if `STUDIO_PASSWORD` unset) | `127.0.0.1` |
| `STUDIO_PORT` | Bind port for local server | `8085` |
| `MERCHNADO_DATA_DIR` | Directory for `studio.db` and artwork PNG files | `./data` |
| `OPENAI_API_KEY` | Enables AI artwork generation in studio & `automation.py` | Unset |
| `IMAGE_MODEL` | OpenAI image generation model | `gpt-image-1` |
| `ETSY_API_KEY` | Enables Etsy OpenAPI v3 listing search | Unset |
| `MERCHNADO_ALLOWED_HOSTS` | Comma-separated marketplace hosts permitted for direct lookup | Empty |
| `SEARXNG_URL` | Optional `http://` or `https://` SearXNG JSON endpoint | Unset |
| `BSKY_HANDLE` / `BSKY_APP_PASSWORD` | Bluesky credentials required only with `social.py --publish` | Unset |

## Usage & CLI Workflows

- **Studio UI**: Open `http://127.0.0.1:8085` for the design approval dashboard and `http://127.0.0.1:8085/discovery` for niche research and saved page imports. See [APP.md](APP.md) for access-control details.
- **GitHub Actions Generation**: Configure `OPENAI_API_KEY` in repository Actions secrets, enable Actions and issues, and manually trigger the **Generate design** workflow (`.github/workflows/generate.yml`) with a design brief. Artwork is never published automatically; inspect print quality before use.
- **Manual Observation Ranking**:
  ```bash
  python research.py research/observations.csv
  ```
- **Bluesky Preview Adapter** (dry-run by default; see [SOCIALS.md](SOCIALS.md)):
  ```bash
  python social.py --image path/to/artwork.png --caption "Original coastal tee preview"
  ```

## Architecture & HTTP Routes

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full system diagram, database schema, security controls, and module responsibilities.

| Method & Path | Description | Auth / Protection |
| --- | --- | --- |
| `GET /healthz` | SQLite connectivity and data directory writability check | Loopback allowed; Basic Auth from non-loopback |
| `GET /` | Creative studio dashboard with status/keyword filtering | Loopback or Basic Auth |
| `POST /design` | Create design with optional PNG/JPEG/WEBP artwork upload | Auth + CSRF + Origin + rate limit |
| `POST /design/<id>/review` | Update design status (`Pending`, `Approved`, `Revise`, `Rejected`) and notes | Auth + CSRF + Origin |
| `POST /design/<id>/generate` | Generate transparent 5000x5500 artwork via OpenAI Images API | Auth + CSRF + Origin + rate limit |
| `GET /art/<id>` | Download or display stored PNG artwork (`?download=1`) | Auth + UUID & path containment |
| `GET /export` | Download `merchnado-approved.zip` with `catalog.json` and approved PNGs | Auth + safe archive packing |
| `GET /discovery` | Marketplace research links, permitted sources, and saved listings | Auth |
| `POST /discovery/import` | Import saved HTML snapshot (<= 8 MB) or JSON listing batch (<= 500) | Auth + CSRF + Origin + rate limit |

## Security & Contributing

- Security policy, threat model, and reporting instructions: [SECURITY.md](SECURITY.md)
- Development setup and verification checklist: [CONTRIBUTING.md](CONTRIBUTING.md)
- Release and hardening history: [CHANGELOG.md](CHANGELOG.md)

## Roadmap

- Permitted marketplace trend research and original concept planning.
- Artifact-linked approvals and revision history.
- Social adapters with explicit approval and duplicate prevention.
- Product publishing and analytics.

No social accounts are connected. Never commit API credentials. No scheduled paid generation is enabled by default.

## Commercial Licensing

Original proprietary material is reserved to Jason Paul Edwards. Commercial use, redistribution, resale and white-label licensing require prior written authorization and agreed licensing fees, except where existing licenses, applicable law or GitHub terms permit otherwise. Third-party materials retain their respective licenses.

For pricing and licensing inquiries, visit [jasonpauledwards.com](https://jasonpauledwards.com/). See [LICENSE](LICENSE) for applicable terms.
