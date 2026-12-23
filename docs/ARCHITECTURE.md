# MerchNado Architecture

## Overview

MerchNado separates interactive creative review, outbound network integrations, marketplace parsing, and offline batch tooling into focused Python modules with explicit trust boundaries.

```mermaid
flowchart LR
    Op["Operator Browser"] -->|"Basic Auth + CSRF + Origin"| Studio["Flask Studio / Gunicorn (app.py)"]
    Studio -->|"WAL SQLite"| DB[("data/studio.db")]
    Studio -->|"RGBA PNGs"| Disk[("data/*.png")]
    Studio -->|"HTTPS via net.py"| OpenAI["OpenAI Images API"]
    Studio -->|"Search / Parse"| Disc["Discovery Engine (discovery.py)"]
    Disc -->|"Validated HTTP/HTTPS"| Net["Hardened Net Client (net.py)"]
    Net -->|"HTTPS"| Etsy["Etsy OpenAPI v3"]
    Net -->|"HTTPS + robots.txt"| Market["Allowed Marketplaces"]
    Net -->|"HTTP/HTTPS"| Searx["Configured SearXNG"]
    GHA["GitHub Actions (workflow_dispatch)"] -->|"automation.py + net.py"| OpenAI
    GHA -->|"Issue Review"| GitHub["GitHub Issues API"]
    CLI["Operator CLI"] -->|"research.py"| CSV[("research/observations.csv")]
    CLI -->|"social.py + net.py"| Bsky["Bluesky XRPC API"]
```

## Module Responsibilities

| File | Responsibility |
| --- | --- |
| `app.py` | Flask web application, auth/CSRF/rate-limit middleware, CSP headers, SQLite WAL persistence, artwork upload/generation, ZIP export, discovery routes, `/healthz`. |
| `net.py` | Pure stdlib HTTP/HTTPS client (`http.client`) enforcing URL scheme, length, credential, control-character, private/metadata IP, redirect-host, and response-size limits. |
| `discovery.py` | Marketplace search links, Etsy v3 discovery, configured SearXNG integration, opt-in direct host lookup (`robots.txt` + challenge stop), JSON-LD & HTML snapshot parsers, bounded TTL cache. |
| `automation.py` | Manual GitHub Actions generator (`generate.yml`) that creates transparent artwork, exports a `5000x5500` PNG + SHA-256 `manifest.json`, and opens a GitHub review issue. |
| `research.py` | Validates and aggregates manually collected CSV market observations (`niche`, `source_url`, `observed_at`) into ranked JSON briefs. |
| `social.py` | Dry-run-by-default Bluesky ATProto preview generator and publisher (`--publish`). |
| `templates/` & `static/` | Accessible Jinja2 templates (`dashboard.html`, `discovery.html`), external `styles.css`, and CSP-safe `app.js`. |
| `studio.html` | Self-contained offline browser prototype using `localStorage` (`merchnado-v1`) and client-side SVG export. |

## Persistence Schema

SQLite operates in `WAL` mode (`busy_timeout=5000`, `foreign_keys=ON`, `synchronous=NORMAL`) inside `MERCHNADO_DATA_DIR/studio.db`:

1. **`designs`**
   - `id TEXT PRIMARY KEY` (32-char hex UUID)
   - `title TEXT NOT NULL`
   - `niche TEXT DEFAULT ''`
   - `brief TEXT DEFAULT ''`
   - `status TEXT DEFAULT 'Pending'` (`Pending`, `Approved`, `Revise`, `Rejected`)
   - `notes TEXT DEFAULT ''`
   - `image TEXT` (`<uuid>.png` stored inside `MERCHNADO_DATA_DIR`)
   - `created TEXT DEFAULT CURRENT_TIMESTAMP`
   - Index: `idx_designs_status_created` on `(status, created DESC)`

2. **`research_listings`**
   - `url TEXT PRIMARY KEY` (validated `https://` listing URL on permitted hosts)
   - `payload TEXT NOT NULL` (JSON metadata including title, source, optional `https://` image, and signal label)

## Trust & Deployment Boundaries

- **Local Mode**: Default `app.py` execution binds `127.0.0.1:8085` and rejects any non-loopback client (`403`) when `STUDIO_PASSWORD` is unset.
- **Container Mode**: `Dockerfile` + `docker-compose.yml` serve via `gunicorn` (2 workers, 2 threads) under UID/GID `10001` with `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, `/tmp` tmpfs, and a persistent `/app/data` volume. Host port `8085` binds to `127.0.0.1` by default, and Compose requires `STUDIO_PASSWORD` and `SESSION_SECRET`.
- **Health Monitoring**: `GET /healthz` checks SQLite query execution and write permissions on `MERCHNADO_DATA_DIR`. Loopback healthchecks succeed without Basic Auth so container healthprobes work cleanly with `STUDIO_PASSWORD` enabled.
