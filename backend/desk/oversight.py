from datetime import timedelta

from . import cases, clock, ledger
from .db import Ctx, global_tx


def view(ctx: Ctx) -> dict:
    now = clock.now()
    day, month = now.replace(hour=0, minute=0, second=0, microsecond=0), now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    t = ctx.get("The tenant", "SELECT ai_enabled, daily_cost_cap::float AS daily_cost_cap FROM tenants WHERE id=%s", ctx.tenant_id)
    board = cases.board(ctx)
    live = [k for c in board for k in c["clocks"] if k["state"] in ("running", "overdue")]
    soon = (now + timedelta(hours=12)).isoformat()
    return {
        "open_cases": len(board), "at_risk": sum(1 for k in live if k["state"] == "running" and k["due_at"] <= soon), "overdue": sum(1 for k in live if k["state"] == "overdue"),
        "waiting_approval": ctx.one("SELECT count(*)::int AS n FROM reports WHERE status='pending_approval'")["n"], "waiting_filing": ctx.one("SELECT count(*)::int AS n FROM reports WHERE status='approved' AND stage<>'user_advisory'")["n"],
        "ai": t | {"spent_today": float(ctx.one("SELECT coalesce(sum(cost_usd),0) AS s FROM ai_calls WHERE created_at>=%s", day)["s"]), "spent_month": float(ctx.one("SELECT coalesce(sum(cost_usd),0) AS s FROM ai_calls WHERE created_at>=%s", month)["s"])},
        "steps": ctx.all("""SELECT step, provider, model, count(*)::int AS calls, count(*) FILTER (WHERE outcome<>'ok')::int AS failed, sum(tokens_in)::int AS tokens_in, sum(tokens_out)::int AS tokens_out,
                            sum(cost_usd)::float AS cost_usd, percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)::int AS latency_ms FROM ai_calls GROUP BY 1,2,3 ORDER BY 1"""),
        "cases": ctx.all("""SELECT c.id, c.ref, c.title, count(a.id)::int AS calls, coalesce(sum(a.tokens_in),0)::int AS tokens_in, coalesce(sum(a.tokens_out),0)::int AS tokens_out, coalesce(sum(a.cost_usd),0)::float AS cost_usd,
                            coalesce(sum(a.cost_usd) FILTER (WHERE a.stage<>''),0)::float AS drafting_usd FROM cases c LEFT JOIN ai_calls a ON a.case_id=c.id GROUP BY c.id ORDER BY c.opened_at DESC LIMIT 50"""),
        "deadlines": ctx.one("SELECT count(*) FILTER (WHERE state='met')::int AS met, count(*) FILTER (WHERE state='met_late')::int AS late, count(*) FILTER (WHERE state='overdue')::int AS overdue FROM clocks"),
    }


def health(ctx: Ctx, check_ledger: bool = False) -> None:
    """Counts for the platform operator. No titles, texts or names of people."""
    now = clock.now()
    ctx.actor = "Platform monitor"
    n = ctx.one("""SELECT t.name, t.daily_cost_cap AS cap, (SELECT count(*) FROM cases WHERE status<>'closed') AS cases,
        (SELECT count(*) FROM clocks WHERE state='running' AND due_at <= %s) AS risk, (SELECT count(*) FROM clocks WHERE state='overdue') AS overdue, (SELECT count(*) FROM ai_jobs WHERE status IN ('queued','running')) AS jobs,
        (SELECT count(*) FROM dead_letters) AS dead, (SELECT count(*) FROM ai_calls WHERE created_at > %s) AS calls, (SELECT count(*) FROM ai_calls WHERE created_at > %s AND outcome<>'ok') AS errors,
        (SELECT coalesce(sum(cost_usd),0) FROM ai_calls WHERE created_at >= %s) AS cost FROM tenants t WHERE t.id=%s""",
                now + timedelta(hours=12), now - timedelta(days=1), now - timedelta(days=1), now.replace(hour=0, minute=0, second=0, microsecond=0), ctx.tenant_id)
    ok = ledger.verify(ctx.conn, ctx.tenant_id)["ok"] if check_ledger else None
    alerts = {"deadline": n["risk"] + n["overdue"] > 0 and f"Deadlines overdue: {n['overdue']}. Due within 12 hours: {n['risk']}.",
              "model_errors": n["calls"] >= 5 and n["errors"] / n["calls"] > 0.2 and f"{n['errors']} of {n['calls']} model calls failed in the last day.",
              "queue": n["jobs"] > 20 and f"{n['jobs']} AI jobs are waiting.", "dead_letters": n["dead"] > 0 and f"{n['dead']} jobs could not be finished.",
              "cost_cap": n["cost"] >= n["cap"] and "The daily AI cost cap is reached. Drafting is paused."}
    if check_ledger:
        alerts["ledger"] = not ok and "The ledger does not verify. Treat this as an incident."
    tid = ctx.tenant_id

    def save() -> None:
        with global_tx() as conn:
            conn.execute("""INSERT INTO tenant_health VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant) DO UPDATE SET name=excluded.name, open_cases=excluded.open_cases, clocks_at_risk=excluded.clocks_at_risk,
                clocks_overdue=excluded.clocks_overdue, jobs_waiting=excluded.jobs_waiting, dead_letters=excluded.dead_letters, ai_calls_24h=excluded.ai_calls_24h, ai_errors_24h=excluded.ai_errors_24h, cost_today=excluded.cost_today, cost_cap=excluded.cost_cap,
                ledger_ok=coalesce(excluded.ledger_ok, tenant_health.ledger_ok), ledger_checked_at=coalesce(excluded.ledger_checked_at, tenant_health.ledger_checked_at), updated_at=excluded.updated_at""",
                         (tid, n["name"], n["cases"], n["risk"], n["overdue"], n["jobs"], n["dead"], n["calls"], n["errors"], n["cost"], n["cap"], ok, now if check_ledger else None, now))
            for kind, message in alerts.items():
                if message:
                    conn.execute("INSERT INTO ops_alerts (tenant, kind, message, opened_at) VALUES (%s,%s,%s,%s) ON CONFLICT (tenant, kind) WHERE closed_at IS NULL DO UPDATE SET message=excluded.message", (tid, kind, message, now))
                else:
                    conn.execute("UPDATE ops_alerts SET closed_at=%s WHERE tenant=%s AND kind=%s AND closed_at IS NULL", (now, tid, kind))

    ctx.after_commit.append(save)
