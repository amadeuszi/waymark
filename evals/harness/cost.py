"""Cost: tokens times dated prices, plus tool fees, and the budget guard (DESIGN.md 2.4).

Token counts follow one rule in every provider adapter:

* `input_tokens` is the whole prompt; `cached_tokens` is the part of it served from a cache.
* `output_tokens` is the visible output; `reasoning_tokens` (thinking) is counted apart from it.

The budget guard reuses gate 1's `Ledger` (evals/gate1/run.py): one JSON line per call, and
before each call it adds the most that call could cost and refuses the call if the total could
pass `--max-usd`. Gate 1's `price()` is tied to its one model, so prices come from
evals/prices.json instead. A spend cap at the provider is still needed as well: in gate 1 the
provider's cap fired below the ledger (deviation D2).
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

from evals.gate1.run import Ledger, Stop
from evals.harness import paths
from evals.harness.results import sha256_file

CHARS_PER_TOKEN_FLOOR = 2  # for the most a prompt could cost: real text runs about 4 characters a token


class PriceError(Exception):
    """No price is known for a model or tool. Safe to print."""


class BudgetExceeded(Exception):
    """A call was refused before it was made: it could take the total past --max-usd."""


@dataclass(frozen=True)
class ModelPrice:
    input: float
    cached_input: float
    output: float
    reasoning: float


class Prices:
    """The price table of evals/prices.json, and its sha256 for run.json."""

    def __init__(self, data: dict, sha256: str | None = None):
        self.data = data
        self.sha256 = sha256

    @classmethod
    def load(cls, path: Path = paths.PRICES_PATH) -> "Prices":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")), sha256_file(path))

    def model(self, provider: str, model: str) -> ModelPrice:
        entry = self.data.get("models", {}).get(f"{provider}/{model}")
        if entry is None:
            raise PriceError(f"no price for {provider}/{model} in evals/prices.json; add it, with its "
                             "source and the day it was checked, before running it")
        return ModelPrice(input=entry["input_per_million"], output=entry["output_per_million"],
                          cached_input=entry.get("cached_input_per_million", entry["input_per_million"]),
                          reasoning=entry.get("reasoning_per_million", entry["output_per_million"]))

    def call_cost(self, provider: str, model: str, input_tokens: int, output_tokens: int,
                  reasoning_tokens: int = 0, cached_tokens: int = 0) -> float:
        """US$ for one model call."""
        price = self.model(provider, model)
        cached = min(cached_tokens, input_tokens)
        usd = ((input_tokens - cached) * price.input + cached * price.cached_input
               + output_tokens * price.output + reasoning_tokens * price.reasoning) / 1_000_000
        return round(usd, 6)

    def tool_cost(self, provider: str, tool: str, count: int, used_this_month: int = 0) -> float:
        """US$ for `count` tool queries, after the month's free queries (as gate 1's `price`)."""
        entry = self.data.get("tools", {}).get(f"{provider}/{tool}")
        if entry is None:
            raise PriceError(f"no price for the tool {provider}/{tool} in evals/prices.json")
        free = int(entry.get("free_per_month", 0))
        billable = max(0, used_this_month + count - free) - max(0, used_this_month - free)
        return round(billable * entry["per_1000"] / 1000, 6)

    def max_call_cost(self, provider: str, model: str, prompt: str, max_output_tokens: int) -> float:
        """The most one call could cost: a generous token count for the prompt, and every output
        token allowed billed at the dearer of the output and reasoning prices."""
        price = self.model(provider, model)
        input_tokens = len(prompt) // CHARS_PER_TOKEN_FLOOR + 1
        usd = (input_tokens * price.input + max_output_tokens * max(price.output, price.reasoning)) / 1_000_000
        return round(usd, 6)


class Budget:
    """`--max-usd` for one run, kept by gate 1's Ledger in a JSONL file (one line per call)."""

    def __init__(self, max_usd: float, ledger_path: Path):
        if max_usd is None or max_usd < 0:
            raise ValueError("a budget needs --max-usd of 0 or more")
        self.max_usd = float(max_usd)
        self.ledger = Ledger(Path(ledger_path))

    @property
    def spent(self) -> float:
        return self.ledger.total()

    def check(self, most_usd: float) -> None:
        """Refuse, before it is made, a call that could take the total past the cap."""
        try:
            self.ledger.check_cap(self.max_usd, most_usd)
        except Stop as stop:
            raise BudgetExceeded(str(stop)) from None

    def record(self, cost_usd: float, **fields) -> None:
        """Add a finished call to the ledger."""
        at = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        self.ledger.append({"at": at, "cost_usd": round(float(cost_usd), 6), **fields})
