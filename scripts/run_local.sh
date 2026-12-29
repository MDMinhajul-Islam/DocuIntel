#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -f frontend/dist/index.html ]]; then
  echo "Build the frontend first: cd frontend && npm ci && npm run build"
  exit 1
fi
export DOCUINTEL_TOKEN="${DOCUINTEL_TOKEN:-local-demo-change-me}"
export DOCUINTEL_DATA="${DOCUINTEL_DATA:-$PWD/data}"
python -m app.worker &
WORKER=$!
trap 'kill "$WORKER" 2>/dev/null || true' EXIT
echo "DocuIntel is listening on http://127.0.0.1:8000"
echo "Use the token configured in DOCUINTEL_TOKEN; default is a local-only demo credential."
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
