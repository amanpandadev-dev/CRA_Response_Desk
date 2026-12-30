#!/bin/sh
# The local mock only. A Supabase project already has these roles.
set -eu
psql -v ON_ERROR_STOP=1 -U postgres -d erp -v pw="$POSTGRES_PASSWORD" <<'SQL'
CREATE ROLE anon NOLOGIN;
CREATE ROLE service_role NOLOGIN BYPASSRLS;
CREATE ROLE authenticator LOGIN NOINHERIT PASSWORD :'pw';
GRANT anon, service_role TO authenticator;
GRANT USAGE ON SCHEMA public TO anon, service_role;
SQL
