"""Ticket tools behind one interface. Nothing is sent until an approver has approved that exact ticket."""

import re
from typing import Protocol
from uuid import UUID

import httpx

from .. import clock, security
from ..config import settings
from ..db import Ctx, j, tenant_tx
from ..errors import Conflict, DeskError


class TicketTool(Protocol):
    def create(self, title: str, body: str) -> tuple[str, str | None]: ...


class IntegrationError(Exception):
    pass


class GitHubIssues:
    def __init__(self, repo: str, token: str, transport: httpx.BaseTransport | None = None):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or ""):
            raise IntegrationError("Enter the repository as owner/name.")
        self.repo = repo
        self.http = httpx.Client(base_url=settings().github_api, timeout=15, transport=transport, follow_redirects=False,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "cra-response-desk"})

    def create(self, title: str, body: str) -> tuple[str, str | None]:
        try:
            r = self.http.post(f"/repos/{self.repo}/issues", json={"title": title, "body": body})
        except httpx.HTTPError as e:
            raise IntegrationError("GitHub could not be reached. Try again later.") from e
        if r.status_code == 201:
            d = r.json()
            return f"#{d['number']}", d["html_url"]
        if r.status_code in (403, 429) and r.headers.get("x-ratelimit-remaining") == "0":
            raise IntegrationError("GitHub's request limit is used up. Try again after it resets.")
        raise IntegrationError({401: "GitHub refused the token.", 403: "The token may not create issues here.", 404: "GitHub did not find this repository.", 410: "Issues are switched off in this repository."}.get(r.status_code, f"GitHub answered with status {r.status_code}."))


class ServiceNowSimulated:
    """Stores what a client's incident tool would receive. No network."""

    def __init__(self, ctx: Ctx):
        self.ctx = ctx

    def create(self, title: str, body: str) -> tuple[str, str | None]:
        n = self.ctx.one("SELECT count(*) AS n FROM servicenow_mock")["n"] + 1
        number = f"INC{n:07d}"
        self.ctx.run("INSERT INTO servicenow_mock (number, short_description, description, created_at) VALUES (%s,%s,%s,%s)", number, title[:160], body, clock.now())
        return number, None


transport_for_tests: httpx.BaseTransport | None = None


def tool_for(ctx: Ctx, kind: str) -> TicketTool:
    i = ctx.one("SELECT * FROM integrations WHERE kind=%s AND enabled", kind)
    if not i:
        raise IntegrationError("This integration is not switched on. A tenant admin can set it up.")
    if kind == "servicenow":
        return ServiceNowSimulated(ctx)
    if not i["token_encrypted"]:
        raise IntegrationError("No GitHub token is saved.")
    return GitHubIssues(i["config"].get("repo", ""), security.decrypt(i["token_encrypted"]), transport_for_tests)


def configure(ctx: Ctx, kind: str, enabled: bool, config: dict, token: str | None) -> None:
    if kind not in ("github", "servicenow"):
        raise DeskError("There is no such integration.")
    repo = str(config.get("repo", "")).strip()
    if kind == "github" and enabled and not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise DeskError("Enter the repository as owner/name.")
    ctx.run("""INSERT INTO integrations (kind, config, token_encrypted, enabled, updated_by, updated_at) VALUES (%s,%s,%s,%s,%s,%s)
               ON CONFLICT (tenant_id, kind) DO UPDATE SET config=excluded.config, enabled=excluded.enabled, updated_by=excluded.updated_by, updated_at=excluded.updated_at,
                 token_encrypted=coalesce(excluded.token_encrypted, integrations.token_encrypted)""",
            kind, j({"repo": repo} if repo else {}), security.encrypt(token) if token else None, enabled, ctx.actor_id, clock.now())
    ctx.log("integration.configured", "integration", kind, enabled=enabled, repo=repo or None, token_changed=bool(token))


def request_ticket(ctx: Ctx, case_id: UUID, kind: str, title: str, body: str) -> dict:
    if ctx.get("The case", "SELECT status FROM cases WHERE id=%s FOR UPDATE", case_id)["status"] == "closed":
        raise Conflict("This case is closed.")
    if not title.strip() or not body.strip():
        raise DeskError("A ticket needs a title and a description.")
    if not ctx.one("SELECT 1 FROM integrations WHERE kind=%s AND enabled", kind):
        raise DeskError("This integration is not switched on. A tenant admin can set it up.")
    t = ctx.one("INSERT INTO tickets (case_id, integration, title, body, requested_by, created_at) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *", case_id, kind, title.strip()[:200], body.strip()[:8000], ctx.actor_id, clock.now())
    ctx.log("ticket.requested", "ticket", t["id"], case_id, integration=kind, title=t["title"], body=t["body"])
    return t


def decide_ticket(ctx: Ctx, ticket_id: UUID, approve: bool) -> UUID:
    t = ctx.get("The ticket", "SELECT * FROM tickets WHERE id=%s FOR UPDATE", ticket_id)
    if t["status"] not in ("pending_approval", "failed"):
        raise Conflict("This ticket was already decided.")
    if t["requested_by"] == ctx.actor_id:
        raise DeskError("A second person has to approve what leaves the Desk.")
    ctx.run("UPDATE tickets SET status=%s, approved_by=%s, error=NULL WHERE id=%s", "approved" if approve else "refused", ctx.actor_id, ticket_id)
    ctx.log("ticket.approved" if approve else "ticket.refused", "ticket", ticket_id, t["case_id"], integration=t["integration"])
    if approve:
        tid = ctx.tenant_id
        ctx.after_commit.append(lambda: send(tid, ticket_id))
    return t["case_id"]


def send(tenant_id: UUID, ticket_id: UUID) -> None:
    with tenant_tx(tenant_id) as ctx:
        t = ctx.one("SELECT * FROM tickets WHERE id=%s AND status='approved' FOR UPDATE", ticket_id)
        if not t:
            return
        try:
            ref, url = tool_for(ctx, t["integration"]).create(t["title"], t["body"])
        except IntegrationError as e:
            ctx.run("UPDATE tickets SET status='failed', error=%s WHERE id=%s", str(e), ticket_id)
            ctx.log("ticket.failed", "ticket", ticket_id, t["case_id"], error=str(e))
            return
        ctx.run("UPDATE tickets SET status='sent', external_ref=%s, external_url=%s, sent_at=%s WHERE id=%s", ref, url, clock.now(), ticket_id)
        ctx.log("ticket.sent", "ticket", ticket_id, t["case_id"], integration=t["integration"], reference=ref)
