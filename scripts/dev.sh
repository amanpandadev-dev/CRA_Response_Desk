#!/usr/bin/env bash
# Runs the Desk without Docker: a private Postgres, the API on 127.0.0.1:8080 and a worker.
# Usage: scripts/dev.sh [setup|api|worker|reset|run <args>]
set -euo pipefail
cd "$(dirname "$0")/.."
[ -e .env ] || ./scripts/make-env.sh
set -a; . ./.env; set +a
export DESK_DATABASE_URL="postgresql://desk_app:dev-only-app@127.0.0.1:55433/desk"
export DESK_OWNER_DATABASE_URL="postgresql://desk_owner:dev-only-owner@127.0.0.1:55433/desk"
cd backend
case "${1:-setup}" in
  setup) ../scripts/dev-db.sh start; uv run --quiet python -m desk.cli migrate; uv run --quiet python -m desk.cli seed ;;
  reset) # drops only the private development database and fills it again, so the demo deadlines are fresh
    ../scripts/dev-db.sh start
    .venv/bin/python - <<'PY'
import psycopg
with psycopg.connect("postgresql://postgres@127.0.0.1:55433/postgres", autocommit=True) as c:
    c.execute("DROP DATABASE IF EXISTS desk WITH (FORCE)")
    c.execute("CREATE DATABASE desk OWNER desk_owner")
PY
    .venv/bin/python -m desk.cli migrate; .venv/bin/python -m desk.cli seed ;;
  api) ../scripts/dev-db.sh start; exec .venv/bin/python -m uvicorn desk.api.app:app --host 127.0.0.1 --port "${PORT:-8080}" --no-server-header --no-proxy-headers ;;
  worker) exec .venv/bin/python -m procrastinate --app=desk.worker.app worker --concurrency=4 ;;
  run) shift; exec .venv/bin/python "$@" ;;
esac
