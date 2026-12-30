import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
from datetime import timedelta
from uuid import UUID

from cryptography.fernet import Fernet

from . import clock
from .config import settings
from .db import Ctx, global_tx, tenant_tx
from .errors import DeskError

N, R, P = 2**15, 8, 1
MAX_FAILURES, LOCK_MINUTES = 5, 15


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, maxmem=2**26)
    return f"scrypt${N}${base64.b64encode(salt).decode()}${base64.b64encode(key).decode()}"


def check_password(password: str, stored: str) -> bool:
    _, n, salt, key = stored.split("$")
    got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=R, p=P, maxmem=2**26)
    return hmac.compare_digest(got, base64.b64decode(key))


_DUMMY = None


def _dummy() -> str:
    global _DUMMY
    _DUMMY = _DUMMY or hash_password(secrets.token_hex(8))
    return _DUMMY


def password_problem(password: str) -> str | None:
    if len(password) < 12:
        return "Use at least 12 characters."
    if len(set(password)) < 5:
        return "Use a less repetitive password."
    return None


def _mac(purpose: str, text: str) -> str:
    return hmac.new(settings().session_secret.encode(), f"{purpose}:{text}".encode(), hashlib.sha256).hexdigest()


def sign_in(slug: str, email: str, password: str) -> tuple[str, UUID]:
    """Returns (cookie value, tenant id). Every failure says the same thing and takes the same time."""
    wrong = DeskError("Organisation, email or password is not right.", "bad_login")
    wrong.status = 401
    with global_tx() as conn:
        tenant_id = conn.execute("SELECT tenant_id_for(%s) AS id", (slug.strip().lower(),)).fetchone()["id"]
    if not tenant_id:
        check_password(password, _dummy())
        raise wrong
    with tenant_tx(tenant_id) as ctx:
        u = ctx.one("SELECT * FROM users WHERE lower(email)=lower(%s)", email.strip())
        locked = u and u["locked_until"] and u["locked_until"] > clock.now()
        good = check_password(password, u["password_hash"] if u else _dummy())
        ok = bool(u and good and not locked and not u["disabled"])
        if u and not ok:
            ctx.actor, ctx.actor_id, ctx.role = u["name"], u["id"], u["role"]
            fails = u["failed_logins"] + (0 if locked else 1)
            until = clock.now() + timedelta(minutes=LOCK_MINUTES) if fails >= MAX_FAILURES else u["locked_until"]
            ctx.run("UPDATE users SET failed_logins=%s, locked_until=%s WHERE id=%s",
                    0 if fails >= MAX_FAILURES else fails, until, u["id"])
            ctx.log("auth.login_failed", "user", u["id"], locked=bool(locked or fails >= MAX_FAILURES))
        if ok:
            ctx.actor, ctx.actor_id, ctx.role = u["name"], u["id"], u["role"]
            token, now = secrets.token_urlsafe(32), clock.now()
            ctx.run("UPDATE users SET failed_logins=0, locked_until=NULL WHERE id=%s", u["id"])
            ctx.run("DELETE FROM sessions WHERE user_id=%s AND expires_at < %s", u["id"], now)
            ctx.run("INSERT INTO sessions (id, user_id, created_at, last_seen_at, expires_at) VALUES (%s,%s,%s,%s,%s)",
                    hashlib.sha256(token.encode()).hexdigest(), u["id"], now, now,
                    now + timedelta(hours=settings().session_hours))
            ctx.log("auth.login", "user", u["id"])
    if not ok:  # raised outside the transaction so the failure count is kept
        raise wrong
    body = f"{tenant_id}.{token}"
    return f"{body}.{_mac('session', body)}", tenant_id


def _read(purpose: str, text: str | None) -> tuple[UUID, str] | None:
    try:
        body, mac = (text or "").rsplit(".", 1)
        tenant, token = body.split(".", 1)
        if hmac.compare_digest(mac.encode(), _mac(purpose, body).encode()):
            return UUID(tenant), hashlib.sha256(token.encode()).hexdigest()
    except ValueError:
        pass
    return None


def read_cookie(cookie: str | None) -> tuple[UUID, str] | None:
    """Returns (tenant id, session id) when the signature is ours."""
    return _read("session", cookie)


def new_code(tenant_id: UUID) -> tuple[str, str]:
    """A code for choosing a password, and the hash to keep. Its signature has its own purpose, so it is never a session."""
    token = secrets.token_urlsafe(32)
    body = f"{tenant_id}.{token}"
    return f"{body}.{_mac('password', body)}", hashlib.sha256(token.encode()).hexdigest()


def read_code(code: str) -> tuple[UUID, str] | None:
    return _read("password", code)


def csrf_for(session_id: str) -> str:
    return _mac("csrf", session_id)


def load_session(ctx: Ctx, session_id: str) -> dict | None:
    s = ctx.one("""SELECT s.*, u.name, u.email, u.role, u.duties, u.disabled FROM sessions s
                   JOIN users u ON u.id = s.user_id WHERE s.id=%s""", session_id)
    now = clock.now()
    if not s or s["disabled"] or s["expires_at"] <= now or \
            s["last_seen_at"] < now - timedelta(minutes=settings().session_idle_minutes):
        return None
    if s["last_seen_at"] < now - timedelta(minutes=1):
        ctx.run("UPDATE sessions SET last_seen_at=%s WHERE id=%s", now, session_id)
    return s


def encrypt(text: str) -> str:
    return Fernet(settings().encryption_key.encode()).encrypt(text.encode()).decode()


def decrypt(text: str) -> str:
    return Fernet(settings().encryption_key.encode()).decrypt(text.encode()).decode()


SECRET_PATTERNS = [
    re.compile(r"(gh[pousr]_|github_pat_|sk-ant-|xox[abp]-)[A-Za-z0-9_\-]{6,}"),
    re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{8,}"),
    re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key|authorization)\b(\"?\s*[:=]\s*\"?)[^\s\",}&]+"),
    re.compile(r"(postgres(?:ql)?://[^:/\s]+:)[^@\s]+(@)"),
]


def scrub(text: str) -> str:
    text = SECRET_PATTERNS[0].sub(r"\1[removed]", text)
    text = SECRET_PATTERNS[1].sub(r"\1 [removed]", text)
    text = SECRET_PATTERNS[2].sub(r"\1\2[removed]", text)
    return SECRET_PATTERNS[3].sub(r"\1[removed]\2", text)


class ScrubbingFormatter(logging.Formatter):
    """One JSON line per record, with anything that looks like a secret removed, tracebacks included."""

    def format(self, record: logging.LogRecord) -> str:
        from .ledger import canonical

        out = {"at": clock.iso(clock.now()), "level": record.levelname, "logger": record.name,
               "message": scrub(record.getMessage())}
        out |= {k: v for k, v in getattr(record, "fields", {}).items()}
        if record.exc_info:
            out["error"] = scrub(self.formatException(record.exc_info))
        return canonical(out)
