"""Integration, workflow, and security tests for the MerchNado Flask application."""

from __future__ import annotations

import base64
import io
import json
import os
import pathlib
import secrets
import sqlite3
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from PIL import Image

_TMP_DIR = tempfile.TemporaryDirectory()
os.environ["MERCHNADO_DATA_DIR"] = str(pathlib.Path(_TMP_DIR.name) / "data")

import app as app_module  # noqa: E402
from app import _auth_limiter, _gen_limiter, _safe_art_path, app, db, get_data_dir  # noqa: E402


def _make_png_bytes(
    color: tuple[int, int, int, int] = (255, 0, 0, 128),
    size: tuple[int, int] = (100, 100),
) -> io.BytesIO:
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, "PNG")
    buf.seek(0)
    return buf


class StudioTest(unittest.TestCase):
    """End-to-end tests for studio workflows, database safety, and exports."""

    def setUp(self) -> None:
        _auth_limiter.reset("127.0.0.1")
        _gen_limiter.reset("127.0.0.1")
        with db() as conn:
            conn.execute("DELETE FROM designs")
            conn.execute("DELETE FROM research_listings")

    def test_workflow(self) -> None:
        client = app.test_client()
        resp = client.get("/")
        self.assertEqual(resp.status_code, 200)
        with client.session_transaction() as sess:
            token = sess["csrf"]

        self.assertEqual(client.post("/design", data={"title": "Invalid"}).status_code, 403)
        im = _make_png_bytes((0, 0, 0, 0))
        created = client.post(
            "/design",
            data={
                "csrf": token,
                "title": "Test artwork",
                "niche": "Coastal",
                "artwork": (im, "test.png"),
            },
        )
        self.assertEqual(created.status_code, 302)

        with db() as conn:
            ident = conn.execute(
                "SELECT id FROM designs WHERE title='Test artwork'"
            ).fetchone()[0]

        reviewed = client.post(
            f"/design/{ident}/review",
            data={"csrf": token, "status": "Approved", "notes": "Ready"},
        )
        self.assertEqual(reviewed.status_code, 302)
        self.assertIn(b"Test artwork", client.get("/?status=Approved").data)
        self.assertNotIn(b"Test artwork", client.get("/?status=Rejected").data)

        art_resp = client.get(f"/art/{ident}?download=1")
        self.assertEqual(art_resp.status_code, 200)
        self.assertEqual(art_resp.mimetype, "image/png")
        art_resp.close()

    def test_sqlite_connection_cleanup_and_wal(self) -> None:
        with db() as conn:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_healthz(self) -> None:
        client = app.test_client()
        resp = client.get("/healthz")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"status": "ok"})

        pw = secrets.token_urlsafe(12)
        with patch.dict(os.environ, {"STUDIO_PASSWORD": pw}):
            self.assertEqual(client.get("/healthz").status_code, 200)
            self.assertEqual(
                client.get("/healthz", environ_overrides={"REMOTE_ADDR": "192.0.2.10"}).status_code,
                401,
            )

        with patch.dict(os.environ):
            os.environ.pop("STUDIO_PASSWORD", None)
            self.assertEqual(
                client.get("/healthz", environ_overrides={"REMOTE_ADDR": "192.0.2.10"}).status_code,
                403,
            )

    def test_like_wildcard_escape(self) -> None:
        client = app.test_client()
        client.get("/")
        with client.session_transaction() as sess:
            token = sess["csrf"]
        client.post("/design", data={"csrf": token, "title": "Coastal Pelican", "niche": "Beach"})
        client.post("/design", data={"csrf": token, "title": "100% Real Wave", "niche": "Ocean"})

        res_percent = client.get("/?q=%25")
        self.assertIn(b"100% Real Wave", res_percent.data)
        self.assertNotIn(b"Coastal Pelican", res_percent.data)

    def test_review_requires_artwork_and_export_zip(self) -> None:
        client = app.test_client()
        client.get("/")
        with client.session_transaction() as sess:
            token = sess["csrf"]

        client.post("/design", data={"csrf": token, "title": "No Art Yet"})
        with db() as conn:
            no_art_id = conn.execute(
                "SELECT id FROM designs WHERE title='No Art Yet'"
            ).fetchone()[0]
        self.assertEqual(
            client.post(
                f"/design/{no_art_id}/review",
                data={"csrf": token, "status": "Approved"},
            ).status_code,
            400,
        )

        # Upload JPEG artwork and approve -> verify ZIP export contents
        jpeg_buf = io.BytesIO()
        Image.new("RGB", (60, 60), (10, 20, 30)).save(jpeg_buf, "JPEG")
        jpeg_buf.seek(0)
        client.post(
            "/design",
            data={
                "csrf": token,
                "title": "Approved Tee",
                "niche": "Retro",
                "artwork": (jpeg_buf, "art.jpg"),
            },
        )
        with db() as conn:
            art_id = conn.execute(
                "SELECT id FROM designs WHERE title='Approved Tee'"
            ).fetchone()[0]
        client.post(
            f"/design/{art_id}/review",
            data={"csrf": token, "status": "Approved", "notes": "LGTM"},
        )

        export_resp = client.get("/export")
        self.assertEqual(export_resp.status_code, 200)
        self.assertEqual(export_resp.mimetype, "application/zip")
        with zipfile.ZipFile(io.BytesIO(export_resp.data), "r") as zf:
            names = zf.namelist()
            self.assertIn("catalog.json", names)
            self.assertIn(f"artwork/{art_id}.png", names)
            catalog = json.loads(zf.read("catalog.json"))
            self.assertEqual(len(catalog), 1)
            self.assertEqual(catalog[0]["id"], art_id)
        export_resp.close()

    def test_generate_art_workflow(self) -> None:
        client = app.test_client()
        client.get("/")
        with client.session_transaction() as sess:
            token = sess["csrf"]

        old_im = _make_png_bytes((20, 30, 40, 100))
        client.post(
            "/design",
            data={
                "csrf": token,
                "title": "Mountain Pines",
                "niche": "Outdoors",
                "artwork": (old_im, "old.png"),
            },
        )
        with db() as conn:
            row = conn.execute(
                "SELECT id, image FROM designs WHERE title='Mountain Pines'"
            ).fetchone()
            ident, old_filename = row["id"], row["image"]

        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            self.assertEqual(
                client.post(f"/design/{ident}/generate", data={"csrf": token}).status_code,
                503,
            )

        raw_png = _make_png_bytes((120, 200, 150, 180), (128, 192)).getvalue()
        generated_b64 = base64.b64encode(raw_png).decode("ascii")
        api_key = secrets.token_urlsafe(12)
        with (
            patch.dict(os.environ, {"OPENAI_API_KEY": api_key}),
            patch("app.net.fetch_json", return_value={"data": [{"b64_json": generated_b64}]}),
        ):
            resp = client.post(f"/design/{ident}/generate", data={"csrf": token})
            self.assertEqual(resp.status_code, 302)

        with db() as conn:
            updated = conn.execute(
                "SELECT image, status FROM designs WHERE id=?", (ident,)
            ).fetchone()
        self.assertEqual(updated["status"], "Pending")
        self.assertNotEqual(updated["image"], old_filename)
        self.assertFalse((get_data_dir() / old_filename).exists())
        new_path = get_data_dir() / updated["image"]
        self.assertTrue(new_path.is_file())
        with Image.open(new_path) as exported:
            self.assertEqual(exported.size, (5000, 5500))

    def test_discovery_import_json_and_html(self) -> None:
        client = app.test_client()
        client.get("/discovery")
        with client.session_transaction() as sess:
            token = sess["csrf"]

        listings = [
            {
                "title": "Vintage Surf T-Shirt",
                "url": "https://www.etsy.com/listing/12345/vintage-surf",
                "image": "https://i.etsystatic.com/surf.jpg",
            },
            {
                "title": "Forbidden Javascript Image T-Shirt",
                "url": "https://www.amazon.com/dp/B000000001",
                "image": "javascript:alert(1)",
            },
            {
                "title": "Untrusted Host T-Shirt",
                "url": "https://evil.example/listing/1",
                "image": "https://evil.example/1.png",
            },
            {
                "title": "Digital SVG Bundle",
                "url": "https://www.etsy.com/listing/99999/svg-bundle",
                "image": "https://i.etsystatic.com/bundle.jpg",
            },
        ]
        resp = client.post(
            "/discovery/import",
            data={"csrf": token, "listings": json.dumps(listings)},
        )
        self.assertEqual(resp.status_code, 302)

        page = client.get("/discovery?imported=1")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Vintage Surf T-Shirt", page.data)
        self.assertIn(b"Forbidden Javascript Image T-Shirt", page.data)
        self.assertNotIn(b"javascript:alert(1)", page.data)
        self.assertNotIn(b"Untrusted Host T-Shirt", page.data)
        self.assertNotIn(b"Digital SVG Bundle", page.data)


class StudioAccess(unittest.TestCase):
    """Security regression tests for access control, headers, CSRF, uploads, and rate limits."""

    def setUp(self) -> None:
        _auth_limiter.reset("127.0.0.1")
        _auth_limiter.reset("192.0.2.1")

    def test_private_access(self) -> None:
        client = app.test_client()
        with patch.dict(os.environ):
            os.environ.pop("STUDIO_PASSWORD", None)
            self.assertEqual(
                client.get("/", environ_overrides={"REMOTE_ADDR": "192.0.2.1"}).status_code,
                403,
            )
            self.assertEqual(client.post("/design", data={"csrf": "missing"}).status_code, 403)

        test_pw = secrets.token_urlsafe(16)
        with patch.dict(os.environ, {"STUDIO_PASSWORD": test_pw}):
            self.assertEqual(client.get("/").status_code, 401)
            self.assertEqual(client.get("/", auth=("admin", test_pw)).status_code, 200)

    def test_security_headers_and_csp(self) -> None:
        client = app.test_client()
        resp = client.get("/")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")
        self.assertEqual(
            resp.headers.get("Permissions-Policy"),
            "camera=(), microphone=(), geolocation=()",
        )
        csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("'unsafe-inline'", csp)
        self.assertEqual(resp.headers.get("Cache-Control"), "no-store")

    def test_origin_and_referer_csrf_enforcement(self) -> None:
        client = app.test_client()
        client.get("/")
        with client.session_transaction() as sess:
            token = sess["csrf"]

        bad_origin = client.post(
            "/design",
            data={"csrf": token, "title": "Cross Origin"},
            headers={"Origin": "https://attacker.example"},
        )
        self.assertEqual(bad_origin.status_code, 403)

        null_origin = client.post(
            "/design",
            data={"csrf": token, "title": "Null Origin"},
            headers={"Origin": "null"},
        )
        self.assertEqual(null_origin.status_code, 403)

        bad_referer = client.post(
            "/design",
            data={"csrf": token, "title": "Cross Referer"},
            headers={"Referer": "https://attacker.example/page"},
        )
        self.assertEqual(bad_referer.status_code, 403)

        good_origin = client.post(
            "/design",
            data={"csrf": token, "title": "Same Origin"},
            headers={"Origin": "http://localhost"},
        )
        self.assertEqual(good_origin.status_code, 302)

    def test_invalid_uploads_and_path_traversal(self) -> None:
        client = app.test_client()
        client.get("/")
        with client.session_transaction() as sess:
            token = sess["csrf"]

        fake_image = io.BytesIO(b"not an image")
        resp = client.post(
            "/design",
            data={"csrf": token, "title": "Bad Upload", "artwork": (fake_image, "bad.png")},
        )
        self.assertEqual(resp.status_code, 400)

        # Path traversal attempt in art route or _safe_art_path helper
        self.assertEqual(client.get("/art/not-a-valid-uuid").status_code, 404)
        self.assertEqual(client.get("/art/../../etc/passwd").status_code, 404)
        self.assertIsNone(_safe_art_path(get_data_dir(), "../studio.db"))
        self.assertIsNone(_safe_art_path(get_data_dir(), "arbitrary.png"))

    def test_auth_rate_limiting(self) -> None:
        client = app.test_client()
        test_pw = secrets.token_urlsafe(16)
        wrong_pw = secrets.token_urlsafe(16)
        with patch.dict(os.environ, {"STUDIO_PASSWORD": test_pw}):
            for _ in range(15):
                r = client.get("/", auth=("admin", wrong_pw))
                self.assertEqual(r.status_code, 401)
            blocked = client.get("/", auth=("admin", test_pw))
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(blocked.headers.get("Retry-After"), "60")

    def test_non_loopback_bind_refused_without_password(self) -> None:
        with patch.dict(os.environ, {"STUDIO_HOST": "192.0.2.1"}):
            os.environ.pop("STUDIO_PASSWORD", None)
            with self.assertRaises(SystemExit):
                app_module.main()


if __name__ == "__main__":
    unittest.main()
