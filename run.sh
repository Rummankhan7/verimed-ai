#!/usr/bin/env bash
cd "$(dirname "$0")"
[ -f .venv/bin/activate ] && source .venv/bin/activate
exec python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
