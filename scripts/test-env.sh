#!/usr/bin/env bash
# A throwaway copy of the Desk for one tester: its own database, files, API and worker. The demo on 8080 is not touched.
# Usage: scripts/test-env.sh <1-9> up|down|url|log|verify|stop-worker|start-worker|sql [broken-ai]
#   up          empties copy N, fills it with the demo data and starts it on http://localhost:809N
#   stop-worker, start-worker   for tests of a crash: work in progress is cut off, then taken up again
#   sql 'text'  runs SQL on copy N as database superuser, for tests that attack the ledger; sql-app as the app's own role
#   broken-ai   after "up": the AI provider is switched on but cannot be reached (nothing leaves this machine)
set -euo pipefail
cd "$(dirname "$0")/.."
N="${1:?which copy, 1 to 9}"; [[ "$N" =~ ^[1-9]$ ]] || { echo "Use a number from 1 to 9." >&2; exit 1; }
DB="desk_try_$N"; PORT="809$N"; DIR="$PWD/.data/try-$N"
set -a; . ./.env
DESK_DATABASE_URL="postgresql://desk_app:dev-only-app@127.0.0.1:55433/$DB"
DESK_OWNER_DATABASE_URL="postgresql://desk_owner:dev-only-owner@127.0.0.1:55433/$DB"
DESK_DATA_DIR="$DIR/files"; DESK_CHECKPOINT_DIR="$DIR/checkpoints"; DESK_POOL_SIZE=4; DESK_DEMO_MODE=true; DESK_COOKIE_SECURE=false; DESK_AI_PROVIDER=offline
set +a
PY="$PWD/backend/.venv/bin/python"
stop() { for p in api worker; do if [ -f "$DIR/$p.pid" ]; then kill "$(cat "$DIR/$p.pid")" 2>/dev/null || true; rm -f "$DIR/$p.pid"; fi; done; }
worker() { cd "$PWD/backend" 2>/dev/null || true; nohup "$PY" -m procrastinate --app=desk.worker.app worker --concurrency=4 >>"$DIR/worker.log" 2>&1 & echo $! >"$DIR/worker.pid"; }
database() { "$PY" - "$1" "$DB" <<'P'
import sys, psycopg
with psycopg.connect("postgresql://postgres@127.0.0.1:55433/postgres", autocommit=True) as c:
    c.execute(f"DROP DATABASE IF EXISTS {sys.argv[2]} WITH (FORCE)")
    if sys.argv[1] == "new": c.execute(f"CREATE DATABASE {sys.argv[2]} OWNER desk_owner")
P
}
case "${2:?up, down, url, log or verify}" in
  up)
    stop; rm -rf "$DIR"; mkdir -p "$DIR"; ./scripts/dev-db.sh start >/dev/null; database new
    cd backend; "$PY" -m desk.cli migrate >"$DIR/setup.log" 2>&1; "$PY" -m desk.cli seed >>"$DIR/setup.log" 2>&1
    if [ "${3:-}" = broken-ai ]; then export DESK_AI_PROVIDER=anthropic ANTHROPIC_API_KEY=not-a-real-key ANTHROPIC_BASE_URL=http://127.0.0.1:9; fi
    nohup "$PY" -m uvicorn desk.api.app:app --host 127.0.0.1 --port "$PORT" --no-server-header --no-proxy-headers >"$DIR/api.log" 2>&1 & echo $! >"$DIR/api.pid"
    worker
    for _ in $(seq 40); do curl -sf "http://localhost:$PORT/api/config" >/dev/null && { echo "Copy $N is up: http://localhost:$PORT"; exit 0; }; sleep .25; done
    echo "Copy $N did not start. See $DIR/api.log" >&2; exit 1 ;;
  down) stop; database gone; rm -rf "$DIR"; echo "Copy $N is gone." ;;
  url) echo "http://localhost:$PORT" ;;
  log) tail -n 60 "$DIR/api.log" "$DIR/worker.log" ;;
  stop-worker) kill -9 "$(cat "$DIR/worker.pid")"; rm "$DIR/worker.pid"; echo "Worker of copy $N stopped." ;;
  start-worker) if [ -f "$DIR/worker.pid" ]; then echo "It is already running."; else worker; echo "Worker of copy $N started."; fi ;;
  sql|sql-app) who=postgres; [ "$2" = sql-app ] && who=desk_app:dev-only-app
    "$PY" - "postgresql://$who@127.0.0.1:55433/$DB" "$3" <<'P'
import sys, psycopg
with psycopg.connect(sys.argv[1], autocommit=True) as c:
    try: r = c.execute(sys.argv[2])
    except psycopg.Error as e: sys.exit(f"Refused by the database: {e}")
    print(r.statusmessage, *(r.fetchall() if r.description else []), sep="\n")
P
    ;;
  verify) cd backend; exec "$PY" -m desk.cli verify ;;
esac
