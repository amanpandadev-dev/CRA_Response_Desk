"""Companies, their admins, and new passwords. Nobody here ever chooses or sees another person's password: a link lets
that person choose it, once. The product admin is a visitor in a company, so each step is written to that company's ledger."""

import re
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import available_timezones

import psycopg

from . import clock, clocks, policy, security
from .db import Ctx, global_tx, tenant_tx, visiting
from .errors import DeskError, NotFound

LINK_HOURS = 72
ASK_AGAIN = timedelta(hours=1)
PLATFORM_ROLES = (policy.PRODUCT_ADMIN, policy.OPERATOR)


def check(slug: str, name: str, email: str, tz: str) -> tuple[str, str, str]:
    slug, name, email = slug.strip().lower(), name.strip(), email.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,38}", slug):
        raise DeskError("Use 2 to 39 small letters, digits or hyphens for the short name.")
    if len(name) < 2:
        raise DeskError("Give the organisation a name.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
        raise DeskError("That is not an email address.")
    if tz not in available_timezones():
        raise DeskError("That time zone does not exist.")
    return slug, name, email


def tenants(ctx: Ctx, kind: str) -> list[UUID]:
    return [x["id"] for x in ctx.all("SELECT all_tenant_ids(%s) AS id", kind)]


@contextmanager
def inside(ctx: Ctx, company: UUID):
    """The product admin, acting in one company. Only the functions in this file do this."""
    policy.require(ctx.role, "company.manage")
    if company not in tenants(ctx, "manufacturer"):
        raise NotFound("The company")
    with visiting(ctx, company, actor=f"{ctx.actor} (product admin)", actor_id=ctx.actor_id, role=ctx.role) as t:
        yield t


# ---------------------------------------------------------------- the product admin
def overview(ctx: Ctx, email: str) -> list[dict]:
    """Names of companies and of their admins. No other people, no counts and no case content."""
    out = []
    for tid in tenants(ctx, "manufacturer"):
        with visiting(ctx, tid) as t:
            c = t.get("The company", "SELECT id, name, slug, timezone, created_at FROM tenants WHERE id=%s", tid)
            c["admins"] = t.all("SELECT id, name, email, disabled, awaiting_password, reset_asked_at FROM users WHERE role='tenant_admin' ORDER BY disabled, name")
            c["grant"] = t.one("SELECT id, reason, expires_at FROM support_grants WHERE operator_email=%s AND revoked_at IS NULL AND expires_at > %s ORDER BY expires_at DESC LIMIT 1", email, clock.now())
            out.append(c)
    return sorted(out, key=lambda c: c["name"].lower())


def create(ctx: Ctx, slug: str, name: str, tz: str, person: str, email: str) -> dict:
    policy.require(ctx.role, "company.manage")
    slug, name, email = check(slug, name, email, tz)
    try:
        cid = ctx.one("SELECT create_company(%s,%s,%s) AS id", slug, name, tz)["id"]
    except psycopg.errors.UniqueViolation as e:
        raise DeskError("An organisation with this short name already exists.") from e
    ctx.log("company.created", "tenant", cid, slug=slug, name=name)
    with inside(ctx, cid) as t:
        t.log("company.created", "tenant", cid, slug=slug, name=name)
        uid = add_person(t, email, person, policy.ADMIN)
        return {"id": cid, "slug": slug} | link(t, uid)


def add_admin(ctx: Ctx, company: UUID, person: str, email: str) -> dict:
    with inside(ctx, company) as t:
        uid = add_person(t, email.strip().lower(), person, policy.ADMIN)
        warn(t, uid, f"{t.actor} added {person.strip()} as an admin of your organisation. If nobody asked for this, remove that access under Settings.")
        out = link(t, uid)
    ctx.log("company.admin_added", "tenant", company, user=uid)
    return out


def admin_link(ctx: Ctx, company: UUID, uid: UUID) -> dict:
    with inside(ctx, company) as t:
        u = t.get("An admin of this company", "SELECT name FROM users WHERE id=%s AND role='tenant_admin'", uid)
        warn(t, uid, f"{t.actor} made a new password link for {u['name']}, an admin of your organisation. If nobody asked for this, remove that access under Settings.")
        out = link(t, uid)
    ctx.log("company.password_link", "tenant", company, user=uid)
    return out


def warn(t: Ctx, uid: UUID, message: str) -> None:
    """Whoever holds a link can become that admin, so the people who would notice are told."""
    people = t.all("SELECT id FROM users WHERE role IN ('tenant_admin','approver','auditor') AND NOT disabled AND id<>%s", uid)
    clocks.notify(t, [p["id"] for p in people], None, "access", message, f"access:{uid}:{secrets.token_hex(6)}")


# ---------------------------------------------------------------- people and links, inside one organisation
def add_person(ctx: Ctx, email: str, name: str, role: str, duties: list[str] | None = None, password: str | None = None) -> UUID:
    """Without a password, the person chooses one with a link."""
    if len(name.strip()) < 2:
        raise DeskError("Give the person a name.")
    if password is not None and (why := security.password_problem(password)):
        raise DeskError(why)
    u = ctx.one("INSERT INTO users (email, name, role, duties, password_hash, awaiting_password) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id",
                email, name.strip(), role, duties or [], security.hash_password(password or secrets.token_hex(32)), password is None)
    if not u:
        raise DeskError("Someone with this email already exists.")
    ctx.log("user.added", "user", u["id"], email=email, role=role, duties=duties or [])
    return u["id"]


def link(ctx: Ctx, uid: UUID) -> dict:
    """A new link ends the ones before it. The old password works until the link is used."""
    u = ctx.get("The person", "SELECT * FROM users WHERE id=%s FOR UPDATE", uid)
    if u["disabled"]:
        raise DeskError("This person’s access was removed. Restore it first.")
    now = clock.now()
    until: datetime = now + timedelta(hours=LINK_HOURS)
    code, key = security.new_code(ctx.tenant_id)
    ctx.run("UPDATE password_codes SET used_at=%s WHERE user_id=%s AND used_at IS NULL", now, uid)
    ctx.run("INSERT INTO password_codes (id, user_id, created_at, expires_at) VALUES (%s,%s,%s,%s)", key, uid, now, until)
    ctx.run("UPDATE users SET reset_asked_at=NULL WHERE id=%s", uid)
    ctx.log("user.password_link", "user", uid, expires_at=until)
    return {"code": code, "expires_at": until, "name": u["name"], "email": u["email"]}


def use_link(code: str, password: str) -> dict:
    gone = DeskError("This link was used already, was replaced or has expired. Ask for a new one.")
    found = security.read_code(code)
    if not found:
        raise gone
    if why := security.password_problem(password):
        raise DeskError(why)
    tid, key = found
    with tenant_tx(tid) as ctx:
        now = clock.now()
        u = ctx.one("""SELECT u.* FROM password_codes c JOIN users u ON u.id=c.user_id
                       WHERE c.id=%s AND c.used_at IS NULL AND c.expires_at > %s AND NOT u.disabled FOR UPDATE""", key, now)
        if not u:
            raise gone
        ctx.actor, ctx.actor_id, ctx.role = u["name"], u["id"], u["role"]
        ctx.run("UPDATE users SET password_hash=%s, awaiting_password=false, reset_asked_at=NULL, failed_logins=0, locked_until=NULL WHERE id=%s", security.hash_password(password), u["id"])
        ctx.run("UPDATE password_codes SET used_at=%s WHERE user_id=%s AND used_at IS NULL", now, u["id"])
        ctx.run("DELETE FROM sessions WHERE user_id=%s", u["id"])
        ctx.log("user.password_set", "user", u["id"])
        return {"organisation": ctx.get("The organisation", "SELECT slug FROM tenants WHERE id=%s", tid)["slug"], "email": u["email"]}


def forgot(slug: str, email: str) -> None:
    """Asks the right people for a link. Runs after the answer has left, so nobody learns from it whether the account exists."""
    with global_tx() as conn:
        tid = conn.execute("SELECT tenant_id_for(%s) AS id", (slug.strip().lower(),)).fetchone()["id"]
    if not tid:
        return
    with tenant_tx(tid) as ctx:
        u, now = ctx.one("SELECT * FROM users WHERE lower(email)=lower(%s) AND NOT disabled FOR UPDATE", email.strip()), clock.now()
        if not u or u["reset_asked_at"] and u["reset_asked_at"] > now - ASK_AGAIN:
            return
        ctx.run("UPDATE users SET reset_asked_at=%s WHERE id=%s", now, u["id"])
        ctx.log("user.password_asked", "user", u["id"])
        t = ctx.get("The organisation", "SELECT name, kind FROM tenants WHERE id=%s", tid)
        key = f"forgot:{u['id']}:{clock.iso(now)}"
        admins = ctx.all("SELECT id FROM users WHERE role IN ('tenant_admin','product_admin') AND NOT disabled AND id<>%s", u["id"])
        clocks.notify(ctx, [a["id"] for a in admins], None, "access", f"{u['name']} asked for a new password. Check with them in person or by phone, then make a link.", key)
        if u["role"] == policy.ADMIN and t["kind"] == "manufacturer":
            for pid in tenants(ctx, "platform"):
                with visiting(ctx, pid) as p:
                    staff = p.all("SELECT id FROM users WHERE role='product_admin' AND NOT disabled")
                    clocks.notify(p, [s["id"] for s in staff], None, "access", f"{u['name']}, admin of {t['name']}, asked for a new password. Check with them by phone, then make a link under Companies.", key)


def platform_person(org: str, email: str, name: str, role: str) -> dict:
    """From the command line: adds someone to the platform team, or makes a new link for someone already there."""
    if role not in PLATFORM_ROLES:
        raise DeskError(f"Choose one of: {', '.join(PLATFORM_ROLES)}.")
    with global_tx() as conn:
        tid = conn.execute("SELECT tenant_id_for(%s) AS id", (org.strip().lower(),)).fetchone()["id"]
    if not tid:
        raise DeskError("There is no organisation with this short name.")
    with tenant_tx(tid, actor="Command line") as ctx:
        t = ctx.get("The organisation", "SELECT name, slug, kind FROM tenants WHERE id=%s", tid)
        if t["kind"] != "platform":
            raise DeskError("This is a company, not the platform team.")
        slug, _, email = check(t["slug"], t["name"], email, "UTC")
        old = ctx.one("SELECT id, role FROM users WHERE lower(email)=%s", email)
        if old and old["role"] != role:
            raise DeskError(f"This person already exists with the role {old['role']}.")
        return link(ctx, old["id"] if old else add_person(ctx, email, name, role)) | {"organisation": slug}
