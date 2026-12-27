#!/usr/bin/env bash
# A private local Postgres for development and tests, on 127.0.0.1:55433. Docker users can skip this.
set -euo pipefail
cd "$(dirname "$0")/.."
BIN="${PG_BIN:-}"
if [ -z "$BIN" ]; then
  for d in /Library/PostgreSQL/17/bin /opt/homebrew/opt/postgresql@1[5-9]/bin /usr/lib/postgresql/*/bin; do
    [ -x "$d/initdb" ] && BIN="$d" && break
  done
fi
[ -n "$BIN" ] || { echo "No Postgres binaries found. Set PG_BIN, or use docker compose." >&2; exit 1; }
DIR="${DEV_DB_DIR:-$PWD/.devdb}"
case "${1:-start}" in
  start)
    if [ ! -d "$DIR" ]; then
      "$BIN/initdb" -D "$DIR" -U postgres --auth=trust -E UTF8 --locale=C >/dev/null
      echo "unix_socket_directories = ''" >> "$DIR/postgresql.conf"
      echo "listen_addresses = '127.0.0.1'" >> "$DIR/postgresql.conf"
    fi
    "$BIN/pg_ctl" -D "$DIR" status >/dev/null || "$BIN/pg_ctl" -D "$DIR" -o "-p 55433" -l "$DIR/log" -w start >/dev/null
    "$BIN/psql" -h 127.0.0.1 -p 55433 -U postgres -v ON_ERROR_STOP=1 -q -f scripts/roles.sql
    for db in desk desk_test; do
      "$BIN/psql" -h 127.0.0.1 -p 55433 -U postgres -tAc "select 1 from pg_database where datname='$db'" | grep -q 1 \
        || "$BIN/createdb" -h 127.0.0.1 -p 55433 -U postgres -O desk_owner "$db"
    done
    echo "Postgres is up on 127.0.0.1:55433" ;;
  stop) "$BIN/pg_ctl" -D "$DIR" -w stop ;;
esac
