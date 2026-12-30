#!/usr/bin/env bash
# Writes .env with fresh random secrets. Refuses to overwrite an existing one.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -e .env ] && { echo ".env already exists, nothing changed." >&2; exit 1; }
rand() { openssl rand -hex 32; }
umask 077
sed -e "s|^DESK_SESSION_SECRET=.*|DESK_SESSION_SECRET=$(rand)|" -e "s|^DESK_CHECKPOINT_KEY=.*|DESK_CHECKPOINT_KEY=$(rand)|" \
    -e "s|^DESK_ENCRYPTION_KEY=.*|DESK_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')|" -e "s|^DESK_OWNER_PASSWORD=.*|DESK_OWNER_PASSWORD=$(rand)|" \
    -e "s|^DESK_APP_PASSWORD=.*|DESK_APP_PASSWORD=$(rand)|" -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$(rand)|" -e "s|^ERP_MOCK_SECRET=.*|ERP_MOCK_SECRET=$(rand)|" .env.example > .env
echo "Wrote .env"
