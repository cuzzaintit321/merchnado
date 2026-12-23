"""Bluesky publishing adapter. Explicit approval and dry run by default."""

from __future__ import annotations

import argparse
import datetime
import io
import json
import os
import pathlib
import re
from typing import Any

from PIL import Image

import net

Image.MAX_IMAGE_PIXELS = 40_000_000
_XRPC_ENDPOINT_RE = re.compile(r"^[a-zA-Z0-9._-]+$")


def call(
    path: str,
    payload: bytes | dict[str, Any],
    token: str | None = None,
    mime: str = "application/json",
) -> Any:
    """Call a Bluesky ATProto XRPC endpoint over HTTPS."""
    if not _XRPC_ENDPOINT_RE.fullmatch(path):
        raise ValueError("Invalid XRPC endpoint path")
    headers = {"Content-Type": mime}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    return net.fetch_json(
        f"https://bsky.social/xrpc/{path}",
        method="POST",
        data=data,
        headers=headers,
        timeout=60,
        max_bytes=2_000_000,
    )


def prepare_preview(image_path: str | pathlib.Path, caption: str) -> bytes:
    """Validate caption and render a <= 1 MB JPEG preview on a neutral dark backing."""
    if not caption or not caption.strip():
        raise ValueError("Caption is required")
    if len(caption) > 300:
        raise ValueError("Caption exceeds 300 characters")

    target = pathlib.Path(image_path)
    if not target.is_file():
        raise FileNotFoundError(f"Image file not found: {target}")

    with Image.open(target, formats=("PNG", "JPEG", "WEBP")) as raw_im:
        im = raw_im.convert("RGBA")
        im.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
        bg = Image.new("RGB", im.size, "#202020")
        bg.paste(im, mask=im.getchannel("A"))

    out = io.BytesIO()
    bg.save(out, format="JPEG", quality=85)
    preview = out.getvalue()
    if len(preview) > 1_000_000:
        raise ValueError("Preview exceeds 1 MB")
    return preview


def main() -> None:
    """CLI entry point for preview validation and optional Bluesky publishing."""
    parser = argparse.ArgumentParser(
        description="MerchNado Bluesky publishing adapter (dry-run by default)."
    )
    parser.add_argument("--image", required=True, help="Path to artwork PNG/JPEG/WEBP")
    parser.add_argument("--caption", required=True, help="Post caption (max 300 chars)")
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Send a real post after validation (omit for dry run)",
    )
    args = parser.parse_args()

    preview = prepare_preview(args.image, args.caption)
    if not args.publish:
        print("Dry run: preview validated; no post sent")
        return

    handle = os.environ.get("BSKY_HANDLE", "").strip()
    app_password = os.environ.get("BSKY_APP_PASSWORD", "").strip()
    if not handle or not app_password:
        raise ValueError("BSKY_HANDLE and BSKY_APP_PASSWORD are required with --publish")

    session = call(
        "com.atproto.server.createSession",
        {"identifier": handle, "password": app_password},
    )
    token = session["accessJwt"]
    blob = call("com.atproto.repo.uploadBlob", preview, token, "image/jpeg")["blob"]
    result = call(
        "com.atproto.repo.createRecord",
        {
            "repo": session["did"],
            "collection": "app.bsky.feed.post",
            "record": {
                "$type": "app.bsky.feed.post",
                "text": args.caption,
                "createdAt": datetime.datetime.now(datetime.UTC).isoformat(),
                "embed": {
                    "$type": "app.bsky.embed.images",
                    "images": [
                        {"image": blob, "alt": "MerchNado apparel artwork preview"}
                    ],
                },
            },
        },
        token,
    )
    print(result["uri"])


if __name__ == "__main__":
    main()
