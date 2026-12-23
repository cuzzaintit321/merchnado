"""Unit and security tests for net client, research CLI, social adapter, and automation."""

from __future__ import annotations

import base64
import io
import json
import os
import pathlib
import secrets
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

import automation
import net
import research
import social


class NetClientTest(unittest.TestCase):
    """Security validation tests for the stdlib HTTP/HTTPS helper."""

    def test_validate_url_blocks_unsafe_schemes_credentials_and_metadata_ip(self) -> None:
        for bad in (
            "file:///etc/passwd",
            "ftp://example.com/file",
            "http://example.com/page",
            "https://user:pass@example.com/",
            "https://169.254.169.254/latest/meta-data/",
            "https://example.com/\nheader",
            "",
            "https://example.com/" + "a" * 2050,
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                net.validate_url(bad, allow_http=False, block_private_ips=True)

        parsed = net.validate_url(
            "http://127.0.0.1:8080/search",
            allow_http=True,
            block_private_ips=False,
        )
        self.assertEqual(parsed.hostname, "127.0.0.1")

    def test_redirect_blocks_cross_host_and_downgrade(self) -> None:
        fake_resp = MagicMock()
        fake_resp.status = 302
        fake_resp.reason = "Found"
        fake_resp.getheader.return_value = "https://evil.example/steal"

        fake_conn = MagicMock()
        fake_conn.getresponse.return_value = fake_resp

        with (
            patch("net.http.client.HTTPSConnection", return_value=fake_conn),
            self.assertRaises(ValueError),
        ):
            net.fetch_bytes(
                "https://www.etsy.com/market/test",
                max_redirects=2,
                allowed_redirect_host="etsy.com",
            )


class CliToolsTest(unittest.TestCase):
    """Tests for research.py, social.py, and automation.py."""

    def test_research_observations_csv(self) -> None:
        empty_result = research.analyze_observations(pathlib.Path("research/observations.csv"))
        self.assertEqual(empty_result, [])

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = pathlib.Path(tmp) / "obs.csv"
            csv_path.write_text(
                "niche,source_url,observed_at,notes\n"
                "Coastal Pelican,https://www.etsy.com/listing/1,2026-12-23,Popular\n"
                "coastal pelican,https://www.amazon.com/dp/B01,2026-12-23,Trending\n",
                encoding="utf-8",
            )
            grouped = research.analyze_observations(csv_path)
            self.assertEqual(len(grouped), 1)
            self.assertEqual(grouped[0]["niche"], "coastal pelican")
            self.assertEqual(grouped[0]["observations"], 2)

            bad_csv = pathlib.Path(tmp) / "bad.csv"
            bad_csv.write_text(
                "niche,source_url,observed_at\n"
                "Bad,http://insecure.example/1,2026-12-23\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                research.analyze_observations(bad_csv)

    def test_social_preview_validation_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_path = pathlib.Path(tmp) / "art.png"
            Image.new("RGBA", (400, 400), (10, 120, 200, 180)).save(img_path, "PNG")

            preview = social.prepare_preview(img_path, "Fresh coastal tee concept")
            self.assertGreater(len(preview), 0)
            self.assertLessEqual(len(preview), 1_000_000)

            with self.assertRaises(ValueError):
                social.prepare_preview(img_path, "x" * 301)

            with (
                patch(
                    "sys.argv",
                    ["social.py", "--image", str(img_path), "--caption", "Valid caption"],
                ),
                patch("builtins.print") as mock_print,
            ):
                social.main()
            mock_print.assert_called_with("Dry run: preview validated; no post sent")

    def test_automation_validates_repo_and_generates_output(self) -> None:
        with patch.dict(
            os.environ,
            {"GITHUB_REPOSITORY": "../evil/repo", "GH_TOKEN": secrets.token_urlsafe(8)},
        ):
            with self.assertRaises(ValueError):
                automation.api("/issues", {"title": "test"})

        buf = io.BytesIO()
        Image.new("RGBA", (64, 64), (10, 20, 30, 120)).save(buf, "PNG")
        b64_png = base64.b64encode(buf.getvalue()).decode("ascii")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = pathlib.Path(tmp)
            with (
                patch.object(automation, "ROOT", tmp_root),
                patch.dict(
                    os.environ,
                    {
                        "OPENAI_API_KEY": secrets.token_urlsafe(8),
                        "GH_TOKEN": secrets.token_urlsafe(8),
                        "GITHUB_REPOSITORY": "cuzzaintit321/merchnado",
                        "GITHUB_RUN_ID": "42",
                        "DESIGN_BRIEF": "Original retro lighthouse tee",
                    },
                ),
                patch(
                    "automation.net.fetch_json",
                    side_effect=[
                        {"data": [{"b64_json": b64_png}]},
                        {"number": 99},
                    ],
                ) as mock_fetch,
            ):
                automation.generate()

            self.assertTrue((tmp_root / "output" / "design.png").is_file())
            manifest_text = (tmp_root / "output" / "manifest.json").read_text(encoding="utf-8")
            manifest = json.loads(manifest_text)
            self.assertEqual(manifest["status"], "pending")
            self.assertEqual(manifest["brief"], "Original retro lighthouse tee")
            self.assertEqual(mock_fetch.call_count, 2)


if __name__ == "__main__":
    unittest.main()
