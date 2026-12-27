-- Two roles: one owns the schema and runs migrations, the other runs the app and can never skip row-level security.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='desk_owner') THEN
    CREATE ROLE desk_owner LOGIN PASSWORD 'dev-only-owner' NOSUPERUSER NOBYPASSRLS; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='desk_app') THEN
    CREATE ROLE desk_app LOGIN PASSWORD 'dev-only-app' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE; END IF;
END $$;
