"""Hardened stdlib HTTP/HTTPS client with strict scheme, size, and SSRF controls."""

from __future__ import annotations

import http.client
import ipaddress
import json
import socket
import ssl
import urllib.parse
from typing import Any

MAX_URL_LENGTH = 2048
DEFAULT_MAX_BYTES = 8_000_000


class HttpError(Exception):
    """Raised when an HTTP/HTTPS response returns a 4xx or 5xx status code."""

    def __init__(self, code: int, reason: str, url: str) -> None:
        super().__init__(f"HTTP {code} {reason}")
        self.code = code
        self.reason = reason
        self.url = url


def _is_disallowed_ip(
    ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address, *, block_private: bool
) -> bool:
    if ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_unspecified:
        return True
    if block_private and (ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_reserved):
        return True
    return False


def validate_url(
    url: str,
    *,
    allow_http: bool = False,
    block_private_ips: bool = False,
) -> urllib.parse.SplitResult:
    """Validate URL scheme, length, host, port, and optionally resolved IP addresses."""
    if not isinstance(url, str) or not url or len(url) > MAX_URL_LENGTH:
        raise ValueError("Invalid or oversized URL")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise ValueError("Control characters are not allowed in URL")

    parsed = urllib.parse.urlsplit(url)
    allowed_schemes = ("https", "http") if allow_http else ("https",)
    if parsed.scheme.lower() not in allowed_schemes:
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme or 'none'}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Embedded credentials are not allowed in URL")
    if not parsed.hostname:
        raise ValueError("URL hostname is required")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid URL port") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("URL port out of range")

    host = parsed.hostname
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_disallowed_ip(literal_ip, block_private=block_private_ips):
            raise ValueError("Target IP address is not permitted")
    elif block_private_ips:
        try:
            infos = socket.getaddrinfo(host, port or 443, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise ValueError("Could not resolve target hostname") from exc
        for info in infos:
            addr_text = info[4][0].split("%", 1)[0]
            addr = ipaddress.ip_address(addr_text)
            if _is_disallowed_ip(addr, block_private=True):
                raise ValueError("Resolved target IP address is not permitted")

    return parsed


def _canonical_host(hostname: str | None) -> str:
    return (hostname or "").removeprefix("www.").lower()


def _read_bounded(resp: http.client.HTTPResponse, max_bytes: int) -> bytes:
    content_length = resp.getheader("Content-Length")
    if content_length:
        try:
            declared = int(content_length)
        except ValueError:
            declared = 0
        if declared > max_bytes:
            raise ValueError("Response Content-Length exceeds allowed maximum")

    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = resp.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError("Response body exceeds allowed maximum")
        chunks.append(chunk)
    return b"".join(chunks)


def fetch_bytes(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
    max_bytes: int = DEFAULT_MAX_BYTES,
    allow_http: bool = False,
    block_private_ips: bool = False,
    max_redirects: int = 0,
    allowed_redirect_host: str | None = None,
) -> tuple[int, bytes]:
    """Perform a bounded HTTP/HTTPS request without file:// or unsafe schemes."""
    current_url = url
    req_headers = dict(headers or {})

    for hop in range(max_redirects + 1):
        parsed = validate_url(
            current_url,
            allow_http=allow_http if hop == 0 else False,
            block_private_ips=block_private_ips,
        )
        scheme = parsed.scheme.lower()
        host = parsed.hostname or ""
        port = parsed.port
        target_path = urllib.parse.urlunsplit(
            ("", "", parsed.path or "/", parsed.query, "")
        )

        if scheme == "https":
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                host,
                port=port or 443,
                timeout=timeout,
                context=ssl.create_default_context(),
            )
        else:
            conn = http.client.HTTPConnection(
                host,
                port=port or 80,
                timeout=timeout,
            )

        try:
            conn.request(method, target_path, body=data if hop == 0 else None, headers=req_headers)
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                location = resp.getheader("Location")
                if not location or method != "GET" or hop >= max_redirects:
                    raise HttpError(resp.status, resp.reason, current_url)
                next_url = urllib.parse.urljoin(current_url, location)
                next_parsed = validate_url(
                    next_url,
                    allow_http=False,
                    block_private_ips=block_private_ips,
                )
                expected_host = allowed_redirect_host or _canonical_host(host)
                if _canonical_host(next_parsed.hostname) != expected_host:
                    raise ValueError("Cross-host redirect refused")
                current_url = next_url
                continue

            body = _read_bounded(resp, max_bytes)
            if resp.status >= 400:
                raise HttpError(resp.status, resp.reason, current_url)
            return resp.status, body
        finally:
            conn.close()

    raise ValueError("Too many redirects")


def fetch_json(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
    max_bytes: int = DEFAULT_MAX_BYTES,
    allow_http: bool = False,
    block_private_ips: bool = False,
) -> Any:
    """Perform a bounded HTTP/HTTPS request and decode the JSON response."""
    _, body = fetch_bytes(
        url,
        method=method,
        data=data,
        headers=headers,
        timeout=timeout,
        max_bytes=max_bytes,
        allow_http=allow_http,
        block_private_ips=block_private_ips,
    )
    return json.loads(body.decode("utf-8"))
