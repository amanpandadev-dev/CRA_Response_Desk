#!/usr/bin/env bash
# Everything CI checks that needs no container. Slow parts run side by side.
set -uo pipefail
cd "$(dirname "$0")/.."
./scripts/dev-db.sh start
log="$(mktemp -d)"; fail=0; pids=(); names=()
job() { names+=("$1"); shift; "$@" >"$log/${#names[@]}" 2>&1 & pids+=($!); }
job "backend lint" bash -c 'cd backend && .venv/bin/ruff check .'
job "backend tests" bash -c 'cd backend && .venv/bin/python -m pytest -q -n 3 --dist loadfile'
job "web lint, tests and build" bash -c 'cd frontend && npm run -s lint && npm run -s test && npm run -s build'
job "own component list" ./scripts/own-sbom.sh
job "licences" backend/.venv/bin/python scripts/check-licences.py
for i in "${!pids[@]}"; do
  if wait "${pids[$i]}"; then echo "ok      ${names[$i]}"; else echo "FAILED  ${names[$i]}"; tail -25 "$log/$((i + 1))"; fail=1; fi
done
exit $fail
