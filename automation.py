"""Automated artwork generation workflow script for MerchNado GitHub Actions."""

from __future__ import annotations

import base64
import datetime
import hashlib
import io
import json
import os
import pathlib
import re
from typing import Any

from PIL import Image

import net

ROOT = pathlib.Path(__file__).resolve().parent
Image.MAX_IMAGE_PIXELS = 40_000_000
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_DEFAULT_BRIEF = (
    "Original coastal wildlife apparel, no existing brands, characters or slogans. "
    "Invent a distinctive composition, transparent background."
)


def request(
    url: str,
    data: bytes | None = None,
    token: str | None = None,
    content_type: str = "application/json",
) -> Any:
    """Execute a bounded HTTPS JSON request."""
    headers = {"User-Agent": "MerchNado/0.1", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = content_type
    method = "POST" if data is not None else "GET"
    return net.fetch_json(
        url,
        method=method,
        data=data,
        headers=headers,
        timeout=180,
        max_bytes=32_000_000,
    )


def api(path: str, payload: dict[str, Any] | None = None) -> Any:
    """Call the GitHub REST API for the current repository."""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not _REPO_RE.fullmatch(repo):
        raise ValueError("Invalid GITHUB_REPOSITORY format")
    token = os.environ.get("GH_TOKEN", "")
    if not token:
        raise ValueError("GH_TOKEN environment variable is required")
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    return request(f"https://api.github.com/repos/{repo}{path}", body, token)


def generate() -> None:
    """Generate transparent print artwork, export a 5000x5500 PNG, and open a review issue."""
    brief = (os.environ.get("DESIGN_BRIEF") or _DEFAULT_BRIEF).strip()[:2000]
    if not brief:
        brief = _DEFAULT_BRIEF
    key = os.environ.get("OPENAI_API_KEY", "")
    if not key:
        raise ValueError("OPENAI_API_KEY environment variable is required")

    raw_run_id = os.environ.get("GITHUB_RUN_ID", "manual")
    run_id = re.sub(r"[^A-Za-z0-9_-]", "", raw_run_id)[:64] or "manual"
    payload = json.dumps(
        {
            "model": os.environ.get("IMAGE_MODEL", "gpt-image-1"),
            "prompt": brief,
            "size": "1024x1536",
            "background": "transparent",
            "n": 1,
        }
    ).encode("utf-8")
    result = request("https://api.openai.com/v1/images/generations", payload, key)

    try:
        b64_payload = result["data"][0]["b64_json"]
        image_bytes = base64.b64decode(b64_payload, validate=True)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError("Invalid image payload returned by image API") from exc

    with Image.open(io.BytesIO(image_bytes), formats=("PNG",)) as raw_im:
        im = raw_im.convert("RGBA")
        lo, hi = im.getchannel("A").getextrema()
        if lo == 255 or hi == 0:
            raise ValueError("Invalid transparency")
        im.thumbnail((5000, 5500), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (5000, 5500))
        canvas.alpha_composite(im, ((5000 - im.width) // 2, (5500 - im.height) // 2))

    folder = ROOT / "output"
    folder.mkdir(exist_ok=True)
    design_path = folder / "design.png"
    canvas.save(design_path, format="PNG")
    digest = hashlib.sha256(design_path.read_bytes()).hexdigest()
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "brief": brief,
                "sha256": digest,
                "status": "pending",
                "created": datetime.datetime.now(datetime.UTC).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    api(
        "/issues",
        {
            "title": f"Review design {digest[:12]}",
            "body": (
                f"Review the private workflow artifact for run {run_id}. "
                "No publishing is authorized by this issue.\n\n"
                f"SHA256: {digest}\n\nBrief: {brief}"
            ),
        },
    )


if __name__ == "__main__":
    generate()
