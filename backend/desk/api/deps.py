"""Turns a cookie into a context. Every route names the action it needs, and the policy decides."""

import hmac
from collections.abc import Callable, Iterator

from fastapi import Depends, Request

from .. import policy, security
from ..config import settings
from ..db import Ctx, tenant_tx
from ..errors import Denied, DeskError

COOKIE = "desk_session"


class SignedOut(DeskError):
    status = 401

    def __init__(self) -> None:
        super().__init__("Sign in to continue.", "signed_out")


class TooMany(DeskError):
    status = 429

    def __init__(self, message: str) -> None:
        super().__init__(message, "too_many")


def same_site(request: Request) -> None:
    origin = request.headers.get("origin")
    allowed = {f"{request.url.scheme}://{request.headers.get('host')}", f"https://{request.headers.get('host')}", *settings().allowed_origins}
    if origin and origin not in allowed:
        raise Denied("This request came from another site.")


def need(action: str, home: bool = False) -> Callable:
    """home=True keeps an operator in the platform tenant even during a support session."""
    assert action in policy.ACTIONS, action

    def dep(request: Request) -> Iterator[Ctx]:
        found = security.read_cookie(request.cookies.get(COOKIE))
        if not found:
            raise SignedOut()
        tenant_id, sid = found
        if request.method not in ("GET", "HEAD"):
            if not hmac.compare_digest(request.headers.get("x-csrf-token", ""), security.csrf_for(sid)):
                raise Denied("This request did not come from the Desk. Reload the page.")
            same_site(request)
        with tenant_tx(tenant_id) as ctx:
            s = security.load_session(ctx, sid)
        if not s:
            raise SignedOut()
        role, target, name = s["role"], tenant_id, s["name"]
        if s["support_tenant"] and not home:
            with tenant_tx(s["support_tenant"]) as other:
                live = other.one("SELECT expires_at FROM support_grants WHERE id=%s AND operator_email=%s AND revoked_at IS NULL AND expires_at > %s", s["support_grant"], s["email"], _now())
            if not live:  # close the visit, so the next request lands on the platform view again
                with tenant_tx(tenant_id) as ctx:
                    ctx.run("UPDATE sessions SET support_tenant=NULL, support_grant=NULL WHERE id=%s", sid)
                raise Denied("Your support access has ended. Try again to go back to the platform view.")
            s["support_until"] = live["expires_at"]
            role, target, name = policy.SUPPORT, s["support_tenant"], f"{s['name']} (platform support)"
        policy.require(role, action)
        request.state.session, request.state.sid, request.state.tenant = s, sid, str(target)
        with tenant_tx(target, actor=name, actor_id=s["user_id"], role=role, duties=tuple(s["duties"]) if role != policy.SUPPORT else ()) as ctx:
            yield ctx

    dep.action = action  # type: ignore[attr-defined]
    return Depends(dep, scope="function")  # the transaction commits before the response leaves


def _now():
    from .. import clock

    return clock.now()
