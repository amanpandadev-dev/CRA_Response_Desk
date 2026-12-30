"""OpenAI, Azure OpenAI and NVIDIA over plain HTTP. Credentials come from the environment, never from the database or the repo.

Inside the Desk every reply has the content blocks of the Messages API, so these classes translate in both directions."""

import json
import os
import re
import threading
import time
from typing import Any

import httpx
from pydantic import BaseModel

from .providers import ModelError, Reply

MAX_TOKENS = 16000


class HttpProvider:
    name = label = key_env = ""
    pace = 0.0  # least seconds between two requests of this process

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(transport=transport, follow_redirects=False)
        self.key = os.environ.get(self.key_env, "").strip()
        self.lock, self.next = threading.Lock(), 0.0

    def url(self) -> str:
        raise NotImplementedError

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"}

    def _wait_turn(self) -> None:
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next)
            self.next = start + self.pace
        time.sleep(start - now)

    def _post(self, body: dict, timeout: float) -> httpx.Response:
        if not self.key:
            raise ModelError("error", f"The model provider is not set up. {self.key_env} is empty.", False)
        self._wait_turn()
        try:
            return self.http.post(self.url(), json=body, headers=self.headers(), timeout=timeout)
        except httpx.TimeoutException as e:
            raise ModelError("timeout", "The model did not answer in time.", True) from e
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise ModelError("error", "The model provider could not be reached.", True) from e

    def _check(self, r: httpx.Response) -> None:
        if r.status_code == 200:
            return
        if r.status_code == 429:
            after = r.headers.get("retry-after", "")
            raise ModelError("error", "The model provider is limiting requests.", True, wait=float(after) if after.isdigit() else 5)
        if "content_filter" in r.text:
            raise ModelError("refusal", "The model provider's content filter declined this request.", False)
        why = {401: "It refused the key.", 403: "The key may not use this model.", 404: "It does not know this model or address. Check DESK_AI_MODEL."}.get(r.status_code, "")
        raise ModelError("error", f"The model provider returned status {r.status_code}. {why}".strip(), r.status_code >= 500)

    def _read(self, r: httpx.Response) -> Reply:
        self._check(r)
        try:
            return self.reply(r.json())
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            raise ModelError("error", "The model provider answered in an unexpected form.", True) from e

    def reply(self, d: dict) -> Reply:
        raise NotImplementedError


def _results(content: str | list[dict]) -> tuple[str, list[dict]]:
    """The text and the lookup results in one user turn."""
    if isinstance(content, str):
        return content, []
    return "".join(b.get("text", "") for b in content if b["type"] == "text"), [b for b in content if b["type"] == "tool_result"]


def _arguments(raw: str) -> dict:
    """Arguments that cannot be read become empty. The investigator then answers that the lookup needs different ones."""
    try:
        out = json.loads(raw)
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


class OpenAIProvider(HttpProvider):
    """The Responses API. Nothing is kept at the provider for later calls (store=false), so earlier turns are sent back in full."""

    name, label, key_env = "openai", "OpenAI", "OPENAI_API_KEY"

    def __init__(self, transport: httpx.BaseTransport | None = None):
        super().__init__(transport)
        self.no_reasoning: set[str] = set()  # models that refused to hand over their encrypted reasoning, because they have none

    def url(self) -> str:
        return "https://api.openai.com/v1/responses"

    @staticmethod
    def turns(messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m["role"] == "assistant":
                out += [b["raw"] if "raw" in b else {"role": "assistant", "content": b.get("text", "")} for b in m["content"]]
                continue
            text, results = _results(m["content"])
            out += [{"type": "function_call_output", "call_id": b["tool_use_id"], "output": b["content"]} for b in results]
            if text:
                out.append({"role": "user", "content": text})
        return out

    def send(self, *, step: str, model: str, system: str, messages: list[dict], schema: type[BaseModel], tools: list[dict], data: dict, timeout: float) -> Reply:
        body: dict[str, Any] = {"model": model, "instructions": system, "input": self.turns(messages), "max_output_tokens": MAX_TOKENS, "store": False,
                                "text": {"format": {"type": "json_schema", "name": schema.__name__, "strict": True, "schema": schema.model_json_schema()}}}
        if tools:
            body |= {"parallel_tool_calls": False, "tools": [{"type": "function", "name": t["name"], "description": t["description"], "strict": True, "parameters": t["input_schema"]} for t in tools]}
            if model not in self.no_reasoning:
                body["include"] = ["reasoning.encrypted_content"]
        r = self._post(body, timeout)
        if r.status_code == 400 and "include" in body and re.search(r"encrypted", r.text, re.I):
            self.no_reasoning.add(model)
            del body["include"]
            r = self._post(body, timeout)
        return self._read(r)

    def reply(self, d: dict) -> Reply:
        blocks: list[dict] = []
        for item in d["output"]:
            if item["type"] == "message":
                if any(c["type"] == "refusal" for c in item["content"]):
                    raise ModelError("refusal", "The model declined this request.", False)
                blocks.append({"type": "text", "text": "".join(c.get("text", "") for c in item["content"]), "raw": item})
            elif item["type"] == "function_call":
                blocks.append({"type": "tool_use", "id": item["call_id"], "name": item["name"], "input": _arguments(item["arguments"]), "raw": item})
            else:
                blocks.append({"type": item["type"], "raw": item})
        why = (d.get("incomplete_details") or {}).get("reason")
        if why == "content_filter":
            raise ModelError("refusal", "The model provider's content filter declined this request.", False)
        if d.get("status") == "failed":
            raise ModelError("error", "The model provider could not finish the answer.", True)
        stop = why or ("tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn")
        return Reply(content=blocks, model=d["model"], stop=stop, tokens_in=d["usage"]["input_tokens"], tokens_out=d["usage"]["output_tokens"])


class AzureProvider(OpenAIProvider):
    """The same API on the organisation's own Azure resource. The model name is the name of the deployment."""

    name, label, key_env = "azure", "Azure OpenAI", "AZURE_OPENAI_API_KEY"

    def __init__(self, transport: httpx.BaseTransport | None = None):
        super().__init__(transport)
        self.endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip()

    def url(self) -> str:
        m = re.fullmatch(r"(https://[A-Za-z0-9.-]+)(/openai(/v1)?)?/?", self.endpoint)
        if not m:
            raise ModelError("error", "The model provider is not set up. AZURE_OPENAI_ENDPOINT must look like https://NAME.openai.azure.com.", False)
        return f"{m[1]}/openai/v1/responses"

    def headers(self) -> dict[str, str]:
        return {"api-key": self.key}


class NvidiaProvider(HttpProvider):
    """NVIDIA's hosted trial service, for fictional data only: its terms allow neither production use nor confidential data.
    The format goes into the prompt. It is also sent as response_format, which the service accepts but does not document, except
    together with lookups, where it could keep the model from asking for one. The gateway checks every answer."""

    name, label, key_env = "nvidia", "NVIDIA trial service", "NVIDIA_API_KEY"
    pace = 1.6  # users report a limit of 40 requests a minute

    def url(self) -> str:
        return "https://integrate.api.nvidia.com/v1/chat/completions"

    @staticmethod
    def turns(messages: list[dict]) -> list[dict]:
        out: list[dict] = []
        for m in messages:
            if m["role"] == "assistant":
                calls = [{"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": json.dumps(b["input"], ensure_ascii=False)}} for b in m["content"] if b["type"] == "tool_use"]
                out.append({"role": "assistant", "content": "".join(b.get("text", "") for b in m["content"])} | ({"tool_calls": calls} if calls else {}))
                continue
            text, results = _results(m["content"])
            out += [{"role": "tool", "tool_call_id": b["tool_use_id"], "content": b["content"]} for b in results]
            if text:
                out.append({"role": "user", "content": text})
        return out

    def send(self, *, step: str, model: str, system: str, messages: list[dict], schema: type[BaseModel], tools: list[dict], data: dict, timeout: float) -> Reply:
        form = f"\n\nYour final answer is one JSON object and nothing else: no introduction and no code fence. It must fit this JSON schema:\n{json.dumps(schema.model_json_schema())}"
        body: dict[str, Any] = {"model": model, "messages": [{"role": "system", "content": system + form}, *self.turns(messages)], "max_tokens": MAX_TOKENS,
                                "reasoning_effort": "medium" if tools and "lightning" not in model else "none", "stream": False}  # docs/testing/nemotron-evaluation.md has the measurements
        if tools:
            body |= {"tool_choice": "auto", "tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]}
        else:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": schema.__name__, "strict": True, "schema": schema.model_json_schema()}}
        return self._read(self._post(body, timeout))

    def reply(self, d: dict) -> Reply:
        choice = d["choices"][0]
        m = choice["message"]
        blocks: list[dict] = [{"type": "tool_use", "id": c["id"], "name": c["function"]["name"], "input": _arguments(c["function"]["arguments"])} for c in m.get("tool_calls") or []]
        text = (m.get("content") or "").rsplit("</think>", 1)[-1].strip()
        if text:
            fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
            blocks.insert(0, {"type": "text", "text": fenced[1] if fenced else text})
        stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else {"stop": "end_turn", "length": "max_tokens"}.get(choice.get("finish_reason"), choice.get("finish_reason") or "")
        return Reply(content=blocks, model=d.get("model") or "", stop=stop, tokens_in=d["usage"]["prompt_tokens"], tokens_out=d["usage"]["completion_tokens"])
