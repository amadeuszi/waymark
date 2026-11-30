"""The system interface (DESIGN.md 2.5): anything that answers an item.

The harness never looks inside a system. It hands over one item, with `{date}` already filled in,
and a `RunContext`; it gets back one answer (schema: evals/schema/answer.schema.json).

A system that has nothing for an item (replay, for a question that was never recorded) raises
`SkipItem`: the item is skipped, never counted as a failure.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, runtime_checkable

from evals.harness import paths

STATUSES = ("ok", "no_answer", "error")
ANSWER_SCHEMA = json.loads(paths.ANSWER_SCHEMA.read_text(encoding="utf-8"))


class SkipItem(Exception):
    """The system has no answer for this item, and that is not a failure (replay)."""


class SystemSpecError(Exception):
    """A system cannot be built from its spec (unknown name, missing option). Safe to print."""


@dataclass
class RunContext:
    """What a system gets next to the item: the travel date, the repeat, the budget, the tracer,
    a step cap and a deadline."""

    date: dt.date
    repeat: int = 1
    budget: Any = None  # cost.Budget, or None when the system cannot spend money
    tracer: Any = None  # tracing.Tracer
    max_steps: int = 20
    deadline_seconds: float = 300.0
    started: float = field(default_factory=time.monotonic)

    def seconds_left(self) -> float:
        return max(0.0, self.deadline_seconds - (time.monotonic() - self.started))


@runtime_checkable
class System(Protocol):
    name: str

    def answer(self, item: dict, ctx: RunContext) -> dict: ...


def make_answer(item_id: str, system: str, repeat: int, status: str = "ok", *,
                towns: list[dict] | None = None, nothing_fits: bool = False, text: str = "",
                calls: list[dict] | None = None, tool_calls: dict | None = None,
                seconds: float | None = None, cost_usd: float | None = None, rounds: int = 0,
                trace_id: str | None = None, error: str | None = None) -> dict:
    """An answer with every field the schema requires, in the schema's order."""
    if status not in STATUSES:
        raise ValueError(f"unknown status {status!r}")
    return {"item_id": item_id, "system": system, "repeat": repeat, "status": status,
            "nothing_fits": nothing_fits, "towns": list(towns or []), "text": text,
            "usage": {"calls": list(calls or []), "tool_calls": dict(tool_calls or {})},
            "seconds": seconds, "cost_usd": cost_usd, "rounds": rounds, "trace_id": trace_id,
            "error": error}


def error_answer(item_id: str, system: str, repeat: int, error: str, *,
                 seconds: float | None = None, trace_id: str | None = None) -> dict:
    """A failed answer: no towns, nothing measured but the time, the reason in `error`."""
    return make_answer(item_id, system, repeat, "error", seconds=seconds, trace_id=trace_id,
                       error=error)


def answer_problems(answer: dict) -> list[str]:
    """What makes an answer unusable, against evals/schema/answer.schema.json. Empty when valid."""
    problems = [f"{name}: missing" for name in ANSWER_SCHEMA["required"] if name not in answer]
    problems += [f"{name}: not allowed" for name in answer if name not in ANSWER_SCHEMA["properties"]]
    if answer.get("status") not in STATUSES:
        problems.append(f"status: {answer.get('status')!r} is not one of {', '.join(STATUSES)}")
    towns = answer.get("towns")
    if not isinstance(towns, list) or not all(isinstance(t, dict) and t.get("name") for t in towns):
        problems.append("towns: must be a list of {name, claims}")
    return problems


# name -> factory(spec_rest, options) -> System. Filled by the system modules below.
FACTORIES: dict[str, Callable[[str, dict], System]] = {}


def register(name: str):
    def wrap(factory):
        FACTORIES[name] = factory
        return factory
    return wrap


def make_system(spec: str, options: dict | None = None) -> System:
    """Build a system from `--system`: `nearest`, `replay:gate1/maps_loop`, `plain`, `command`."""
    _load_builtin()
    name, _, rest = spec.partition(":")
    factory = FACTORIES.get(name)
    if factory is None:
        known = ", ".join(sorted(FACTORIES)) or "none yet"
        raise SystemSpecError(f"unknown system {spec!r} (known: {known})")
    return factory(rest, dict(options or {}))


def _load_builtin() -> None:
    """Import the built-in system modules, so they register themselves."""
    import importlib
    import pkgutil

    for module in pkgutil.iter_modules(__path__):
        importlib.import_module(f"{__name__}.{module.name}")
