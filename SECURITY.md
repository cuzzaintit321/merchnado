# Security Policy

## Reporting a Vulnerability

Please report security issues privately and responsibly rather than opening a public GitHub issue.

- Use GitHub Private Vulnerability Reporting on the repository if enabled, or contact the copyright holder directly via [jasonpauledwards.com](https://jasonpauledwards.com/).
- Include reproduction steps, affected component/route, impact assessment, and any suggested remediation.

## Security Model & Controls

MerchNado is designed as a private, operator-controlled creative studio with defense-in-depth protections:

1. **Access Control & Transport Hygiene**
   - When `STUDIO_PASSWORD` is unset, all studio and discovery routes accept requests strictly from loopback (`127.0.0.1`, `::1`).
   - `app.py` refuses to bind non-loopback network interfaces unless `STUDIO_PASSWORD` is configured.
   - HTTP Basic authentication uses constant-time `secrets.compare_digest` verification and enforces sliding-window rate limiting (`429 Too Many Requests`) against brute-force attempts.
   - Session cookies enforce `HttpOnly` and `SameSite=Lax`, and support `Secure` via `MERCHNADO_COOKIE_SECURE=true` behind TLS.

2. **CSRF, Origin, and Browser Hardening**
   - All state-changing `POST`/`PUT`/`PATCH`/`DELETE` requests validate a per-session cryptographic CSRF token (`secrets.compare_digest`) as well as `Origin` / `Referer` header alignment (`Origin: null` is rejected).
   - Responses enforce strict security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, `Cache-Control: no-store` on dynamic routes) and a strict `Content-Security-Policy` without `'unsafe-inline'`.

3. **Outbound Request & SSRF Protections (`net.py`)**
   - All outbound HTTP/HTTPS integrations use `net.py` built on `http.client` with TLS certificate verification (`ssl.create_default_context()`), eliminating `file://`, `ftp://`, and custom URL schemes.
   - Embedded URL credentials, control characters, oversized URLs, and link-local/metadata IP ranges (e.g., `169.254.169.254`) are rejected, and redirects are strictly bounded to same-host `https://` targets.

4. **Upload, Image, Archive, and Database Safety**
   - Uploaded artwork is restricted to `PNG`, `JPEG`, and `WEBP` formats (`Image.MAX_IMAGE_PIXELS = 40_000_000`), verified for positive dimensions, and re-encoded to clean RGBA PNG files.
   - Design IDs are validated as 32-character hexadecimal UUIDs with explicit path containment checks (`is_relative_to`) on serving, cleanup, and ZIP archive export.
   - SQLite connections run in WAL mode with `busy_timeout=5000`, `foreign_keys=ON`, guaranteed connection closure, and escaped `LIKE` queries (`ESCAPE '\'`).

5. **Container Hardening**
   - Production Docker builds run as unprivileged UID/GID `10001`, drop all Linux capabilities (`cap_drop: [ALL]`), enforce `no-new-privileges`, mount the root filesystem `read_only`, and bind port `8085` to `127.0.0.1` by default.

## Known Upstream Dependency Advisories

- **`CVE-2026-137940` (`GHSA-rr9w-vmjp-9cg9`) in Pillow 13.0.0**: Upstream Pillow 13.0.0 (latest available release) has a pending fix for `ImageMath` signed-integer divide/modulo overflow on crafted mode-`I` TIFF files. MerchNado does not use `PIL.ImageMath` anywhere and restricts untrusted `Image.open` inputs to `formats=("PNG", "JPEG", "WEBP")`, blocking TIFF decoding. Dependencies will be bumped as soon as a patched Pillow release is published.
