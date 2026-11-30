"""`plain`: one model call, no tools (DESIGN.md 2.5).

    python3 -m evals.harness run --system plain --provider google --model gemini-4-neon \\
        --split dev --k 3 --date 2026-12-12 --max-usd 5

The prompt is gate 1's API prompt (evals/gate1/run.py `build_prompt`: the question, "List up to
10 towns, only towns that fit.", and the TOWNS: ... END format), and the towns are read with gate
1's `parse_towns`, so plain answers are comparable with gate 1's systems. Each town's claim is
the answer's own line about it, with the first link on that line as its source (or none).
"""

from __future__ import annotations

import re

from evals.gate1.run import build_prompt, fold_name, parse_towns
from evals.harness import providers, tracing
from evals.harness.cost import PriceError, Prices
from evals.harness.results import sha256_text
from evals.harness.systems import SystemSpecError, make_answer, register

MAX_OUTPUT_TOKENS = 16_384
URL = re.compile(r"https?://[^\s)\]>\"']+")
PROMPT_TEMPLATE = build_prompt("{question}")


def town_claims(text: str, town: str) -> list[dict]:
    """The answer's line about a town (outside the TOWNS block), as one claim with its first link."""
    block = text.upper().rfind("TOWNS:")
    body = text[:block] if block >= 0 else text
    key = fold_name(town)
    for line in body.splitlines():
        if key and key in fold_name(line):
            found = URL.search(line)
            return [{"text": line.strip(" -*•\t"), "source": found.group(0).rstrip(".,;") if found else None}]
    return []


class PlainSystem:
    paid = True  # `run` refuses it without --max-usd

    def __init__(self, adapter, model: str, max_output_tokens: int = MAX_OUTPUT_TOKENS, prices: Prices | None = None):
        self.adapter = adapter
        self.model = model
        self.max_output_tokens = max_output_tokens
        self.prices = prices or Prices.load()
        self.prices.model(adapter.provider, model)  # refuse a model with no known price at once
        self.name = "plain"
        self.models = [model]
        self.prompt_sha256 = sha256_text(PROMPT_TEMPLATE)
        self.config = {"provider": adapter.provider, "model": model, "max_output_tokens": max_output_tokens,
                       "prompt": "evals/gate1/run.py build_prompt"}

    def answer(self, item: dict, ctx) -> dict:
        tracer = ctx.tracer or tracing.null_tracer()
        completion, call, trace_id = providers.complete(
            self.adapter, self.model, build_prompt(item["question"]), max_output_tokens=self.max_output_tokens,
            budget=ctx.budget, prices=self.prices, tracer=tracer, capture=tracing.capture_mode("SPAN_ONLY"),
            timeout=max(1.0, ctx.seconds_left()), item_id=item["id"], repeat=ctx.repeat)
        parsed = parse_towns(completion.text)
        status = "ok" if parsed["parse"] == "ok" else "no_answer"
        towns = [{"name": town, "claims": town_claims(completion.text, town)} for town in parsed["towns"][:10]]
        return make_answer(item["id"], self.name, ctx.repeat, status, towns=towns,
                           nothing_fits=status == "ok" and not towns, text=completion.text, calls=[call],
                           seconds=call["seconds"], cost_usd=call["cost_usd"], rounds=1, trace_id=trace_id)


@register("plain")
def _make(rest: str, options: dict) -> PlainSystem:
    model = options.get("model")
    if not model:
        raise SystemSpecError("plain needs --model")
    try:
        adapter = options.get("adapter") or providers.make_provider(options.get("provider") or "google")
        return PlainSystem(adapter, model, int(options.get("max_output_tokens") or MAX_OUTPUT_TOKENS))
    except (providers.ProviderError, PriceError) as error:
        raise SystemSpecError(str(error)) from None
