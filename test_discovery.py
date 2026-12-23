"""Unit and security tests for discovery parsing, allowlists, SSRF guards, and caching."""

from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch

import discovery
import net


class DiscoveryTest(unittest.TestCase):
    """Tests for marketplace parsing, permissions, SSRF defenses, and cache bounds."""

    def setUp(self) -> None:
        discovery._cache.clear()

    def test_is_apparel(self) -> None:
        self.assertTrue(discovery.is_apparel("Retro Sunset Graphic T-Shirt"))
        self.assertTrue(discovery.is_apparel("Coastal Pelican Hoodie"))
        self.assertFalse(discovery.is_apparel("T-Shirt Design SVG Bundle Digital Download"))
        self.assertFalse(discovery.is_apparel("Vintage Tees Paperback Book"))

    def test_parse_products_jsonld(self) -> None:
        payload = json.dumps(
            [
                {
                    "@type": "Product",
                    "name": "Ocean Wave T-Shirt",
                    "url": "/listing/101/ocean-tee",
                    "image": "https://cdn.etsy.com/1.jpg",
                },
                {
                    "@type": "Product",
                    "name": "Offsite Shirt",
                    "url": "https://evil.example/listing/2",
                    "image": "https://evil.example/2.jpg",
                },
                {
                    "@type": "Product",
                    "name": "Bad Image Hoodie",
                    "url": "https://www.etsy.com/listing/102/hoodie",
                    "image": "javascript:alert(1)",
                },
            ]
        )
        html = f'<html><head><script type="application/ld+json">{payload}</script></head></html>'
        source = {"provider": "Etsy", "url": "https://www.etsy.com/market/test"}
        rows = discovery.parse_products(html, source, source["url"])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["url"], "https://www.etsy.com/listing/101/ocean-tee")
        self.assertEqual(rows[0]["image"], "https://cdn.etsy.com/1.jpg")
        self.assertEqual(rows[1]["image"], "")

    def test_parse_saved_page_anchors(self) -> None:
        html = """
        <html><body>
          <a href="/dp/B012345678?ref=sr_1" aria-label="Coastal Pelican T-Shirt">
            <img src="https://m.media-amazon.com/images/I/pelican.jpg" alt="">
          </a>
          <a href="https://other.example/dp/B999">Malicious Link T-Shirt</a>
          <a href="/dp/B098765432">Digital Download SVG Bundle</a>
        </body></html>
        """
        source = {"provider": "Amazon", "url": "https://www.amazon.com/s?k=tshirts"}
        rows = discovery.parse_saved_page(html, source)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["url"], "https://www.amazon.com/dp/B012345678")
        self.assertEqual(rows[0]["signal"], "Saved page reference; sales unknown")

    def test_indexed_search_validates_searxng_scheme(self) -> None:
        source = {"name": "Best Seller", "provider": "TeePublic", "url": "https://www.teepublic.com/t-shirts"}
        with patch.dict(os.environ, {"SEARXNG_URL": "file:///etc/passwd"}):
            rows, msg = discovery.indexed_search(source, "coastal")
        self.assertEqual(rows, [])
        self.assertIn("invalid", msg.lower())

        fake_payload = {
            "results": [
                {
                    "title": "Surf Club T-Shirt",
                    "url": "https://www.teepublic.com/t-shirt/123-surf",
                    "thumbnail": "https://images.teepublic.com/123.png",
                },
                {
                    "title": "Other Site T-Shirt",
                    "url": "https://attacker.example/t-shirt/123",
                },
            ],
            "unresponsive_engines": [],
        }
        with (
            patch.dict(os.environ, {"SEARXNG_URL": "http://127.0.0.1:8080"}),
            patch("discovery.net.fetch_json", return_value=fake_payload),
        ):
            rows, msg = discovery.indexed_search(source, "surf")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Surf Club T-Shirt")

    def test_direct_search_permissions_robots_and_challenge(self) -> None:
        source = {"name": "Etsy Top", "provider": "Etsy", "url": "https://www.etsy.com/market/test"}

        # Refuses empty allowlist
        with patch.dict(os.environ, {"MERCHNADO_ALLOWED_HOSTS": ""}):
            rows, msg = discovery.direct_search(source, "")
        self.assertEqual(rows, [])
        self.assertIn("not enabled", msg)

        # Stops on robots disallow
        with (
            patch.dict(os.environ, {"MERCHNADO_ALLOWED_HOSTS": "etsy.com"}),
            patch(
                "discovery.net.fetch_bytes",
                return_value=(200, b"User-agent: *\nDisallow: /market/\n"),
            ),
        ):
            rows, msg = discovery.direct_search(source, "")
        self.assertEqual(rows, [])
        self.assertIn("Robots policy disallows", msg)

        # Stops on CAPTCHA / human verification challenge
        with (
            patch.dict(os.environ, {"MERCHNADO_ALLOWED_HOSTS": "etsy.com"}),
            patch(
                "discovery.net.fetch_bytes",
                side_effect=[
                    net.HttpError(404, "Not Found", "https://www.etsy.com/robots.txt"),
                    (200, b"<html>Please verify you are human to continue</html>"),
                ],
            ),
        ):
            rows, msg = discovery.direct_search(source, "")
        self.assertEqual(rows, [])
        self.assertIn("challenge", msg.lower())

    def test_cache_is_bounded(self) -> None:
        for i in range(discovery._MAX_CACHE_ENTRIES + 40):
            discovery._cache_set(("direct", f"https://example.com/{i}", "q"), 100.0, ([], "ok"))
        self.assertLessEqual(len(discovery._cache), discovery._MAX_CACHE_ENTRIES)

    def test_discover_local_keyword_filtering(self) -> None:
        sample_html = (
            '<script type="application/ld+json">'
            + json.dumps(
                [
                    {
                        "@type": "Product",
                        "name": "Retro Pelican T-Shirt",
                        "url": "https://www.etsy.com/listing/1/pelican",
                    },
                    {
                        "@type": "Product",
                        "name": "Mountain Bear T-Shirt",
                        "url": "https://www.etsy.com/listing/2/bear",
                    },
                ]
            )
            + "</script>"
        ).encode("utf-8")

        fake_sources = [
            {
                "name": "Etsy Top",
                "provider": "Etsy",
                "url": "https://www.etsy.com/market/test",
            }
        ]
        with (
            patch("discovery.sources", return_value=fake_sources),
            patch.dict(os.environ, {"MERCHNADO_ALLOWED_HOSTS": "etsy.com", "ETSY_API_KEY": ""}),
            patch(
                "discovery.net.fetch_bytes",
                side_effect=[
                    net.HttpError(404, "Not Found", "https://www.etsy.com/robots.txt"),
                    (200, sample_html),
                ],
            ),
        ):
            rows, msg = discovery.discover("pelican")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Retro Pelican T-Shirt")
        self.assertIn("1 matching keyword", msg)


if __name__ == "__main__":
    unittest.main()
