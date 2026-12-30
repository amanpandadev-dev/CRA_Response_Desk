"""Every model call goes through here: switch, cost cap, circuit breaker, timeout, one retry, validation and the log."""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ValidationError

from .. import clock
from ..config import settings
from ..db import global_tx, j, tenant_tx
from ..ledger import canonical, sha256
from . import providers
from .providers import ModelError, Reply

log = logging.getLogger("desk.ai")
MAX_WAIT = 20  # seconds, however long the provider asks for


class AIUnavailable(Exception):
    """The step did not produce a usable suggestion. The workflow carries on by hand."""

    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code


@dataclass
class Call:
    tenant_id: UUID
    case_id: UUID | None
    case_version: int | None
    step: str           # match, investigate, draft, check
    role: str           # matcher, investigator, drafter, checker
    stage: str = ""


def available(tenant_id: UUID) -> tuple[bool, str, str]:
    with tenant_tx(tenant_id) as ctx:
        t = ctx.get("The tenant", "SELECT ai_enabled, daily_cost_cap FROM tenants WHERE id=%s", tenant_id)
        if not t["ai_enabled"]:
            return False, "off", "AI is switched off for this organisation. Continue by hand."
        day = clock.now().replace(hour=0, minute=0, second=0, microsecond=0)
        spent = ctx.one("SELECT coalesce(sum(cost_usd),0) AS s FROM ai_calls WHERE created_at >= %s", day)["s"]
        if spent >= t["daily_cost_cap"]:
            return False, "cost_cap", "Today's AI cost cap is reached. Drafting is paused, the clocks are not."
    with global_tx() as conn:
        b = conn.execute("SELECT open_until FROM ai_breaker WHERE provider=%s", (providers.current().name,)).fetchone()
    if b and b["open_until"] and b["open_until"] > clock.now():
        return False, "breaker", "The model has failed several times in a row. It is tried again shortly. Continue by hand."
    return True, "", ""


def _breaker(ok: bool) -> None:
    name = providers.current().name
    with global_tx() as conn:
        if ok:
            conn.execute("UPDATE ai_breaker SET failures=0, open_until=NULL WHERE provider=%s AND failures>0", (name,))
        else:
            until = clock.now() + timedelta(seconds=settings().ai_breaker_seconds)
            conn.execute("""INSERT INTO ai_breaker (provider, failures) VALUES (%s,1)
                            ON CONFLICT (provider) DO UPDATE SET
                              open_until=CASE WHEN ai_breaker.failures + 1 >= %s THEN %s ELSE ai_breaker.open_until END,
                              failures=CASE WHEN ai_breaker.failures + 1 >= %s THEN 0 ELSE ai_breaker.failures + 1 END""",
                         (name, settings().ai_breaker_failures, until, settings().ai_breaker_failures))


def _record(call: Call, prompt: str, reply: Reply | None, model: str, outcome: str, guardrail: dict, ms: int) -> None:
    provider = providers.current().name
    response = canonical(reply.content) if reply else None
    with tenant_tx(call.tenant_id, actor=f"AI {call.role}", role="ai") as ctx:
        used = reply.model if reply else model
        price = ctx.one("SELECT * FROM model_prices WHERE model=%s AND effective_from <= %s ORDER BY effective_from DESC LIMIT 1", used, clock.now().date())
        tin, tout = (reply.tokens_in, reply.tokens_out) if reply else (0, 0)
        rates = (price["input_per_mtok"], price["output_per_mtok"]) if price else settings().fallback_price()
        cost = (Decimal(tin) * rates[0] + Decimal(tout) * rates[1]) / 1_000_000 if rates else Decimal(0)
        if not rates and (tin or tout):
            guardrail = guardrail | {"price": f"No price is recorded for {used}, so the cost shows as zero."}
        row = ctx.one("""INSERT INTO ai_calls (case_id, step, stage, provider, model, prompt, prompt_hash, response, response_hash, tokens_in, tokens_out,
                           cost_usd, latency_ms, outcome, guardrail, case_version, created_at)
                         VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                      call.case_id, call.step, call.stage, provider, used, prompt, sha256(prompt), response, sha256(response or ""), tin, tout, cost, ms,
                      outcome, j(guardrail), call.case_version, clock.now())
        ctx.log("ai.call", "ai_call", row["id"], call.case_id, step=call.step, stage=call.stage, provider=provider, model=used, outcome=outcome, guardrail=guardrail,
                tokens_in=tin, tokens_out=tout, cost_usd=str(cost), latency_ms=ms, case_version=call.case_version, prompt_sha256=sha256(prompt), response_sha256=sha256(response or ""))


def ask(call: Call, *, system: str, messages: list[dict], data: dict, schema: type[BaseModel], check: Callable[[BaseModel], list[str]] = lambda _: [],
        tools: list[dict] | None = None) -> tuple[Reply, BaseModel | None]:
    """Returns the reply and its validated content. With tools, the content is None while the model still wants a lookup."""
    model, messages, last = settings().model_for(call.role), list(messages), ("", "")
    for attempt in range(2):  # the first try and one retry, for technical errors and bad output alike
        ok, code, why = available(call.tenant_id)
        if not ok:
            raise AIUnavailable(why, code)
        prompt = canonical({"system": system, "messages": messages, "tools": [t["name"] for t in tools or []]})
        t0 = time.monotonic()
        try:
            reply = providers.current().send(step=call.step, model=model, system=system, messages=messages, schema=schema, tools=tools or [], data=data, timeout=settings().ai_timeout_seconds)
        except ModelError as e:
            _record(call, prompt, None, model, e.outcome, {"error": str(e)}, int((time.monotonic() - t0) * 1000))
            if e.outcome != "refusal":
                _breaker(False)
            last = (e.outcome, str(e))
            if not e.retry:
                break
            if attempt == 0:
                time.sleep(min(max(0.4, e.wait), MAX_WAIT))
            continue
        ms = int((time.monotonic() - t0) * 1000)
        _breaker(True)
        if tools and reply.stop == "tool_use":
            _record(call, prompt, reply, model, "ok", {"lookups": [b["name"] for b in reply.content if b["type"] == "tool_use"]}, ms)
            return reply, None
        try:
            value = schema.model_validate(json.loads(reply.text))
            problems = check(value)
            outcome = "guardrail" if problems else "ok"
        except (ValueError, ValidationError) as e:
            value, outcome = None, "invalid"
            problems = [f"The answer did not fit the required format (stop reason {reply.stop}). {str(e)[:300]}"]
        _record(call, prompt, reply, model, outcome, {"problems": problems} if problems else {"passed": True}, ms)
        if not problems:
            return reply, value
        last = (outcome, "The suggestion failed the safety checks: " + "; ".join(problems[:3]))
        messages = [*messages, {"role": "assistant", "content": reply.content or [{"type": "text", "text": "(empty)"}]},
                    {"role": "user", "content": "That answer was refused by the checks below. Answer again and fix them.\n- " + "\n- ".join(problems[:10])}]
    raise AIUnavailable(last[1] or "The model gave no usable answer.", last[0] or "error")
