#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -f dist/client/index.html || "${CR_REBUILD_UI:-0}" == 1 ]]; then
    npm ci
    npm run build
fi
exec python3 -B backend/server.py "$@"
