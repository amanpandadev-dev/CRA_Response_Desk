"""One-shot migration job. The only code that connects as the owner role."""

from pathlib import Path

import psycopg
from procrastinate import SyncPsycopgConnector
from procrastinate.schema import SchemaManager

from .config import settings

HERE = Path(__file__).resolve().parents[1] / "migrations"


def migrate(url: str | None = None) -> list[str]:
    done = []
    with psycopg.connect(url or settings().owner_database_url, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(7201)")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
        have = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for f in sorted(HERE.glob("*.sql")):
            if f.name not in have:
                with conn.transaction():
                    conn.execute(f.read_text())  # type: ignore[arg-type]
                    conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (f.name,))
                done.append(f.name)
        if not conn.execute("SELECT to_regclass('procrastinate_jobs')").fetchone()[0]:
            with conn.transaction():
                conn.execute(SchemaManager(SyncPsycopgConnector()).get_schema())  # type: ignore[arg-type]
            done.append("procrastinate")
        for t in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE 'procrastinate%'").fetchall():
            conn.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {t[0]} TO desk_app")
        conn.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO desk_app")
        role = conn.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname='desk_app'").fetchone()
        if any(role):
            raise SystemExit("desk_app must be neither superuser nor allowed to bypass row-level security.")
    return done
