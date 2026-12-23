# Contributing to MerchNado

Thank you for helping improve MerchNado. Note that this repository is proprietary software (see [LICENSE](LICENSE)); external contributions are subject to repository ownership and licensing terms.

## Development Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-app.txt
pip install ruff bandit pip-audit
```

## Verification Checklist

Run the full quality, security, and test suite before opening a pull request:

```bash
# 1. Unit, integration, and security regression tests
python -m unittest discover -s . -p "test_*.py" -v

# 2. Bytecode compilation and CLI smoke checks
python -m py_compile app.py net.py discovery.py research.py automation.py social.py
python research.py research/observations.csv
python social.py --help

# 3. Linting and static security analysis
ruff check .
bandit -r . -x ./.git

# 4. Dependency vulnerability audit
pip-audit -r requirements-app.txt --ignore-vuln CVE-2026-137940

# 5. Container & Compose validation (when Docker is available)
STUDIO_PASSWORD=ci-check SESSION_SECRET=0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef docker compose config -q
docker build -t merchnado:dev .
```

## Engineering & Security Standards

- **No `#nosec` or rule suppressions**: Fix unsafe patterns cleanly (for example, use `net.py` instead of `urllib.request.urlopen`).
- **No secrets in commits**: Keep API keys, passwords, `.env`, and `data/` excluded via `.gitignore`.
- **Respect marketplace & platform rules**: Never add background crawling, scraping, or CAPTCHA/bot-challenge bypass mechanisms.
- **Maintain backwards compatibility**: Keep existing routes, CLI flags, `LICENSE`, accessibility labels, and `studio.html` offline functionality intact.
- **Commit conventions**: Write clear, descriptive commit messages and ensure all tests pass cleanly after your final edit.
