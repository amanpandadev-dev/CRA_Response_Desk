"""One interface, five providers. 'offline' is a rule-based stand-in that needs no account; it is not a language model.
OpenAI, Azure OpenAI and NVIDIA are in compatible.py."""

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel

from ..config import settings


@dataclass
class Reply:
    content: list[dict]                       # content blocks, in the Messages API shape
    model: str
    stop: str = "end_turn"
    tokens_in: int = 0
    tokens_out: int = 0
    extra: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "".join(b.get("text", "") for b in self.content if b["type"] == "text")


class ModelError(Exception):
    def __init__(self, outcome: str, message: str, retry: bool, wait: float = 0):
        super().__init__(message)
        self.outcome, self.retry, self.wait = outcome, retry, wait  # wait: seconds the provider asks for before the next try


class Provider(Protocol):
    name: str

    def send(self, *, step: str, model: str, system: str, messages: list[dict], schema: type[BaseModel], tools: list[dict], data: dict, timeout: float) -> Reply: ...


class AnthropicProvider:
    """Claude through the official SDK. Credentials come from the environment, never from the database or the repo."""

    name = "anthropic"

    def __init__(self, client: Any = None):
        import anthropic

        self.sdk = anthropic
        self.client = client or anthropic.Anthropic(max_retries=0)  # retries are bounded and logged by the gateway

    def send(self, *, step, model, system, messages, schema, tools, data, timeout) -> Reply:
        a = self.sdk
        kwargs: dict[str, Any] = {"tools": tools} if tools else {}
        try:
            r = self.client.with_options(timeout=timeout).messages.create(
                model=model, max_tokens=16000, system=system, messages=messages,
                output_config={"effort": "medium", "format": {"type": "json_schema", "schema": a.transform_schema(schema)}}, **kwargs)
        except a.APITimeoutError as e:
            raise ModelError("timeout", "The model did not answer in time.", True) from e
        except a.RateLimitError as e:
            raise ModelError("error", "The model provider is limiting requests.", True) from e
        except a.APIStatusError as e:
            raise ModelError("error", f"The model provider returned status {e.status_code}.", e.status_code >= 500) from e
        except a.APIConnectionError as e:
            raise ModelError("error", "The model provider could not be reached.", True) from e
        except a.AnthropicError as e:
            raise ModelError("error", "The model provider is not set up. Check its credentials.", False) from e
        except TypeError as e:  # raised by the SDK when no credential is found
            raise ModelError("error", "The model provider is not set up. Check its credentials.", False) from e
        if r.stop_reason == "refusal":
            raise ModelError("refusal", "The model declined this request.", False)
        return Reply(content=[b.model_dump(mode="json", exclude_unset=True) for b in r.content], model=r.model, stop=r.stop_reason or "",
                     tokens_in=r.usage.input_tokens + (r.usage.cache_read_input_tokens or 0) + (r.usage.cache_creation_input_tokens or 0),
                     tokens_out=r.usage.output_tokens)


class OfflineProvider:
    name = "offline"

    def send(self, *, step, model, system, messages, schema, tools, data, timeout) -> Reply:
        from . import offline

        out = offline.STEPS[step](data, messages)
        blocks = out if isinstance(out, list) else [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]
        return Reply(content=blocks, model="offline-rules-1", stop="tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn")


_override: Provider | None = None
_cached: Provider | None = None


def use(provider: Provider | None) -> None:
    """Tests and the evaluation suite put a provider here."""
    global _override
    _override = provider


def make(name: str) -> Provider:
    from .compatible import AzureProvider, NvidiaProvider, OpenAIProvider

    return {"offline": OfflineProvider, "anthropic": AnthropicProvider, "openai": OpenAIProvider, "azure": AzureProvider, "nvidia": NvidiaProvider}[name]()


def current() -> Provider:
    global _cached
    if _override:
        return _override
    if _cached is None:
        _cached = make(settings().ai_provider)
    return _cached
