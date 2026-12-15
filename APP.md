# Local studio
Run `python3 -m venv .venv`, `source .venv/bin/activate`, `pip install -r requirements-app.txt`, then `python app.py`. Open http://127.0.0.1:8085. SQLite and artwork persist in data/. Back up separately. Local single-user only; no authentication, do not expose publicly. Import generated workflow artifacts manually. Social publishing is deferred.

### Access control

Without STUDIO_PASSWORD the studio accepts only direct loopback clients. Before configuring a proxy, set a unique strong STUDIO_PASSWORD and a persistent random SESSION_SECRET. Sign in as admin over HTTPS. The studio is a single shared workspace. A local reverse proxy can make remote requests appear local.
