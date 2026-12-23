#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-app.txt
.venv/bin/python -m unittest discover -s . -p "test_*.py" -v
echo "MerchNado: http://127.0.0.1:8085"
exec .venv/bin/python app.py
