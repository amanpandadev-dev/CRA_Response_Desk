import logging
import sys
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from uuid import uuid4

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from psycopg import errors as pg
from psycopg_pool import PoolTimeout

from .. import db, security
from ..config import settings
from ..errors import DeskError
from .deps import COOKIE
from .routes import r

log = logging.getLogger("desk.http")
CSP = "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
MAX_BODY = 21 * 1024 * 1024


def set_up_logging() -> None:
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(security.ScrubbingFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[h], force=True)
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("httpx").setLevel(logging.WARNING)


class Metrics:
    """Requests since this process started, by route."""

    def __init__(self) -> None:
        self.lock, self.rows = threading.Lock(), defaultdict(lambda: {"count": 0, "errors": 0, "times": deque(maxlen=500)})

    def add(self, route: str, status: int, ms: float) -> None:
        with self.lock:
            x = self.rows[route]
            x["count"] += 1
            x["errors"] += status >= 500
            x["times"].append(ms)

    def view(self) -> list[dict]:
        with self.lock:
            out = []
            for route, x in self.rows.items():
                t = sorted(x["times"])
                out.append({"route": route, "count": x["count"], "errors": x["errors"], "p50_ms": round(t[len(t) // 2]), "p95_ms": round(t[min(len(t) - 1, int(len(t) * 0.95))])})
        return sorted(out, key=lambda x: -x["count"])[:25]


METRICS = Metrics()


class Limiter:
    """Requests a minute for each tenant (or address before sign-in), so one tenant cannot crowd out the others."""

    def __init__(self) -> None:
        self.lock, self.hits = threading.Lock(), defaultdict(deque)

    def ok(self, key: str, limit: int) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and q[0] < now - 60:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            if len(self.hits) > 5000:
                self.hits = defaultdict(deque, {k: v for k, v in self.hits.items() if v and v[-1] > now - 60})
            return True


LIMITER = Limiter()


@asynccontextmanager
async def lifespan(_: FastAPI):
    set_up_logging()
    db.pool()
    yield
    db.close_pool()


def problem(status: int, message: str, code: str, request: Request) -> JSONResponse:
    return JSONResponse({"error": message, "code": code, "request_id": getattr(request.state, "rid", None)}, status_code=status)


def in_words(x: dict) -> str:
    """What is wrong with an input, for the person who typed it."""
    kind, more = x["type"], x.get("ctx", {})
    if kind == "string_too_long":
        return f"it may have at most {more['max_length']:,} characters."
    if kind == "string_too_short":
        return f"it needs at least {more['min_length']} characters."
    if kind == "missing":
        return "it is missing."
    if kind == "extra_forbidden":
        return "the Desk does not know this input."
    if kind.startswith(("datetime", "date", "timezone")):
        return "this is not a date and time the Desk can read."
    if kind.startswith(("int", "float", "decimal")):
        return "this is not a number the Desk can read."
    if kind.startswith("bool"):
        return "answer yes or no."
    if kind in ("greater_than_equal", "greater_than", "less_than_equal", "less_than"):
        return "this number is too small or too large."
    return "this value is not allowed."


def create_app() -> FastAPI:
    app = FastAPI(title="CRA Response Desk", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url="/api/openapi.json" if settings().demo_mode else None)

    @app.exception_handler(DeskError)
    async def refused(request: Request, e: DeskError):
        return problem(e.status, e.message, e.code, request)

    @app.exception_handler(RequestValidationError)
    async def bad_input(request: Request, e: RequestValidationError):
        x = e.errors()[0]
        if x["type"] == "json_invalid":
            return problem(422, "The request is not valid JSON.", "bad_input", request)
        where = str(x["loc"][-1]).replace("_", " ").encode("utf-8", "replace").decode() if x.get("loc") else "input"
        return problem(422, f"Check \u201c{where}\u201d: {in_words(x)}", "bad_input", request)

    async def unsaveable(request: Request, e: Exception):
        return problem(400, "Something in this text cannot be saved, for example an invisible control character, or a value out of range. Remove it and try again.", "bad_text", request)

    for kind in (psycopg.DataError, UnicodeEncodeError, OverflowError):
        app.add_exception_handler(kind, unsaveable)

    @app.exception_handler(pg.ForeignKeyViolation)
    async def dangling(request: Request, e: Exception):
        return problem(400, "This refers to something that does not exist.", "bad_reference", request)

    async def collided(request: Request, e: Exception):
        return problem(409, "Someone else changed this at the same moment, so nothing of yours was saved. Look at the new state and try again.", "conflict", request)

    for kind in (pg.DeadlockDetected, pg.SerializationFailure, pg.UniqueViolation):
        app.add_exception_handler(kind, collided)

    @app.exception_handler(PoolTimeout)
    async def crowded(request: Request, e: Exception):
        return problem(503, "The Desk is very busy. Nothing was saved. Try again in a moment.", "busy", request)

    @app.middleware("http")
    async def around(request: Request, call_next):
        request.state.rid, t0 = str(uuid4()), time.monotonic()
        api = request.url.path.startswith("/api/")
        found = security.read_cookie(request.cookies.get(COOKIE)) if api else None
        who = str(found[0]) if found else f"ip:{request.client.host if request.client else '?'}"
        size = request.headers.get("content-length", "0")
        if api and "transfer-encoding" in request.headers:
            response = problem(411, "Send the size of the upload.", "length_required", request)
        elif api and not size.isdigit() or api and int(size) > MAX_BODY:
            response = problem(413, "This is too large to upload.", "too_large", request)
        elif found and not LIMITER.ok(f"session:{found[1]}", settings().rate_limit_per_minute // 2):
            response = problem(429, "Too many requests from you in the last minute. Wait a moment.", "too_many", request)
        elif api and request.url.path != "/api/login" and not LIMITER.ok(who, settings().rate_limit_per_minute if found else 300):  # signing in has its own count, so nobody can lock others out of it by loading pages
            response = problem(429, f"Too many requests from your {'organisation' if found else 'network address'} in the last minute. Wait a moment.", "too_many", request)
        else:
            try:
                response = await call_next(request)
            except Exception:
                log.exception("unhandled error", extra={"fields": {"request_id": request.state.rid, "path": request.url.path}})
                response = problem(500, "Something went wrong on our side. Nothing was saved. Quote the request number to support.", "server_error", request)
        ms = (time.monotonic() - t0) * 1000
        if api:
            route = request.scope.get("route")
            name = f"{request.method} {getattr(route, 'path', 'unmatched')}"
            METRICS.add(name, response.status_code, ms)
            log.info("request", extra={"fields": {"request_id": request.state.rid, "route": name, "status": response.status_code, "ms": round(ms), "tenant": getattr(request.state, "tenant", None)}})
            response.headers["Cache-Control"] = "no-store"
        response.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                                 "Permissions-Policy": "camera=(), microphone=(), geolocation=()", "X-Request-Id": request.state.rid})
        if settings().cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.get("/healthz")
    def healthz() -> dict:
        with db.global_tx() as conn:
            conn.execute("SELECT 1")
        return {"ok": True}

    app.include_router(r)

    dist = settings().static_dir.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def page(path: str, request: Request):
        if path.startswith("api/"):
            return problem(404, "There is nothing here.", "not_found", request)
        f = (dist / path).resolve()
        if path and f.is_file() and f.is_relative_to(dist):
            return FileResponse(f, headers={"Cache-Control": "public, max-age=31536000, immutable"} if "/assets/" in str(f) else None)
        if not (dist / "index.html").exists():
            return problem(404, "The web app is not built. Run npm run build in frontend.", "not_built", request)
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
