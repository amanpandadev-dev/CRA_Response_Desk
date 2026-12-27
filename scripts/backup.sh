#!/usr/bin/env bash
# Dumps the database, the proof files and the checkpoints into backups/<time>/.
# Usage: PGURL=postgresql://postgres:...@host:port/desk DATA=.data scripts/backup.sh
# Needs a superuser: row-level security is forced, so nobody else can read every organisation.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
PGURL="${PGURL:-postgresql://postgres@127.0.0.1:55433/desk}"; DATA="${DATA:-.data}"; BIN="${PG_BIN:+$PG_BIN/}"
out="backups/$(date -u +%Y%m%dT%H%M%SZ)"; mkdir -p "$out"
"${BIN}pg_dump" --format=custom --file="$out/desk.dump" "$PGURL"
tar -C "$DATA" -czf "$out/data.tar.gz" .
(cd "$out" && shasum -a 256 desk.dump data.tar.gz > SHA256SUMS)
echo "$out"
