"""A real Postgres with the real roles. Each test worker gets its own database, so the groups run side by side."""

import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

WORKER = os.environ.get("PYTEST_XDIST_WORKER", "main")
HOST = os.environ.get("DESK_TEST_HOST", "127.0.0.1:55433")
ADMIN = os.environ.get("DESK_TEST_ADMIN_URL", f"postgresql://postgres@{HOST}/postgres")
DB = f"desk_test_{WORKER}"
OWNER_URL = f"postgresql://desk_owner:dev-only-owner@{HOST}/{DB}"
TMP = Path(tempfile.mkdtemp(prefix="desk-test-"))
os.environ |= {
    "DESK_DATABASE_URL": f"postgresql://desk_app:dev-only-app@{HOST}/{DB}", "DESK_OWNER_DATABASE_URL": OWNER_URL,
    "DESK_SESSION_SECRET": "test-session-secret-" + "x" * 32, "DESK_CHECKPOINT_KEY": "test-checkpoint-key-" + "x" * 32,
    "DESK_ENCRYPTION_KEY": "dGVzdC1vbmx5LWtleS10ZXN0LW9ubHkta2V5LTEyMzQ=", "DESK_DATA_DIR": str(TMP / "files"), "DESK_CHECKPOINT_DIR": str(TMP / "checkpoints"),
    "DESK_COOKIE_SECURE": "false", "DESK_DEMO_MODE": "true", "DESK_JOBS_INLINE": "true", "DESK_AI_PROVIDER": "offline", "DESK_RATE_LIMIT_PER_MINUTE": "100000",
}

from desk import cases, clock, clocks, reports, security, seed, storage  # noqa: E402
from desk.ai import providers  # noqa: E402
from desk.config import settings  # noqa: E402
from desk.db import close_pool, tenant_tx  # noqa: E402
from desk.integrations import feeds  # noqa: E402
from desk.migrate import migrate  # noqa: E402

T0 = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)  # a Monday
ROLES = {"analyst": ["backup_analyst"], "approver": ["representative", "backup_approver", "manager"], "tenant_admin": [], "auditor": []}
PASSWORD = "Test-Password-2026"  # noqa: S105
HASH = None


@pytest.fixture(scope="session", autouse=True)
def database():
    global HASH
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {DB} OWNER desk_owner")
    migrate(OWNER_URL)
    feeds.load_snapshot()
    HASH = security.hash_password(PASSWORD)
    yield
    close_pool()
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")


@pytest.fixture(autouse=True)
def offline():
    providers.use(None)
    settings().jobs_inline = True
    yield
    providers.use(None)
    with psycopg.connect(OWNER_URL, autocommit=True) as c:
        c.execute("DELETE FROM ai_breaker")


class Desk:
    """One manufacturer with one person per role, and shortcuts that act as them."""

    n = 0

    def __init__(self, products: bool = True):
        Desk.n += 1
        self.slug = f"t{Desk.n}-{WORKER}"
        self.id = seed.create_tenant(OWNER_URL, self.slug, f"Tenant {self.slug}", "manufacturer", "Europe/Berlin", "Tenant GmbH", "Street 1, Kassel, Germany", "a@b.example", "DE", None)
        self.users = {}
        with tenant_tx(self.id) as ctx:
            for role, duties in ROLES.items():
                self.users[role] = ctx.one("INSERT INTO users (email, name, role, duties, password_hash) VALUES (%s,%s,%s,%s,%s) RETURNING *", f"{role}@{self.slug}.example", role.replace("_", " ").title(), role, duties, HASH)
            self.users["approver2"] = ctx.one("INSERT INTO users (email, name, role, duties, password_hash) VALUES (%s,'Second Approver','approver','{}',%s) RETURNING *", f"approver2@{self.slug}.example", HASH)
        if products:
            self.products()

    def products(self):
        import json

        from desk import registry

        with tenant_tx(self.id) as ctx:
            for code, name, cat, versions in seed.PRODUCTS["acme"]:
                p = registry.add_product(ctx, code, name, cat)
                for v in versions:
                    pv = registry.add_version(ctx, p["id"], v)
                    for f in (settings().synthetic_dir / "sboms").glob(f"{code}-{v}.*.json"):
                        registry.load_sbom(ctx, pv["id"], f.name, f.read_bytes())
            registry.import_installed(ctx, "erp-simulated", json.loads((settings().synthetic_dir / "erp" / "acme.json").read_text())["rows"])

    def as_(self, who: str, fn):
        u = self.users[who]
        with tenant_tx(self.id, actor=u["name"], actor_id=u["id"], role=u["role"], duties=tuple(u["duties"])) as ctx:
            return fn(ctx)

    def rows(self, sql: str, *args):
        with tenant_tx(self.id) as ctx:
            return ctx.all(sql, *args)

    def case(self, confirm: bool = True, aware: bool = True):
        """Log4Shell on the RX-100, up to the running clocks."""
        cid = self.as_("analyst", lambda c: cases.open_case(c, "Log4Shell on RX-100", "CVE-2021-44228"))["id"]
        if confirm:
            self.as_("analyst", lambda c: seed.confirm_all(c, cid))
            self.as_("analyst", lambda c: cases.classify(c, cid, "vulnerability", True, ""))
        if aware:
            self.as_("analyst", lambda c: clocks.set_awareness(c, cid, clock.now(), "A customer log shows the attack."))
        return cid

    def bundle(self, cid):
        with tenant_tx(self.id) as ctx:
            return cases.bundle(ctx, cid)

    def report(self, cid, stage="early_warning"):
        return [r for r in self.bundle(cid)["report_list"] if r["stage"] == stage][-1]

    def pending(self, cid, stage="early_warning"):
        self.as_("analyst", lambda c: reports.start(c, cid, stage))
        r = self.report(cid, stage)
        self.as_("analyst", lambda c: reports.submit(c, r["id"]))
        return self.report(cid, stage)

    def approved(self, cid, stage="early_warning"):
        r = self.pending(cid, stage)
        self.as_("approver", lambda c: reports.approve(c, r["id"], r["content_hash"]))
        return self.report(cid, stage)

    def filed(self, cid, stage="early_warning"):
        r = self.approved(cid, stage)
        if not self.bundle(cid)["csirt_country"]:
            self.as_("analyst", lambda c: cases.confirm_csirt(c, cid, "DE", ""))
        self.as_("approver", lambda c: reports.file(c, r["id"], f"SRP-{stage}", clock.now(), storage.save_proof(c, "receipt.png", seed.PNG), r["content_hash"]))
        return self.report(cid, stage)


@pytest.fixture
def desk():
    return Desk()


@pytest.fixture
def at_t0():
    with clock.at(T0):
        yield T0


class Rewriter:
    """The offline rules, but a field with an approver's comment gets its sentences in a new order, so the wording really changes."""

    name, turn = "fake", 0

    def send(self, **k):
        import json

        reply = providers.OfflineProvider().send(**k)
        if k["step"] == "draft":
            noted = {f["key"] for f in k["data"]["fields"] if "approver_comment" in f}
            out = json.loads(reply.content[0]["text"])
            self.turn += 1
            for f in out["fields"]:
                if f["key"] in noted:
                    parts = f["value"].rstrip(".").split(". ")
                    n = self.turn % len(parts)
                    f["value"] = ". ".join(parts[n:] + parts[:n]) + "."
            reply.content[0]["text"] = json.dumps(out)
        return reply


class FakeProvider:
    """Answers with whatever the test hands it: a dict to return as JSON, raw text, or an exception to raise."""

    name = "fake"

    def __init__(self, *answers, tokens=(1000, 200), model="claude-opus-5-6"):
        self.answers, self.tokens, self.model, self.sent = list(answers), tokens, model, []

    def send(self, **k):
        import json

        self.sent.append(k)
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        a = a(k) if callable(a) and not isinstance(a, type) else a
        if isinstance(a, Exception):
            raise a
        blocks = a if isinstance(a, list) else [{"type": "text", "text": a if isinstance(a, str) else json.dumps(a)}]
        return providers.Reply(content=blocks, model=self.model, stop="tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn", tokens_in=self.tokens[0], tokens_out=self.tokens[1])
