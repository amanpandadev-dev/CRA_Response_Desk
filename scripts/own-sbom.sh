#!/usr/bin/env bash
# Writes the Desk's own component lists (CycloneDX) into sbom/, from the lockfiles.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p sbom
(cd backend && uv export --frozen --no-dev --no-emit-project --format cyclonedx1.5 --quiet) > sbom/backend.cdx.json
(cd frontend && npm sbom --omit=dev --sbom-format=cyclonedx --package-lock-only) > sbom/frontend.cdx.json
python3 - <<'PY'
import json
for f in ("backend", "frontend"):
    d = json.load(open(f"sbom/{f}.cdx.json"))
    print(f"sbom/{f}.cdx.json: {d['bomFormat']} {d['specVersion']}, {len(d['components'])} parts")
PY
