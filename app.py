"""MerchNado private creative studio and discovery Flask web application."""

from __future__ import annotations

import base64
import collections
import contextlib
import io
import json
import os
import pathlib
import re
import secrets
import signal
import sqlite3
import threading
import time
import urllib.parse
import uuid
import zipfile
from collections.abc import Iterator
from typing import Any

from flask import (
    Flask,
    abort,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    session,
)
from PIL import Image

import net

Image.MAX_IMAGE_PIXELS = 40_000_000
MAX_IMAGE_PIXELS = 40_000_000
MAX_HTML_UPLOAD_BYTES = 8_000_000

VALID_STATUSES = ("Pending", "Approved", "Revise", "Rejected")
VALID_FILTER_STATUSES = ("All", *VALID_STATUSES)
ALLOWED_IMPORT_HOSTS = ("amazon.com", "etsy.com", "teepublic.com", "redbubble.com")
_DESIGN_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_SAFE_FILENAME_RE = re.compile(r"^[0-9a-f]{32}\.png$")

app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_NAME"] = "merchnado_session"
app.config["SESSION_COOKIE_SECURE"] = (
    os.environ.get("MERCHNADO_COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes")
)

if os.getenv("STUDIO_PASSWORD") and not os.environ.get("SESSION_SECRET"):
    app.logger.warning(
        "STUDIO_PASSWORD is set without SESSION_SECRET; sessions will reset on restart"
    )

root = pathlib.Path(os.environ.get("MERCHNADO_DATA_DIR") or "data").resolve()
root.mkdir(parents=True, exist_ok=True)

_schema_lock = threading.Lock()
_initialized_dbs: set[pathlib.Path] = set()


class RateLimiter:
    """Thread-safe bounded sliding-window in-memory rate limiter."""

    def __init__(self, max_requests: int, window_seconds: int, max_keys: int = 2048) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._hits: dict[str, collections.deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> collections.deque[float]:
        cutoff = now - self.window_seconds
        dq = self._hits.get(key)
        if dq is None:
            if len(self._hits) >= self.max_keys:
                stale = [
                    k
                    for k, q in self._hits.items()
                    if not q or q[-1] <= cutoff
                ]
                for k in stale:
                    self._hits.pop(k, None)
                while len(self._hits) >= self.max_keys:
                    self._hits.pop(next(iter(self._hits)), None)
            dq = collections.deque()
            self._hits[key] = dq
        while dq and dq[0] <= cutoff:
            dq.popleft()
        return dq

    def allow(self, key: str) -> bool:
        """Record an event and return True if within rate limit, False otherwise."""
        now = time.monotonic()
        with self._lock:
            dq = self._prune(key, now)
            if len(dq) >= self.max_requests:
                return False
            dq.append(now)
            return True

    def is_blocked(self, key: str) -> bool:
        """Return True without recording if the key is currently at/above limit."""
        now = time.monotonic()
        with self._lock:
            dq = self._prune(key, now)
            return len(dq) >= self.max_requests

    def record(self, key: str) -> None:
        """Record a failure event unconditionally."""
        now = time.monotonic()
        with self._lock:
            dq = self._prune(key, now)
            dq.append(now)

    def reset(self, key: str) -> None:
        """Clear recorded events for a key."""
        with self._lock:
            self._hits.pop(key, None)


_auth_limiter = RateLimiter(max_requests=15, window_seconds=60)
_gen_limiter = RateLimiter(max_requests=10, window_seconds=60)
_write_limiter = RateLimiter(max_requests=60, window_seconds=60)


def get_data_dir() -> pathlib.Path:
    """Resolve and ensure the active data directory exists."""
    configured = app.config.get("DATA_DIR") or os.environ.get("MERCHNADO_DATA_DIR")
    data_dir = pathlib.Path(configured).resolve() if configured else root
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def _ensure_schema(conn: sqlite3.Connection, db_path: pathlib.Path) -> None:
    if db_path in _initialized_dbs:
        return
    with _schema_lock:
        if db_path in _initialized_dbs:
            return
        conn.execute(
            "CREATE TABLE IF NOT EXISTS designs("
            "id TEXT PRIMARY KEY,"
            "title TEXT NOT NULL,"
            "niche TEXT DEFAULT '',"
            "brief TEXT DEFAULT '',"
            "status TEXT DEFAULT 'Pending',"
            "notes TEXT DEFAULT '',"
            "image TEXT,"
            "created TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_designs_status_created "
            "ON designs(status, created DESC)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS research_listings("
            "url TEXT PRIMARY KEY,"
            "payload TEXT NOT NULL)"
        )
        conn.commit()
        _initialized_dbs.add(db_path)


@contextlib.contextmanager
def db() -> Iterator[sqlite3.Connection]:
    """Yield a WAL-configured SQLite connection and guarantee closure on exit."""
    db_path = get_data_dir() / "studio.db"
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    try:
        _ensure_schema(conn, db_path)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


with db() as _init_conn:
    pass


def _client_ip() -> str:
    return request.remote_addr or "unknown"


def _is_loopback() -> bool:
    return request.remote_addr in ("127.0.0.1", "::1")


def _validate_design_id(ident: str) -> str:
    if not _DESIGN_ID_RE.fullmatch(ident):
        abort(404)
    return ident


def _safe_art_path(data_dir: pathlib.Path, filename: str | None) -> pathlib.Path | None:
    if not filename or not _SAFE_FILENAME_RE.fullmatch(filename):
        return None
    resolved_dir = data_dir.resolve()
    candidate = (resolved_dir / filename).resolve()
    if not candidate.is_relative_to(resolved_dir):
        return None
    return candidate


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _same_origin(header_value: str) -> bool:
    if not header_value or header_value.strip().lower() == "null":
        return False
    parsed = urllib.parse.urlsplit(header_value)
    host_parsed = urllib.parse.urlsplit(request.host_url)
    return (
        parsed.scheme.lower() == host_parsed.scheme.lower()
        and parsed.netloc.lower() == host_parsed.netloc.lower()
    )


@app.before_request
def protect() -> Any:
    """Enforce loopback/Basic Auth access control, rate limits, Origin, and CSRF protection."""
    password = os.getenv("STUDIO_PASSWORD")
    client_ip = _client_ip()

    if request.path == "/healthz":
        if password and not _is_loopback():
            pass
        elif not _is_loopback():
            abort(403)
        else:
            return None

    if password:
        if _auth_limiter.is_blocked(client_ip):
            return (
                "Too many failed authentication attempts",
                429,
                {"Retry-After": "60"},
            )
        auth = request.authorization
        if not (
            auth
            and auth.type == "basic"
            and auth.username == "admin"
            and secrets.compare_digest(
                (auth.password or "").encode("utf-8"),
                password.encode("utf-8"),
            )
        ):
            _auth_limiter.record(client_ip)
            return "Sign in required", 401, {"WWW-Authenticate": 'Basic realm="MerchNado"'}
        _auth_limiter.reset(client_ip)
    elif not _is_loopback():
        abort(403)

    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("Origin")
        referer = request.headers.get("Referer")
        if origin is not None:
            if not _same_origin(origin):
                abort(403)
        elif referer is not None and not _same_origin(referer):
            abort(403)

        token = session.get("csrf")
        submitted = request.form.get("csrf", "")
        if not token or not secrets.compare_digest(
            token.encode("utf-8"), submitted.encode("utf-8")
        ):
            abort(403)
    return None


@app.after_request
def set_security_headers(response: Any) -> Any:
    """Attach defensive security headers and strict CSP to all responses."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' https: data:; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'",
    )
    if request.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "public, max-age=3600")
    else:
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.errorhandler(400)
@app.errorhandler(403)
@app.errorhandler(404)
@app.errorhandler(413)
@app.errorhandler(429)
@app.errorhandler(500)
@app.errorhandler(502)
@app.errorhandler(503)
def handle_error(err: Any) -> tuple[str, int]:
    """Return safe, non-leaking HTTP error responses."""
    code = getattr(err, "code", 500) or 500
    if code == 500:
        app.logger.exception("Unhandled studio error")
        return "Internal server error", 500
    if code == 413:
        return "Uploaded payload exceeds maximum allowed size", 413
    desc = getattr(err, "description", "")
    if not isinstance(desc, str) or not desc:
        desc = "Request failed"
    return desc, code


@app.get("/healthz")
def healthz() -> tuple[Any, int]:
    """Verify SQLite connectivity and data directory writability."""
    try:
        data_dir = get_data_dir()
        if not os.access(data_dir, os.W_OK):
            return jsonify({"status": "degraded"}), 503
        with db() as conn:
            conn.execute("SELECT 1").fetchone()
        return jsonify({"status": "ok"}), 200
    except Exception:
        app.logger.warning("Healthcheck failed")
        return jsonify({"status": "degraded"}), 503


@app.get("/")
def home() -> str:
    """Render the design approval studio dashboard."""
    session.setdefault("csrf", secrets.token_hex(32))
    status = request.args.get("status", "All")
    if status not in VALID_FILTER_STATUSES:
        status = "All"
    q = request.args.get("q", "").strip()[:150]
    pattern = f"%{_escape_like(q)}%"
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM designs "
            "WHERE (?='All' OR status=?) "
            "AND (title LIKE ? ESCAPE '\\' OR niche LIKE ? ESCAPE '\\') "
            "ORDER BY created DESC",
            (status, status, pattern, pattern),
        ).fetchall()
        counts = dict(
            conn.execute(
                "SELECT status, count(*) FROM designs GROUP BY status"
            ).fetchall()
        )
    return render_template(
        "dashboard.html",
        rows=rows,
        counts=counts,
        status=status,
        q=q,
        csrf=session["csrf"],
    )


@app.post("/design")
def create() -> Any:
    """Create a design entry with optional sanitized PNG/JPEG/WEBP artwork upload."""
    if not _write_limiter.allow(_client_ip()):
        abort(429, "Too many design submissions; please wait")
    title = request.form.get("title", "").strip()[:200]
    if not title:
        abort(400, "Title is required")
    niche = request.form.get("niche", "").strip()[:120]
    brief = request.form.get("brief", "").strip()[:4000]

    ident = uuid.uuid4().hex
    filename: str | None = None
    saved_path: pathlib.Path | None = None
    data_dir = get_data_dir()

    upload = request.files.get("artwork")
    if upload and upload.filename:
        try:
            with Image.open(upload.stream, formats=("PNG", "JPEG", "WEBP")) as im:
                if (
                    im.width <= 0
                    or im.height <= 0
                    or im.width * im.height > MAX_IMAGE_PIXELS
                ):
                    abort(400, "Image dimensions exceed allowed limits")
                converted = im.convert("RGBA")
                filename = f"{ident}.png"
                saved_path = _safe_art_path(data_dir, filename)
                if saved_path is None:
                    abort(400, "Invalid artwork path")
                converted.save(saved_path, format="PNG")
        except (
            OSError,
            ValueError,
            Image.DecompressionBombError,
            Image.UnidentifiedImageError,
        ):
            abort(400, "Unsupported or invalid artwork image")

    try:
        with db() as conn:
            conn.execute(
                "INSERT INTO designs(id, title, niche, brief, image) VALUES(?, ?, ?, ?, ?)",
                (ident, title, niche, brief, filename),
            )
    except Exception:
        if saved_path and saved_path.exists():
            saved_path.unlink(missing_ok=True)
        raise
    return redirect("/")


@app.post("/design/<ident>/review")
def review(ident: str) -> Any:
    """Update review status and revision notes for an existing design."""
    _validate_design_id(ident)
    status = request.form.get("status", "")
    if status not in VALID_STATUSES:
        abort(400, "Invalid review status")
    notes = request.form.get("notes", "").strip()[:4000]
    with db() as conn:
        row = conn.execute("SELECT image FROM designs WHERE id=?", (ident,)).fetchone()
        if not row:
            abort(404)
        if status == "Approved" and not row["image"]:
            abort(400, "Upload artwork before approval")
        conn.execute(
            "UPDATE designs SET status=?, notes=? WHERE id=?",
            (status, notes, ident),
        )
    return redirect("/")


@app.get("/art/<ident>")
def art(ident: str) -> Any:
    """Serve stored artwork PNG securely with path containment checks."""
    _validate_design_id(ident)
    data_dir = get_data_dir()
    with db() as conn:
        row = conn.execute("SELECT image FROM designs WHERE id=?", (ident,)).fetchone()
    if not row or not row["image"]:
        abort(404)
    art_path = _safe_art_path(data_dir, row["image"])
    if art_path is None or not art_path.is_file():
        abort(404)
    return send_from_directory(
        data_dir,
        art_path.name,
        mimetype="image/png",
        as_attachment=request.args.get("download") == "1",
    )


@app.post("/design/<ident>/generate")
def generate_art(ident: str) -> Any:
    """Generate transparent 5000x5500 artwork for a design via OpenAI Images API."""
    _validate_design_id(ident)
    if not _gen_limiter.allow(_client_ip()):
        abort(429, "Generation rate limit reached; please wait")
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        abort(503, "Set OPENAI_API_KEY before starting the studio")

    with db() as conn:
        row = conn.execute("SELECT * FROM designs WHERE id=?", (ident,)).fetchone()
    if not row:
        abort(404)

    prompt = (
        "Create original apparel artwork, transparent background, "
        "no existing brands or characters. "
        f"{str(row['title'])[:200]} {str(row['brief'])[:2000]} "
        f"Revision feedback: {str(row['notes'])[:1000]}"
    )
    payload = json.dumps(
        {
            "model": os.environ.get("IMAGE_MODEL", "gpt-image-1"),
            "prompt": prompt,
            "size": "1024x1536",
            "background": "transparent",
            "n": 1,
        }
    ).encode("utf-8")

    data_dir = get_data_dir()
    filename = f"{uuid.uuid4().hex}.png"
    target_path = _safe_art_path(data_dir, filename)
    if target_path is None:
        abort(500)

    try:
        result = net.fetch_json(
            "https://api.openai.com/v1/images/generations",
            method="POST",
            data=payload,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            timeout=180,
            max_bytes=32_000_000,
        )
        b64_data = result["data"][0]["b64_json"]
        raw_bytes = base64.b64decode(b64_data, validate=True)
        with Image.open(io.BytesIO(raw_bytes), formats=("PNG",)) as raw_im:
            im = raw_im.convert("RGBA")
            lo, hi = im.getchannel("A").getextrema()
            if lo == 255 or hi == 0:
                raise ValueError("Invalid transparency")
            scale = min(5000 / im.width, 5500 / im.height)
            im = im.resize(
                (round(im.width * scale), round(im.height * scale)),
                Image.Resampling.LANCZOS,
            )
            canvas = Image.new("RGBA", (5000, 5500))
            canvas.alpha_composite(
                im, ((5000 - im.width) // 2, (5500 - im.height) // 2)
            )
            canvas.save(target_path, format="PNG")
    except Exception:
        target_path.unlink(missing_ok=True)
        app.logger.warning("Artwork generation failed")
        abort(502, "Generation failed; check API configuration and billing")

    old_image = row["image"]
    try:
        with db() as conn:
            conn.execute(
                "UPDATE designs SET image=?, status='Pending' WHERE id=?",
                (filename, ident),
            )
    except Exception:
        target_path.unlink(missing_ok=True)
        raise

    if old_image and old_image != filename:
        old_path = _safe_art_path(data_dir, old_image)
        if old_path and old_path.is_file():
            old_path.unlink(missing_ok=True)
    return redirect("/")


@app.get("/export")
def export() -> Any:
    """Bundle approved designs and verified PNG artwork into a downloadable ZIP archive."""
    data_dir = get_data_dir()
    with db() as conn:
        rows = conn.execute(
            "SELECT * FROM designs WHERE status='Approved' AND image IS NOT NULL"
        ).fetchall()

    catalog: list[dict[str, Any]] = []
    files_to_pack: list[tuple[pathlib.Path, str]] = []
    for row in rows:
        if not _DESIGN_ID_RE.fullmatch(str(row["id"])):
            continue
        art_path = _safe_art_path(data_dir, row["image"])
        if art_path is None or not art_path.is_file():
            continue
        arcname = f"artwork/{row['id']}.png"
        files_to_pack.append((art_path, arcname))
        entry = dict(row)
        entry["artwork"] = arcname
        catalog.append(entry)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("catalog.json", json.dumps(catalog, indent=2))
        for art_path, arcname in files_to_pack:
            archive.write(art_path, arcname)
    buf.seek(0)
    return send_file(
        buf,
        mimetype="application/zip",
        as_attachment=True,
        download_name="merchnado-approved.zip",
    )


@app.get("/discovery")
def discovery() -> str:
    """Render marketplace niche discovery and saved reference imports."""
    from discovery import discover, marketplace_links, sources

    session.setdefault("csrf", secrets.token_hex(32))
    q = request.args.get("q", "").strip()[:150]
    all_sources = sources()
    valid_source_urls = {s.get("url", "") for s in all_sources}
    selected = request.args.get("source", "").strip()
    if selected and selected not in valid_source_urls:
        selected = ""

    rows: list[dict[str, Any]] = []
    message = ""
    if q or selected or request.args.get("scan"):
        try:
            rows, message = discover(q, selected)
        except Exception:
            message = (
                "Marketplace request failed; check API access. "
                "Search links remain available."
            )

    if request.args.get("imported") or q:
        with db() as conn:
            saved = [
                json.loads(r[0])
                for r in conn.execute("SELECT payload FROM research_listings LIMIT 500")
            ]
        known = {item["url"] for item in rows}
        terms = q.casefold().split()
        rows.extend(
            item
            for item in saved
            if item.get("url") not in known
            and all(term in str(item.get("title", "")).casefold() for term in terms)
        )
        if request.args.get("imported"):
            message = f"Saved references: {len(rows)}; sales unknown."

    return render_template(
        "discovery.html",
        q=q,
        rows=rows,
        message=message,
        sources=all_sources,
        links=marketplace_links(q) if q else {},
        csrf=session["csrf"],
    )


@app.post("/discovery/import")
def import_discovery() -> Any:
    """Import permitted saved HTML snapshots or candidate listing JSON references."""
    if not _write_limiter.allow(_client_ip()):
        abort(429, "Too many import requests; please wait")
    from discovery import is_apparel, parse_saved_page, sources

    upload = request.files.get("snapshot")
    if upload and upload.filename:
        source_url = request.form.get("source", "")
        source = next((s for s in sources() if s.get("url") == source_url), None)
        if not source:
            abort(400, "Select a saved source")
        raw = upload.read(MAX_HTML_UPLOAD_BYTES + 1)
        if len(raw) > MAX_HTML_UPLOAD_BYTES:
            abort(400, "HTML exceeds 8 MB")
        items = parse_saved_page(raw.decode("utf-8", "replace"), source)
    else:
        try:
            items = json.loads(request.form.get("listings", ""))
        except ValueError:
            abort(400, "Invalid JSON")

    if not isinstance(items, list) or len(items) > 500:
        abort(400, "Expected up to 500 listings")

    rows: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = " ".join(str(item.get("title", "")).split())[:500]
        url = str(item.get("url", "")).strip()
        try:
            parsed = net.validate_url(url, allow_http=False)
        except ValueError:
            continue
        host = (parsed.hostname or "").removeprefix("www.").lower()
        if host not in ALLOWED_IMPORT_HOSTS or not is_apparel(title):
            continue

        image = str(item.get("image", "")).strip()
        try:
            if image:
                net.validate_url(image, allow_http=False)
        except ValueError:
            image = ""

        rows.append(
            {
                "title": title,
                "url": url,
                "image": image,
                "source": host,
                "favorites": None,
                "signal": "Imported reference; sales unknown",
            }
        )

    with db() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO research_listings(url, payload) VALUES(?, ?)",
            [(item["url"], json.dumps(item)) for item in rows],
        )
    return redirect("/discovery?imported=1")


def _install_signal_handlers() -> None:
    def _handle_shutdown(signum: int, _frame: Any) -> None:
        app.logger.info("Received signal %s; shutting down MerchNado", signum)
        raise SystemExit(0)

    for sig in (signal.SIGTERM, signal.SIGINT):
        if threading.current_thread() is threading.main_thread():
            signal.signal(sig, _handle_shutdown)


def main() -> None:
    """Start the local Flask development server with safe host-binding checks."""
    host = os.environ.get("STUDIO_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.environ.get("STUDIO_PORT", "8085"))
    if host not in ("127.0.0.1", "::1", "localhost") and not os.getenv("STUDIO_PASSWORD"):
        raise SystemExit(
            "Refusing to bind non-loopback host without STUDIO_PASSWORD configured"
        )
    _install_signal_handlers()
    app.run(host=host, port=port)


if __name__ == "__main__":
    main()
