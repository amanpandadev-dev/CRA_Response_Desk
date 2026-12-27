#!/usr/bin/env bash
# Runs a command. If it fails, its last lines also appear on the summary page of the run, not only in the log.
set -uo pipefail
out="$(mktemp)"; "$@" 2>&1 | tee "$out"; code="${PIPESTATUS[0]}"
[ "$code" = 0 ] || echo "::error::$(tail -n "${LINES_SHOWN:-45}" "$out" | sed $'s/\x1b\\[[0-9;]*m//g; s/%/%25/g' | awk '{printf "%s%%0A", $0}')"
exit "$code"
