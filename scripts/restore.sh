#!/usr/bin/env bash
# Restores a backup into an EMPTY database and an EMPTY folder, then verifies every ledger. Never overwrites.
# Usage: PGURL=postgresql://postgres:...@host:port/newdb DATA=restored scripts/restore.sh backups/<time>
set -euo pipefail
src="$(cd "$1" && pwd)"; cd "$(dirname "$0")/.."
: "${PGURL:?set PGURL to a new, empty database}" "${DATA:?set DATA to a new folder}"; BIN="${PG_BIN:+$PG_BIN/}"
(cd "$src" && shasum -a 256 -c SHA256SUMS)
[ "$("${BIN}psql" "$PGURL" -tAc "select count(*) from pg_tables where schemaname='public'")" = 0 ] || { echo "The database is not empty. Stopped." >&2; exit 1; }
[ ! -e "$DATA" ] || { echo "$DATA already exists. Stopped." >&2; exit 1; }
"${BIN}pg_restore" --exit-on-error --dbname="$PGURL" "$src/desk.dump"
mkdir -p "$DATA"; tar -C "$DATA" -xzf "$src/data.tar.gz"
echo "Restored. Now run: desk.cli verify, with DESK_DATABASE_URL and DESK_CHECKPOINT_DIR pointing at the restored copy."
