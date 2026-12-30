"""OpenAI, Azure OpenAI and NVIDIA against a stubbed HTTP layer. No test here talks to a real service."""

import json
from decimal import Decimal

import httpx
import pytest
from pydantic import ValidationError

from desk import cases
from desk.ai import compatible, gateway, providers
from desk.ai.investigator import TOOLS
from desk.ai.providers import ModelError
from desk.ai.schemas import CheckOut, DraftOut, FindingOut, MatchOut
from desk.config import Settings, settings

NAMES = ["openai", "azure", "nvidia"]
FINDING = {"conclusion": "unclear", "summary": "Not enough is known.", "claims": [], "open_questions": ["Which version runs?"]}


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    for k in ("OPENAI_API_KEY", "AZURE_OPENAI_API_KEY", "NVIDIA_API_KEY"):
        monkeypatch.setenv(k, "test-only")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://acme.openai.azure.com/")
    monkeypatch.setattr(compatible.NvidiaProvider, "pace", 0)


def build(name, handler):
    return {"openai": compatible.OpenAIProvider, "azure": compatible.AzureProvider, "nvidia": compatible.NvidiaProvider}[name](httpx.MockTransport(handler))


def says(name, text=None, call=None):
    """One good answer in the provider's own form."""
    if name == "nvidia":
        m = {"role": "assistant", "content": text, "reasoning_content": "thinking"} | ({"tool_calls": [{"id": "c1", "type": "function", "function": {"name": call[0], "arguments": json.dumps(call[1])}}]} if call else {})
        return httpx.Response(200, json={"model": "test-model", "choices": [{"message": m, "finish_reason": "tool_calls" if call else "stop"}], "usage": {"prompt_tokens": 1000, "completion_tokens": 100}})
    out = [{"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "sealed"}]
    out += [{"type": "function_call", "id": "fc_1", "call_id": "c1", "name": call[0], "arguments": json.dumps(call[1])}] if call else [{"type": "message", "id": "m_1", "role": "assistant", "content": [{"type": "output_text", "text": text}]}]
    return httpx.Response(200, json={"model": "test-model", "status": "completed", "output": out, "usage": {"input_tokens": 1000, "output_tokens": 100}})


def send(p, tools=(), messages=None, schema=FindingOut):
    return p.send(step="investigate", model="test-model", system="The rules.", messages=messages or [{"role": "user", "content": "The case."}], schema=schema, tools=list(tools), data={}, timeout=5)


@pytest.mark.parametrize("name,url,header,value", [("openai", "https://api.openai.com/v1/responses", "authorization", "Bearer test-only"), ("azure", "https://acme.openai.azure.com/openai/v1/responses", "api-key", "test-only"),
                                                   ("nvidia", "https://integrate.api.nvidia.com/v1/chat/completions", "authorization", "Bearer test-only")])
def test_address_key_and_reply(name, url, header, value):
    seen = []
    r = send(build(name, lambda q: seen.append(q) or says(name, json.dumps(FINDING))))
    assert str(seen[0].url) == url and seen[0].headers[header] == value
    assert json.loads(r.text) == FINDING
    assert (r.model, r.stop, r.tokens_in, r.tokens_out) == ("test-model", "end_turn", 1000, 100)


@pytest.mark.parametrize("name", ["openai", "azure"])
def test_openai_keeps_nothing_and_enforces_the_format(name):
    seen = []
    send(build(name, lambda q: seen.append(json.loads(q.content)) or says(name, "{}")), TOOLS)
    b = seen[0]
    assert b["store"] is False and b["parallel_tool_calls"] is False and b["instructions"] == "The rules."
    assert b["text"]["format"]["type"] == "json_schema" and b["text"]["format"]["strict"] is True
    assert {t["name"] for t in b["tools"]} == {t["name"] for t in TOOLS} and all(t["strict"] for t in b["tools"])


@pytest.mark.parametrize("schema", [MatchOut, FindingOut, DraftOut, CheckOut])
def test_formats_fit_the_strict_rules(schema):
    """Strict mode wants every property required and no others allowed, at every level."""
    doc = schema.model_json_schema()
    for part in [doc, *doc.get("$defs", {}).values()]:
        assert part["additionalProperties"] is False and set(part["required"]) == set(part["properties"])


def test_nvidia_gets_the_format_in_the_prompt():
    seen = []
    send(build("nvidia", lambda q: seen.append(json.loads(q.content)) or says("nvidia", "{}")), TOOLS)
    b = seen[0]
    assert "response_format" not in b and b["messages"][0]["role"] == "system"
    assert b["messages"][0]["content"].startswith("The rules.") and '"open_questions"' in b["messages"][0]["content"]
    assert b["tools"][0]["function"]["parameters"]["type"] == "object" and b["reasoning_effort"] == "medium"
    send(build("nvidia", lambda q: seen.append(json.loads(q.content)) or says("nvidia", "{}")))
    assert "tools" not in seen[1] and seen[1]["reasoning_effort"] == "none" and seen[1]["response_format"]["json_schema"]["schema"]["title"] == "FindingOut"


@pytest.mark.parametrize("text", ['```json\n{"a": 1}\n```', '```\n{"a": 1}\n```', '<think>is {"b": 2} right?</think>\n{"a": 1}', ' {"a": 1} '])
def test_nvidia_wrapping_is_taken_off(text):
    assert json.loads(send(build("nvidia", lambda _q: says("nvidia", text))).text) == {"a": 1}


@pytest.mark.parametrize("name", NAMES)
def test_a_lookup_goes_there_and_back(name):
    seen = []
    p = build(name, lambda q: seen.append(json.loads(q.content)) or says(name, json.dumps(FINDING), ("search_case_texts", {"query": "login"}) if len(seen) == 1 else None))
    first = [{"role": "user", "content": "The case."}]
    r = send(p, TOOLS, first)
    use = next(b for b in r.content if b["type"] == "tool_use")
    assert r.stop == "tool_use" and (use["name"], use["input"]) == ("search_case_texts", {"query": "login"})
    r = send(p, TOOLS, [*first, {"role": "assistant", "content": r.content}, {"role": "user", "content": [{"type": "tool_result", "tool_use_id": use["id"], "content": "[]"}]}])
    assert r.stop == "end_turn"
    if name == "nvidia":
        call, result = seen[1]["messages"][2:]
        assert call["tool_calls"][0]["id"] == result["tool_call_id"] == "c1" and result["role"] == "tool" and result["content"] == "[]"
    else:
        _, thought, call, result = seen[1]["input"]
        assert thought["encrypted_content"] == "sealed" and call["type"] == "function_call"
        assert result == {"type": "function_call_output", "call_id": "c1", "output": "[]"}


@pytest.mark.parametrize("name", NAMES)
def test_investigation_from_start_to_finding(desk, at_t0, name):
    seen = []
    providers.use(build(name, lambda q: seen.append(q) or says(name, json.dumps(FINDING), ("look_up_vulnerability", {"identifier": "CVE-2021-44228"}) if len(seen) == 1 else None)))
    cid = desk.case()
    seen.clear()
    desk.as_("analyst", lambda c: cases.investigate(c, cid))
    assert len(seen) == 2 and desk.bundle(cid)["findings"][0]["conclusion"] == "unclear"
    assert {r["provider"] for r in desk.rows("SELECT provider FROM ai_calls WHERE step='investigate'")} == {name}


def test_models_without_reasoning_are_asked_again_and_remembered():
    seen = []

    def handler(q):
        seen.append(json.loads(q.content))
        return httpx.Response(400, json={"error": {"message": "Encrypted content is not supported with this model."}}) if "include" in seen[-1] else says("openai", "{}")

    p = build("openai", handler)
    send(p, TOOLS)
    send(p, TOOLS)
    assert ["include" in b for b in seen] == [True, False, False]


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("status,body,outcome,retry,wait", [(500, {}, "error", True, 0), (401, {}, "error", False, 0), (404, {}, "error", False, 0), (429, {}, "error", True, 7), (400, {"error": {"code": "content_filter"}}, "refusal", False, 0), (200, {}, "error", True, 0),
                                                            (200, [], "error", True, 0), (302, {}, "error", False, 0)])
def test_failures_are_sorted(name, status, body, outcome, retry, wait):
    with pytest.raises(ModelError) as e:
        send(build(name, lambda _q: httpx.Response(status, json=body, headers={"retry-after": "7"})))
    assert (e.value.outcome, e.value.retry, e.value.wait) == (outcome, retry, wait)
    assert "test-only" not in str(e.value)


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("error,outcome", [(httpx.ReadTimeout, "timeout"), (httpx.ConnectError, "error")])
def test_no_answer(name, error, outcome):
    def handler(q):
        raise error("x", request=q)

    with pytest.raises(ModelError) as e:
        send(build(name, handler))
    assert e.value.outcome == outcome and e.value.retry


@pytest.mark.parametrize("body", [{"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "No."}]}]}, {"status": "incomplete", "incomplete_details": {"reason": "content_filter"}, "output": []}])
def test_openai_refusals(body):
    with pytest.raises(ModelError) as e:
        send(build("openai", lambda _q: httpx.Response(200, json=body | {"model": "m", "usage": {"input_tokens": 1, "output_tokens": 1}})))
    assert (e.value.outcome, e.value.retry) == ("refusal", False)


@pytest.mark.parametrize("name", NAMES)
def test_without_a_key_nothing_is_sent(name, monkeypatch):
    monkeypatch.delenv(build(name, None).key_env)
    with pytest.raises(ModelError, match="is empty") as e:
        send(build(name, lambda _q: pytest.fail("a request was sent")))
    assert not e.value.retry


@pytest.mark.parametrize("endpoint", ["", "http://acme.openai.azure.com", "acme.openai.azure.com", "https://acme.openai.azure.com/openai/deployments/x", "https://user@evil.example"])
def test_azure_address_must_be_plain_https(endpoint, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", endpoint)
    with pytest.raises(ModelError, match="AZURE_OPENAI_ENDPOINT"):
        send(build("azure", lambda _q: pytest.fail("a request was sent")))


def test_the_gateway_waits_as_long_as_the_provider_asks_but_not_forever(desk, monkeypatch):
    slept = []
    monkeypatch.setattr(gateway.time, "sleep", lambda s: slept.append(s))
    providers.use(build("openai", lambda _q: httpx.Response(429, json={}, headers={"retry-after": "3600"})))
    with pytest.raises(gateway.AIUnavailable):
        gateway.ask(gateway.Call(desk.id, None, None, "match", "matcher"), system="s", messages=[{"role": "user", "content": "x"}], data={}, schema=MatchOut)
    assert max(slept) == gateway.MAX_WAIT and slept.count(gateway.MAX_WAIT) == 1


def test_unlisted_models_are_priced_from_the_settings(desk, monkeypatch):
    monkeypatch.setattr(settings(), "ai_price_input", Decimal("2"))
    monkeypatch.setattr(settings(), "ai_price_output", Decimal("10"))
    providers.use(build("openai", lambda _q: says("openai", '{"candidates": []}')))
    gateway.ask(gateway.Call(desk.id, None, None, "match", "matcher"), system="s", messages=[{"role": "user", "content": "x"}], data={}, schema=MatchOut)
    assert desk.rows("SELECT cost_usd FROM ai_calls WHERE model='test-model'")[0]["cost_usd"] == Decimal("0.003")


PRICED = {"ai_model": "some-model", "ai_price_input": 2, "ai_price_output": 10}


@pytest.mark.parametrize("values,why", [({"ai_provider": "nvidia", "demo_mode": False}, "demo mode only"), ({"ai_provider": "nvidia", "ai_model": "claude-opus-5-6"}, "Claude model"), ({"ai_provider": "openai"}, "DESK_AI_MODEL"),
                                        ({"ai_provider": "azure", "ai_model": "my-deployment"}, "DESK_AI_PRICE_INPUT"), ({"ai_provider": "opnai"}, "ai_provider")])
def test_wrong_settings_stop_the_start(values, why):
    with pytest.raises(ValidationError, match=why):
        Settings(**values)


def test_right_settings(monkeypatch):
    monkeypatch.setenv("DESK_AI_PRICE_INPUT", "")  # Compose passes unset values on as empty ones
    assert Settings(ai_provider="nvidia", demo_mode=True).model_for("drafter") == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert Settings(ai_provider="nvidia", demo_mode=True).fallback_price() == (0, 0)
    assert Settings(ai_provider="openai", **PRICED).model_for("drafter") == "some-model"
    assert Settings(ai_provider="azure", ai_model_drafter="other", demo_mode=False, **PRICED).model_for("drafter") == "other"
    assert Settings().model_for("drafter") == "claude-opus-5-6"
