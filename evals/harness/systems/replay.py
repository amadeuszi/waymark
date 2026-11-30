"""`replay`: recorded answers, graded again for free (DESIGN.md 2.5).

    --system replay:gate1/maps          gate 1's round 1 of the Maps loop
    --system replay:gate1/maps_loop     gate 1's Maps loop (up to 3 rounds)
    --system replay:gate1/app_chatgpt   the ChatGPT web app, copied by hand
    --system replay:gate1/app_gemini    the Gemini web app, copied by hand

An item maps to gate 1's question through its `origin` (`gate1:q01`). An item from anywhere else
(`origin: new`, every held-out item) maps to nothing: it is never given the recorded answer to
another question. Only an item with no `origin` at all falls back to its id (`d01` to `d12` are
`q01` to `q12`, `d13` to `d18` are `r01` to `r06`). An item with no recording is skipped
(`SkipItem`), never counted as a failure. A recording that did not finish (`complete: false`) was
an attempt, so it becomes an `error` answer that keeps the cost, tokens and time of the rounds it
recorded (money spent on a failure still counts); a recorded reply with no usable list is
`no_answer`.

Replay calls no model: its answers keep `trace_id` null, and the run has no `chat` spans.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

from evals.gate1.score import unique_towns
from evals.harness import paths
from evals.harness.results import sha256_file
from evals.harness.systems import SkipItem, SystemSpecError, make_answer, register

GATE1_ANSWERS = paths.GATE1_DIR / "answers"
RECORDED_DATE = dt.date(2026, 12, 5)  # the Saturday every gate 1 question named
PROVIDER = "google"  # gate 1's API systems called the Gemini API


def gate1_question(item: dict) -> str | None:
    """The gate 1 question an item came from ('q01' ... 'q12', 'r01' ... 'r06'), or None."""
    origin = item.get("origin")
    if origin is not None:
        found = re.fullmatch(r"gate1:([qr]\d{2})", str(origin))
        return found.group(1) if found else None
    found = re.fullmatch(r"d(\d{2})", str(item.get("id", "")))
    number = int(found.group(1)) if found else 0
    if 1 <= number <= 12:
        return f"q{number:02d}"
    if 13 <= number <= 18:
        return f"r{number - 12:02d}"
    return None


def round_call(model: str, entry: dict) -> dict | None:
    """One recorded model call as an answer's usage call; None when its tokens were not recorded."""
    tokens = entry.get("tokens")
    if not tokens:
        return None
    thinking = int(tokens.get("of_which_thinking") or 0)
    return {"provider": PROVIDER, "model": model, "input_tokens": int(tokens.get("input") or 0),
            "output_tokens": int(tokens.get("output") or 0) - thinking,  # gate 1 counts thinking as output
            "reasoning_tokens": thinking, "cached_tokens": int(tokens.get("cached") or 0),
            "seconds": float(entry.get("seconds") or 0.0), "cost_usd": float(entry.get("cost_usd") or 0.0)}


class ReplaySystem:
    fixed_date = RECORDED_DATE
    recorded = True  # one answer per item: `run` refuses --k above 1

    def __init__(self, source: str, answers_dir: Path = GATE1_ANSWERS):
        collection, _, recorded = source.partition("/")
        path = Path(answers_dir) / f"{recorded}.json"
        if collection != "gate1" or not recorded or not path.is_file():
            known = ", ".join(sorted(f"gate1/{p.stem}" for p in Path(answers_dir).glob("*.json")))
            raise SystemSpecError(f"no recording {source!r} (known: {known})")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.name = f"replay:gate1/{recorded}"
        self.answers: dict[str, dict] = data.get("answers") or {}
        self.model = data.get("model") or data.get("model_shown") or ""
        self.api = "model" in data  # the API systems record their model; the chat apps a shown name
        self.models = [self.model] if self.model else []
        self.prompt_sha256 = None
        try:
            shown = str(path.relative_to(paths.REPO))
        except ValueError:
            shown = path.name
        self.config = {"recording": shown, "recording_sha256": sha256_file(path),
                       "recorded_date": RECORDED_DATE.isoformat(), "model": self.model}

    def answer(self, item: dict, ctx) -> dict:
        question = gate1_question(item)
        entry = self.answers.get(question) if question else None
        if entry is None:
            raise SkipItem
        rounds = entry.get("rounds") if isinstance(entry.get("rounds"), list) else [entry]
        calls = [call for call in (round_call(self.model, r) for r in rounds) if call] if self.api else []
        tool_calls: dict[str, int] = {}
        for r in rounds:
            for tool, count in (r.get("tool_calls") or {}).items():
                tool_calls[tool] = tool_calls.get(tool, 0) + int(count)
        measured = bool(calls)
        recorded_cost = entry.get("cost_usd")
        if recorded_cost is None and measured:  # an unfinished run: what its recorded rounds cost
            recorded_cost = sum(c["cost_usd"] for c in calls)
        spent = dict(calls=calls, tool_calls=tool_calls,
                     seconds=round(sum(c["seconds"] for c in calls), 3) if measured else None,
                     cost_usd=round(float(recorded_cost), 6) if measured and recorded_cost is not None else None)
        base = dict(item_id=item["id"], system=self.name, repeat=ctx.repeat, **spent)
        if not entry.get("complete"):  # an attempt that was paid for: its rounds' cost stays on the answer
            return make_answer(**base, status="error", rounds=len(calls),
                               error="the recorded run did not finish (complete: false); gate 1 does not score it")
        if entry.get("failed"):
            return make_answer(**base, status="error", rounds=len(calls),
                               error=f"recorded failure: {entry.get('stop_reason')}")
        towns = unique_towns(entry.get("towns") or [])
        text = "\n".join(entry.get("listed") or towns)
        status = "no_answer" if entry.get("parse") == "no_block" else "ok"  # no TOWNS block: nothing usable
        return make_answer(
            **base, status=status, towns=[{"name": town, "claims": []} for town in towns],
            nothing_fits=status == "ok" and not towns, text=text,
            rounds=int(entry.get("rounds_used") or len(calls)) if self.api else 1)


@register("replay")
def _make(rest: str, options: dict) -> ReplaySystem:
    if not rest:
        raise SystemSpecError("replay needs a recording, e.g. replay:gate1/maps_loop")
    return ReplaySystem(rest)
