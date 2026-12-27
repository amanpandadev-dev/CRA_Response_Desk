#!/bin/sh
# Runs once, when the database volume is new. The app role can never skip row-level security.
set -eu
psql -v ON_ERROR_STOP=1 -v owner_pw="$DESK_OWNER_PASSWORD" -v app_pw="$DESK_APP_PASSWORD" -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<'SQL'
CREATE ROLE desk_owner LOGIN PASSWORD :'owner_pw' NOSUPERUSER NOBYPASSRLS;
CREATE ROLE desk_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
ALTER DATABASE desk OWNER TO desk_owner;
SQL
