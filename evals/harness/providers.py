"""The one module that calls model APIs: standard-library HTTP, cost, retries and `chat` spans.

    completion, call = complete(GoogleInteractions(key), "gemini-4-neon", prompt,
                                max_output_tokens=16384, budget=budget, prices=prices, tracer=tracer)

Every call goes through `complete`, which

1. asks the budget first: the most the call could cost is added to what was spent, and a call
   that could pass `--max-usd` is refused before it is made (`cost.BudgetExceeded`);
2. opens a `chat {model}` span with the OpenTelemetry GenAI attributes (DESIGN.md 3.2), and the
   message text only when OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT allows it;
3. posts the request, retrying network trouble, 429 and 5xx twice (4xx otherwise stops: a bad
   key, billing or a provider cap);
4. turns the usage into US$ with evals/prices.json and writes it to the ledger, failed tries
   included, as gate 1's `Runner.call` does: a failed response that still reports usage is priced
   from it; a call the provider refused (4xx) costs nothing; a call with no usage back (no
   response, a timeout, a 5xx, an unreadable answer) may still have been billed, so it is
   recorded at the most it could have cost.

Adapters:

* `google`: the Gemini Interactions API, with gate 1's endpoint, API revision and response
  reading (evals/gate1/run.py `extract`, `count_tokens`).
* `openai`: any OpenAI-compatible Chat Completions endpoint (OpenAI; OpenRouter and others with
  `base_url`).

No test calls a paid API: tests pass a fake `transport`.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from evals.gate1 import run as gate1
from evals.harness import paths, tracing
from evals.harness.cost import BudgetExceeded

MAX_RETRIES = 2
TIMEOUT_SECONDS = 900
USER_AGENT = "waymark-eval/1.0 (python urllib)"


class ProviderError(Exception):
    """A model call failed.

    `retryable`: network trouble, 429 or 5xx. `refused`: the provider turned the call away with a
    4xx, so nothing was billed. `usage`: the token counts a failed response still reported (as
    `Completion` counts them), else None.
    """

    def __init__(self, message: str, retryable: bool = False, refused: bool = False, usage: dict | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.refused = refused
        self.usage = usage


@dataclass
class HttpResult:
    status: int | None
    payload: dict | None
    error: str | None
    seconds: float


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int  # visible output, without reasoning
    reasoning_tokens: int
    cached_tokens: int
    finish_reasons: list[str] = field(default_factory=list)
    response_id: str | None = None
    response_model: str | None = None
    sources: list[str] = field(default_factory=list)  # URLs the provider cited
    seconds: float = 0.0


Transport = Callable[[str, dict, dict, float], HttpResult]
NO_USAGE = {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0, "cached_tokens": 0}


def http_post(url: str, headers: dict, body: dict, timeout: float) -> HttpResult:
    """POST JSON and read JSON, with the standard library only (as gate 1's call_api)."""
    request = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": USER_AGENT,
                                              **headers})
    started = time.monotonic()
    status, raw, error = None, b"", None
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as http_error:
        status, raw = http_error.code, http_error.read()
    except (urllib.error.URLError, TimeoutError, OSError) as network_error:
        error = f"network error: {type(network_error).__name__}"
    payload = None
    if raw:
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            error = error or "the response was not JSON"
    return HttpResult(status, payload, error, round(time.monotonic() - started, 3))


def read_key(name: str, env_path: Path = paths.REPO / ".env") -> str:
    """An API key from the environment, else from the repo's .env file (never printed)."""
    value = os.environ.get(name, "").strip()
    if not value and env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            key, _, rest = line.partition("=")
            if key.strip() == name:
                value = rest.strip().strip('"').strip("'")
    if not value:
        raise ProviderError(f"no {name} in the environment or in .env")
    return value


def check_http(result: HttpResult, read_usage: Callable[[dict | None], dict | None] = lambda payload: None) -> dict:
    """The payload of a good response, else a ProviderError saying whether to retry, whether the
    provider refused the call, and the usage the failed response still reported."""
    usage = read_usage(result.payload) if isinstance(result.payload, dict) else None
    if result.status is None:
        raise ProviderError(result.error or "no response", retryable=True, usage=usage)
    if result.status == 429:
        raise ProviderError("HTTP 429", retryable=True, refused=True, usage=usage)
    if result.status >= 500:
        raise ProviderError(f"HTTP {result.status}", retryable=True, usage=usage)
    if result.status >= 400:
        detail = json.dumps(result.payload)[:300] if result.payload else ""
        raise ProviderError(f"HTTP {result.status} {detail}".strip(), refused=True, usage=usage)
    if result.payload is None:
        raise ProviderError(result.error or "an empty response", retryable=True)
    return result.payload


class GoogleInteractions:
    """The Gemini Interactions API, as gate 1 called it."""

    provider = "google"
    otel_provider = "gcp.gemini"
    key_name = "GEMINI_API_KEY"

    def __init__(self, key: str, transport: Transport = http_post):
        self.key, self.transport = key, transport

    @staticmethod
    def usage(payload: dict | None) -> dict | None:
        """The token counts of a response's usage block (thinking apart from the visible output),
        or None when it has none."""
        found = gate1.extract(payload)["usage"]
        if not found:
            return None
        tokens = gate1.count_tokens(found)  # thinking counted as output, as billed
        thinking = tokens["of_which_thinking"]
        return {"input_tokens": tokens["input"], "output_tokens": tokens["output"] - thinking,
                "reasoning_tokens": thinking, "cached_tokens": tokens["cached"]}

    def send(self, model: str, prompt: str, max_output_tokens: int, timeout: float) -> Completion:
        body = {"model": model, "input": prompt,
                "generation_config": {"thinking_level": gate1.THINKING_LEVEL, "max_output_tokens": max_output_tokens}}
        headers = {"x-goog-api-key": self.key, "Api-Revision": gate1.API_REVISION}
        result = self.transport(gate1.API_URL, headers, body, timeout)
        payload = check_http(result, self.usage)
        found = gate1.extract(payload)
        if found["status"] != "completed":
            raise ProviderError(f"the interaction ended {found['status']!r}", retryable=True,
                                usage=self.usage(payload))
        return Completion(text=found["text"], **(self.usage(payload) or NO_USAGE),
                          finish_reasons=[found["status"]], response_id=found["id"], response_model=model,
                          sources=[s["url"] for s in found["web_sources"] + found["maps_sources"] if s.get("url")],
                          seconds=result.seconds)


class OpenAIChat:
    """An OpenAI-compatible Chat Completions endpoint."""

    provider = "openai"
    otel_provider = "openai"
    key_name = "OPENAI_API_KEY"
    base_url = "https://api.openai.com/v1"

    def __init__(self, key: str, transport: Transport = http_post, base_url: str | None = None,
                 provider: str | None = None):
        self.key, self.transport = key, transport
        self.base_url = (base_url or self.base_url).rstrip("/")
        if provider:
            self.provider = self.otel_provider = provider

    @staticmethod
    def usage(payload: dict | None) -> dict | None:
        """The token counts of a response's usage block, or None when it has none."""
        usage = (payload or {}).get("usage")
        if not isinstance(usage, dict) or not usage:
            return None
        reasoning = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        return {"input_tokens": int(usage.get("prompt_tokens") or 0),
                "output_tokens": int(usage.get("completion_tokens") or 0) - reasoning,
                "reasoning_tokens": reasoning,
                "cached_tokens": int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)}

    def send(self, model: str, prompt: str, max_output_tokens: int, timeout: float) -> Completion:
        body = {"model": model, "messages": [{"role": "user", "content": prompt}],
                "max_completion_tokens": max_output_tokens}
        result = self.transport(f"{self.base_url}/chat/completions", {"Authorization": f"Bearer {self.key}"},
                                body, timeout)
        payload = check_http(result, self.usage)
        choices = payload.get("choices") or []
        if not choices:
            raise ProviderError("no choices in the response", retryable=True, usage=self.usage(payload))
        return Completion(text=(choices[0].get("message") or {}).get("content") or "",
                          **(self.usage(payload) or NO_USAGE),
                          finish_reasons=[c.get("finish_reason") or "" for c in choices],
                          response_id=payload.get("id"), response_model=payload.get("model"),
                          seconds=result.seconds)


ADAPTERS = {"google": GoogleInteractions, "openai": OpenAIChat}


def make_provider(name: str, transport: Transport = http_post):
    """An adapter by name, with its key read from the environment or .env."""
    if name == "openrouter":
        return OpenAIChat(read_key("OPENROUTER_API_KEY"), transport, "https://openrouter.ai/api/v1", "openrouter")
    if name not in ADAPTERS:
        raise ProviderError(f"unknown provider {name!r} (known: {', '.join([*ADAPTERS, 'openrouter'])})")
    adapter = ADAPTERS[name]
    return adapter(read_key(adapter.key_name), transport)


def _messages(role: str, text: str) -> str:
    return json.dumps([{"role": role, "parts": [{"type": "text", "content": text}]}], ensure_ascii=False)


def failed_call_cost(error: ProviderError, most: float, prices, provider: str, model: str) -> tuple[float, str]:
    """What a failed try may have cost, and on what basis (gate 1's `Runner.call` rule)."""
    if error.usage is not None:
        return prices.call_cost(provider, model, **error.usage), "usage in the failed response x list price"
    if error.refused:
        return 0.0, "not billed: the provider refused it"
    return most, "assumed: no usage came back"


def complete(adapter, model: str, prompt: str, *, max_output_tokens: int, budget, prices, tracer,
             capture: str = "NO_CONTENT", timeout: float = TIMEOUT_SECONDS,
             sleep: Callable[[float], None] | None = None, **ledger_fields) -> tuple[Completion, dict, str]:
    """One model call under the budget, in a `chat` span. Returns (completion, usage call, trace id)."""
    if budget is None:
        raise BudgetExceeded("a paid call needs a budget: run with --max-usd")
    most = prices.max_call_cost(adapter.provider, model, prompt, max_output_tokens)
    attributes = {"gen_ai.operation.name": "chat", "gen_ai.provider.name": adapter.otel_provider,
                  "gen_ai.request.model": model, "gen_ai.request.max_tokens": max_output_tokens}
    for attempt in range(MAX_RETRIES + 1):
        budget.check(most)  # before every try: a refused call is never made
        with tracer.span(f"chat {model}", attributes) as span:
            if capture in ("SPAN_ONLY", "SPAN_AND_EVENT"):
                span.set_attribute("gen_ai.input.messages", _messages("user", prompt))
            try:
                completion = adapter.send(model, prompt, max_output_tokens, timeout)
            except ProviderError as error:
                cost, basis = failed_call_cost(error, most, prices, adapter.provider, model)
                budget.record(cost, provider=adapter.provider, model=model, outcome=str(error), attempt=attempt + 1,
                              cost_basis=basis, **(error.usage or {}), **ledger_fields)
                span.set_attribute("waymark.cost_usd", cost)
                span.set_error(str(error))
                if not error.retryable or attempt == MAX_RETRIES:
                    raise
                failed = error
            else:
                cost = prices.call_cost(adapter.provider, model, completion.input_tokens, completion.output_tokens,
                                        completion.reasoning_tokens, completion.cached_tokens)
                budget.record(cost, provider=adapter.provider, model=model, outcome="ok", attempt=attempt + 1,
                              cost_basis="usage in the response x list price", input_tokens=completion.input_tokens, output_tokens=completion.output_tokens,
                              reasoning_tokens=completion.reasoning_tokens, **ledger_fields)
                span.set_attributes({
                    "gen_ai.response.id": completion.response_id, "gen_ai.response.model": completion.response_model,
                    "gen_ai.response.finish_reasons": completion.finish_reasons,
                    "gen_ai.usage.input_tokens": completion.input_tokens,
                    "gen_ai.usage.output_tokens": completion.output_tokens + completion.reasoning_tokens,
                    "waymark.usage.reasoning_tokens": completion.reasoning_tokens,
                    "waymark.usage.cached_tokens": completion.cached_tokens, "waymark.cost_usd": cost})
                if capture in ("SPAN_ONLY", "SPAN_AND_EVENT"):
                    span.set_attribute("gen_ai.output.messages", _messages("assistant", completion.text))
                call = {"provider": adapter.provider, "model": model, "input_tokens": completion.input_tokens,
                        "output_tokens": completion.output_tokens, "reasoning_tokens": completion.reasoning_tokens,
                        "cached_tokens": completion.cached_tokens, "seconds": completion.seconds, "cost_usd": cost}
                return completion, call, span.trace_id
        (sleep or time.sleep)(15.0 * (attempt + 1))
    raise failed  # not reached: the last try raises above
