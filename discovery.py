"""Permitted marketplace discovery, HTML snapshot parsing, and local filtering."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.robotparser import RobotFileParser

import net

_CACHE_TTL_SECONDS = 900
_MAX_CACHE_ENTRIES = 256
_MAX_HTML_BYTES = 8_000_000

_cache: dict[tuple[str, str, str], tuple[float, tuple[list[dict[str, Any]], str]]] = {}
_lock = threading.Lock()


def marketplace_links(q: str) -> dict[str, str]:
    """Build outbound marketplace search links for manual research."""
    encoded = urllib.parse.quote_plus(q)
    return {
        "Etsy": f"https://www.etsy.com/search?q={encoded}",
        "Amazon": f"https://www.amazon.com/s?k={encoded}",
        "TeePublic": f"https://www.teepublic.com/t-shirts?query={encoded}",
        "Redbubble": f"https://www.redbubble.com/shop/?query={encoded}",
        "Google Trends": f"https://trends.google.com/trends/explore?geo=US&q={encoded}",
    }


def _safe_https_url(value: Any) -> str:
    if not isinstance(value, str) or len(value) > net.MAX_URL_LENGTH:
        return ""
    try:
        net.validate_url(value, allow_http=False)
    except ValueError:
        return ""
    return value


def etsy_discover(q: str) -> tuple[list[dict[str, Any]], str]:
    """Query the official Etsy v3 API when ETSY_API_KEY is configured."""
    key = os.environ.get("ETSY_API_KEY", "").strip()
    if not key:
        return (
            [],
            "Etsy API key not configured. Use marketplace search links or record "
            "observations manually.",
        )
    query = urllib.parse.urlencode({"keywords": q, "limit": 50, "includes": "Images"})
    url = f"https://openapi.etsy.com/v3/application/listings/active?{query}"
    payload = net.fetch_json(url, headers={"x-api-key": key}, timeout=25, max_bytes=4_000_000)

    rows: list[dict[str, Any]] = []
    for item in payload.get("results", []):
        if not isinstance(item, dict):
            continue
        images = item.get("images") or []
        first_image = (
            images[0].get("url_570xN", "")
            if images and isinstance(images[0], dict)
            else ""
        )
        listing_url = _safe_https_url(item.get("url", ""))
        if not listing_url:
            continue
        rows.append(
            {
                "title": str(item.get("title", ""))[:500],
                "url": listing_url,
                "image": _safe_https_url(first_image),
                "favorites": item.get("num_favorers"),
                "source": "Etsy",
            }
        )
    rows.sort(key=lambda x: x["favorites"] or 0, reverse=True)
    return rows, "Ranked by available favorites, not sales."


def sources() -> list[dict[str, Any]]:
    """Load configured research source definitions."""
    data = json.loads((Path(__file__).parent / "research/sources.json").read_text(encoding="utf-8"))
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def is_apparel(title: str) -> bool:
    """Return True if a listing title refers to physical apparel rather than digital/print media."""
    lowered = title.lower()
    has_apparel = bool(
        re.search(
            r"\b(?:t[ -]?shirts?|tee shirts?|graphic tees?|tees?|hoodies?|sweatshirts?)\b",
            lowered,
        )
    )
    excluded = bool(
        re.search(
            r"\b(?:ebook|paperback|hardcover|audiobook|kindle edition|"
            r"digital download|svg bundle|png bundle)\b",
            lowered,
        )
    )
    return has_apparel and not excluded


def indexed_search(source: dict[str, Any], q: str) -> tuple[list[dict[str, Any]], str]:
    """Use an explicitly configured search service, not direct marketplace scraping."""
    endpoint = os.environ.get("SEARXNG_URL", "").strip().rstrip("/")
    if not endpoint:
        return [], "Search service not configured"
    try:
        net.validate_url(endpoint, allow_http=True, block_private_ips=False)
    except ValueError:
        return [], "Search service URL is invalid"

    host = urllib.parse.urlsplit(source["url"]).hostname or ""
    canonical_host = host.removeprefix("www.")
    terms = f"{q} t shirt" if q else str(source.get("name", ""))
    query = f"site:{canonical_host} {terms}".strip()
    search_url = f"{endpoint}/search?" + urllib.parse.urlencode(
        {"q": query, "format": "json", "categories": "general"}
    )
    payload = net.fetch_json(
        search_url,
        headers={"Accept": "application/json"},
        timeout=15,
        max_bytes=4_000_000,
        allow_http=True,
        block_private_ips=False,
    )

    rows: list[dict[str, Any]] = []
    allowed_paths = (
        "/dp/",
        "/gp/product/",
        "/listing/",
        "/t-shirt/",
        "/t-shirts/",
        "/i/",
        "/people/",
    )
    for item in payload.get("results", [])[:50]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", ""))[:500]
        if not is_apparel(title):
            continue
        url = str(item.get("url", ""))
        if not _safe_https_url(url):
            continue
        parsed = urllib.parse.urlsplit(url)
        if parsed.hostname not in (host, canonical_host):
            continue
        if not any(part in parsed.path for part in allowed_paths):
            continue
        image = _safe_https_url(item.get("img_src") or item.get("thumbnail") or "")
        rows.append(
            {
                "title": title,
                "url": url,
                "image": image,
                "favorites": None,
                "source": source["provider"],
                "signal": "Indexed listing; sales unknown",
            }
        )
    raw_count = len(payload.get("results", []))
    warn_count = len(payload.get("unresponsive_engines", []))
    return (
        rows,
        f"{len(rows)} apparel matches from {raw_count} raw results; {warn_count} engine warnings",
    )


class ListingParser(HTMLParser):
    """Extract JSON-LD script blocks from HTML safely."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: list[str] = []
        self.active = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and (dict(attrs).get("type") or "").lower() == "application/ld+json":
            self.active = True
            self.parts = []

    def handle_data(self, data: str) -> None:
        if self.active:
            self.parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self.active:
            self.scripts.append("".join(self.parts))
            self.active = False


def parse_products(html: str, source: dict[str, Any], url: str) -> list[dict[str, Any]]:
    """Parse schema.org Product JSON-LD blocks into normalized apparel listing records."""
    parser = ListingParser()
    parser.feed(html[:_MAX_HTML_BYTES])
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    host = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.").lower()
    if not host:
        return rows

    def visit(node: Any, depth: int = 0) -> None:
        if depth > 32 or len(rows) >= 100:
            return
        if isinstance(node, list):
            for item in node:
                visit(item, depth + 1)
        elif isinstance(node, dict):
            types = node.get("@type", [])
            if isinstance(types, str):
                types = [types]
            if isinstance(types, list) and "Product" in types:
                title = node.get("name", "")
                raw_url = node.get("url")
                link = urllib.parse.urljoin(url, raw_url) if isinstance(raw_url, str) else ""
                parsed = urllib.parse.urlsplit(link)
                img = node.get("image", "")
                if isinstance(img, list):
                    img = img[0] if img else ""
                if isinstance(img, dict):
                    img = img.get("url", "")
                link_host = (parsed.hostname or "").removeprefix("www.").lower()
                if (
                    isinstance(title, str)
                    and is_apparel(title)
                    and _safe_https_url(link)
                    and link_host == host
                    and link not in seen
                ):
                    seen.add(link)
                    rows.append(
                        {
                            "title": " ".join(title.split())[:500],
                            "url": link,
                            "image": _safe_https_url(img),
                            "source": source["provider"],
                            "favorites": None,
                            "signal": "Marketplace structured listing; sales unknown",
                        }
                    )
            for value in node.values():
                if isinstance(value, (list, dict)):
                    visit(value, depth + 1)

    for script in parser.scripts:
        try:
            visit(json.loads(script))
        except (ValueError, TypeError, RecursionError):
            continue
    return rows[:100]


def direct_search(source: dict[str, Any], q: str) -> tuple[list[dict[str, Any]], str]:
    """Fetch a permitted marketplace URL with robots.txt, host allowlist, and challenge checks."""
    url = str(source.get("url", ""))
    if q:
        url = marketplace_links(f"{q} t shirt").get(str(source.get("provider", "")), url)
    try:
        parsed = net.validate_url(url, allow_http=False, block_private_ips=False)
    except ValueError:
        return [], "Invalid source URL"

    host = (parsed.hostname or "").removeprefix("www.").lower()
    allowed = {
        item.strip().lower()
        for item in os.environ.get("MERCHNADO_ALLOWED_HOSTS", "").split(",")
        if item.strip()
    }
    if not host or host not in allowed:
        return (
            [],
            "Direct access not enabled: confirm marketplace permission or use authorized API",
        )

    agent = "MerchNadoResearch/1.0"
    req_headers = {"User-Agent": agent, "Accept": "text/html,text/plain"}

    def get(target: str) -> str:
        _, body = net.fetch_bytes(
            target,
            headers=req_headers,
            timeout=12,
            max_bytes=4_000_000,
            allow_http=False,
            block_private_ips=True,
            max_redirects=3,
            allowed_redirect_host=host,
        )
        return body.decode("utf-8", "replace")

    robots = RobotFileParser()
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    try:
        robots.parse(get(robots_url).splitlines())
    except (net.HttpError, HTTPError) as exc:
        if exc.code != 404:
            return [], "Robots policy unavailable; skipped"
        robots.parse([])

    if not robots.can_fetch(agent, url):
        return [], "Robots policy disallows this path; skipped"

    html = get(url)
    if re.search(
        r"robot check|verify you are human|captcha challenge|access denied",
        html[:15000],
        re.I,
    ):
        return [], "Marketplace access challenge; stopped"

    rows = parse_products(html, source, url)
    status = (
        f"{len(rows)} structured apparel listings"
        if rows
        else "No supported product data in page; API or permitted adapter required"
    )
    return rows, status


def _cache_get(key: tuple[str, str, str], now: float) -> tuple[list[dict[str, Any]], str] | None:
    with _lock:
        cached = _cache.get(key)
        if cached and now - cached[0] < _CACHE_TTL_SECONDS:
            return cached[1]
        if cached:
            _cache.pop(key, None)
    return None


def _cache_set(
    key: tuple[str, str, str], now: float, value: tuple[list[dict[str, Any]], str]
) -> None:
    with _lock:
        expired = [k for k, (ts, _) in _cache.items() if now - ts >= _CACHE_TTL_SECONDS]
        for k in expired:
            _cache.pop(k, None)
        while len(_cache) >= _MAX_CACHE_ENTRIES:
            oldest_key = next(iter(_cache))
            _cache.pop(oldest_key, None)
        _cache[key] = (now, value)


def discover(q: str, selected: str = "") -> tuple[list[dict[str, Any]], str]:
    """Query configured discovery sources and return deduplicated apparel listings."""
    targets = [s for s in sources() if not selected or s.get("url") == selected]
    rows: list[dict[str, Any]] = []
    messages: list[str] = []
    seen: set[str] = set()

    for source in targets:
        source_url = str(source.get("url", ""))
        key = ("direct", source_url, q)
        now = time.monotonic()
        cached_val = _cache_get(key, now)
        if cached_val is not None:
            items, status = cached_val
        else:
            try:
                if source.get("provider") == "Etsy" and os.environ.get("ETSY_API_KEY"):
                    items, status = etsy_discover(q or "t shirt")
                else:
                    items, status = direct_search(source, "")
                    if q:
                        terms = q.casefold().split()
                        items = [
                            i for i in items if all(t in i["title"].casefold() for t in terms)
                        ]
                        status += f"; {len(items)} matching keyword"
            except (net.HttpError, HTTPError) as exc:
                items, status = [], f"Marketplace HTTP {exc.code}; stopped"
            except Exception as exc:
                items, status = [], f"Source unavailable ({type(exc).__name__})"
            _cache_set(key, time.monotonic(), (items, status))

        messages.append(f"{source.get('name', 'Source')}: {status}")
        for item in items:
            if item["url"] not in seen and is_apparel(item["title"]):
                seen.add(item["url"])
                rows.append(item)

    return rows, " | ".join(messages)


def parse_saved_page(html: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract references from an operator-supplied, permitted HTML snapshot."""
    url = str(source.get("url", ""))
    bounded_html = html[:_MAX_HTML_BYTES]
    rows = parse_products(bounded_html, source, url)
    seen = {item["url"] for item in rows}
    source_host = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.").lower()
    if not source_host:
        return rows

    class Anchors(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.anchor: dict[str, Any] | None = None

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            attr_map = dict(attrs)
            if tag == "a":
                self.anchor = {
                    "href": attr_map.get("href") or "",
                    "title": attr_map.get("aria-label") or attr_map.get("title") or "",
                    "text": [],
                    "image": "",
                }
            elif tag == "img" and self.anchor is not None:
                self.anchor["image"] = attr_map.get("data-src") or attr_map.get("src") or ""
                if not self.anchor["title"]:
                    self.anchor["title"] = attr_map.get("alt") or ""

        def handle_data(self, data: str) -> None:
            if self.anchor is not None:
                self.anchor["text"].append(data)

        def handle_endtag(self, tag: str) -> None:
            if tag != "a" or self.anchor is None:
                return
            anchor = self.anchor
            self.anchor = None
            if len(rows) >= 500:
                return

            link = urllib.parse.urljoin(url, anchor["href"])
            parsed = urllib.parse.urlsplit(link)
            host = (parsed.hostname or "").removeprefix("www.").lower()
            if parsed.scheme != "https" or host != source_host:
                return
            if not re.search(r"/(?:dp|gp/product|listing|t-shirt|i)/", parsed.path):
                return
            canonical_link = urllib.parse.urlunsplit(
                (parsed.scheme, parsed.netloc, parsed.path, "", "")
            )
            if not _safe_https_url(canonical_link):
                return
            title = anchor["title"] or " ".join(anchor["text"])
            title = " ".join(title.split())[:500]
            if not is_apparel(title) or canonical_link in seen:
                return
            img = urllib.parse.urljoin(url, anchor["image"]) if anchor["image"] else ""
            seen.add(canonical_link)
            rows.append(
                {
                    "title": title,
                    "url": canonical_link,
                    "image": _safe_https_url(img),
                    "source": source["provider"],
                    "favorites": None,
                    "signal": "Saved page reference; sales unknown",
                }
            )

    Anchors().feed(bounded_html)
    return rows[:500]
