#!/usr/bin/env python3
"""Run one gate-1 system on one or all queries and keep a spend ledger.

Systems (all on the same model, through Google's Gemini API). Gate 1 runs only
maps_loop, on 5 fixed questions (`api_queries` in queries.json); no_tools and search
are designed but not run (budget), and refuse real questions.

    no_tools    one call, no tools
    search      one call, Grounding with Google Search
    maps_loop   one conversation: round 1 is the common prompt with Grounding with
                Google Maps, then up to two "check your list" rounds with Grounding
                with Google Search (Google refuses both tools in one request).
                Its round-1 list is also saved as the system `maps`.

Standard library only. The key is read from .env and sent in a header; it is
never printed, logged or written to a file.

    python3 evals/gate1/run.py --system no_tools --dry-run "Which towns ...?"
    python3 evals/gate1/run.py --all --confirm-preregistered    # maps_loop, its 5 questions
    python3 evals/gate1/run.py --report
    python3 evals/gate1/run.py --print-app-prompts
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ENV_PATH = REPO / ".env"
QUERIES_PATH = HERE / "queries.json"
ANSWERS_DIR = HERE / "answers"
DATA_DIR = REPO / "data" / "gate1"  # gitignored

API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
API_REVISION = "2026-05-20"
MODEL = "gemini-4-neon"
THINKING_LEVEL = "high"
KEY_NAME = "GEMINI_API_KEY"

# Google's list prices for gemini-4-neon, read on 2026-11-29 (USD).
PRICE_INPUT_PER_MILLION = 3.00
PRICE_OUTPUT_PER_MILLION = 15.00  # thinking tokens are billed as output
PRICE_PER_GROUNDED_QUERY = 14.00 / 1000
FREE_GROUNDED_QUERIES_PER_MONTH = 5000

DEFAULT_MAX_USD = 4.5
DEFAULT_CALL_RESERVE_USD = 0.10
MAX_ROUNDS = 3  # maps_loop: 1 answer + at most 2 check rounds
MAX_RETRIES = 2  # per call, technical failures only
TIMEOUT_SECONDS = 900

TOOLS = {
    "no_tools": [],
    "search": [{"type": "google_search"}],
    # Round 1 of the loop. Google refuses Maps and Search in one request (HTTP 400,
    # probe of 2026-11-29), so the loop offers one tool per round: Maps in round 1,
    # Search in the check rounds, chained in one conversation.
    "maps_loop": [{"type": "google_maps"}],
}
CHECK_ROUND_TOOLS = {"maps_loop": [{"type": "google_search"}]}
RUNNABLE = tuple(TOOLS)
# Run on real questions in gate 1. The others are designed but not run (budget).
GATE1_SYSTEMS = ("maps_loop",)

# What a person types into a chat app: the question, then this sentence.
APP_REQUEST = "List up to 10 towns, only towns that fit."

# Added for the API systems only, so that a script can read the list.
FORMAT_REQUEST = """Give one short line per town saying why it fits. If no town fits, say so and leave the list empty.

End your answer with a plain list in exactly this format, with nothing after it:

TOWNS:
1. <name of the town>
2. <name of the town>
END

Use the name of the town itself in that list, not the name of a sight, a station or a district."""

FOLLOW_UP_PROMPT = (
    "Check every town on your list against each limit in my request, using your tools. "
    "Remove towns that fail, add towns that fit if you find any, still at most 10 towns, "
    "and reply with the final list in the same format as before: one short line per town, "
    "then the TOWNS: ... END block."
)


class Stop(Exception):
    """The run must end now. The message is safe to print."""


class RetriesUsedUp(Stop):
    """One call failed for technical reasons on every allowed try."""


def read_key(env_path: Path | None = None) -> str:
    """The API key from .env. Raises Stop without ever showing a value."""
    env_path = env_path or ENV_PATH
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        raise Stop(f"{env_path.name} not found: copy .env.example to .env and set {KEY_NAME}")
    for line in lines:
        name, _, value = line.strip().partition("=")
        if name.strip().removeprefix("export ").strip() == KEY_NAME:
            value = value.strip().strip("'\"")
            if value:
                return value
    raise Stop(f"{KEY_NAME} is not set in {env_path.name}")


def build_app_prompt(question: str) -> str:
    """The text typed into a chat app: the question and the common request."""
    return f"{question.strip()} {APP_REQUEST}"


def build_prompt(question: str) -> str:
    """The API prompt: the chat-app text, a blank line, then the format request."""
    return f"{build_app_prompt(question)}\n\n{FORMAT_REQUEST}"


def tools_for(system: str, round_number: int = 1) -> list[dict]:
    """The tools offered in one round: copies, so a caller cannot change the table."""
    tools = CHECK_ROUND_TOOLS.get(system, TOOLS[system]) if round_number > 1 else TOOLS[system]
    return [dict(tool) for tool in tools]


def build_body(system: str, text: str, previous_interaction_id: str | None = None,
               round_number: int = 1) -> dict:
    """The request body. Only the tools (and the link to the earlier round) differ by system."""
    body: dict = {
        "model": MODEL,
        "input": text,
        "generation_config": {"thinking_level": THINKING_LEVEL},
    }
    tools = tools_for(system, round_number)
    if tools:
        body["tools"] = tools
    if previous_interaction_id:
        body["previous_interaction_id"] = previous_interaction_id
    return body


def call_api(body: dict, key: str, timeout: float = TIMEOUT_SECONDS) -> dict:
    """POST one interaction. Returns {"http_status", "json", "error", "seconds"}."""
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={
            "x-goog-api-key": key,
            "Content-Type": "application/json",
            "Api-Revision": API_REVISION,
            "User-Agent": "python-urllib",
        },
    )
    started = time.monotonic()
    status, payload, error = None, None, None
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            raw = response.read()
    except urllib.error.HTTPError as http_error:
        status = http_error.code
        raw = http_error.read()
    except (urllib.error.URLError, TimeoutError, OSError) as network_error:
        raw = b""
        error = f"network error: {type(network_error).__name__}"
    if raw:
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            error = "the response was not JSON"
    return {
        "http_status": status,
        "json": payload,
        "error": error,
        "seconds": round(time.monotonic() - started, 1),
    }


def extract(response: dict | None) -> dict:
    """Pull the answer text, the citations and the tool calls out of an interaction.

    Shapes seen on live calls (2026-11-29): a `google_search_call` or `google_maps_call`
    step holds `arguments.queries` (a list), then a `google_search_result` or
    `google_maps_result` step follows; the answer is a `model_output` step whose text
    blocks carry `url_citation` (Search) or `place_citation` (Maps) annotations. Any
    `<tool>_call` step is counted, with `queries` (a list) or `query` (one string).
    """
    response = response or {}
    texts: list[str] = []
    web: list[dict] = []
    places: list[dict] = []
    queries: dict[str, list[str]] = {}
    calls: dict[str, int] = {}
    step_types: list[str] = []
    for step in response.get("steps") or []:
        kind = str(step.get("type", ""))
        step_types.append(kind)
        if kind == "model_output":
            for block in step.get("content") or []:
                if block.get("type") != "text":
                    continue
                texts.append(block.get("text") or "")
                for note in block.get("annotations") or []:
                    if note.get("type") == "url_citation":
                        item = {"title": note.get("title"), "url": note.get("url")}
                        if item not in web:
                            web.append(item)
                    elif note.get("type") == "place_citation":
                        item = {"name": note.get("name"), "url": note.get("url")}
                        if item not in places:
                            places.append(item)
        elif kind.endswith("_call"):
            tool = kind[: -len("_call")]
            calls[tool] = calls.get(tool, 0) + 1
            arguments = step.get("arguments") or {}
            found = arguments.get("queries") or []
            if isinstance(found, str):
                found = [found]
            if not found and isinstance(arguments.get("query"), str):
                found = [arguments["query"]]
            queries.setdefault(tool, []).extend(str(q) for q in found)
    return {
        "id": response.get("id"),
        "status": response.get("status"),
        "text": "\n".join(texts).strip(),
        "web_sources": web,
        "maps_sources": places,
        "tool_queries": queries,
        "tool_calls": calls,
        "step_types": step_types,
        "usage": response.get("usage") or {},
    }


_BLOCK_START = re.compile(r"^[\s>#*_`-]*TOWNS[\s*_`]*:[\s*_`]*(?P<rest>.*)$", re.IGNORECASE)
_BLOCK_END = re.compile(r"^[\s>#*_`-]*END[\s*_`.]*$", re.IGNORECASE)
_ITEM_PREFIX = re.compile(r"^\s*(?:[-*•]\s+|\(?\d+[.)]\s*)")
_EMPTY_WORDS = {"none", "(none)", "no towns", "n/a", "-"}


def fold_name(name: str) -> str:
    """'Zakopane (Tatra County)' and 'ZAKOPANE' are the same place for counting."""
    name = re.sub(r"\s*[\(\[].*?[\)\]]", "", name)
    name = name.replace("ł", "l").replace("Ł", "L")
    name = unicodedata.normalize("NFKD", name)
    name = "".join(c for c in name if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", name.casefold()).strip()


def parse_towns(text: str) -> dict:
    """Read the TOWNS: ... END block at the end of an answer.

    Returns {"parse": "ok" | "no_block", "towns": [...], "listed": [...]}.
    `listed` is every line of the block as written; `towns` has duplicates removed
    (a place listed twice counts once). "ok" with no towns means the system listed none.
    """
    lines = text.splitlines()
    start = None
    for number, line in enumerate(lines):
        if _BLOCK_START.match(line) and not _ITEM_PREFIX.match(line):
            start = number
    if start is None:
        return {"parse": "no_block", "towns": [], "listed": []}
    listed: list[str] = []
    rest = _BLOCK_START.match(lines[start]).group("rest").strip(" *_`")
    candidates = [part for part in rest.split(",")] if rest else []
    for line in lines[start + 1:]:
        if _BLOCK_END.match(line):
            break
        candidates.append(line)
    for candidate in candidates:
        item = _ITEM_PREFIX.sub("", candidate).strip().strip("*_`").strip()
        if item and item.casefold() not in _EMPTY_WORDS and not item.startswith("<"):
            listed.append(item)
    towns, seen = [], set()
    for item in listed:
        key = fold_name(item)
        if key and key not in seen:
            seen.add(key)
            towns.append(item)
    return {"parse": "ok", "towns": towns, "listed": listed}


def same_towns(first: list[str], second: list[str]) -> bool:
    """The same set of places, whatever the order or spelling of accents."""
    return {fold_name(t) for t in first} == {fold_name(t) for t in second}


def list_change(before: list[str], after: list[str]) -> dict:
    old = {fold_name(t) for t in before}
    new = {fold_name(t) for t in after}
    return {
        "removed": [t for t in before if fold_name(t) not in new],
        "added": [t for t in after if fold_name(t) not in old],
    }


def count_tokens(usage: dict) -> dict:
    """Tokens as billed: tool prompts count as input, thinking counts as output.

    Seen on live calls (2026-11-29): total_tokens = input + output + thought, so
    output and thought are separate numbers and are added here.
    """
    def number(name: str) -> int:
        value = usage.get(name)
        return int(value) if isinstance(value, (int, float)) else 0

    return {
        "input": number("total_input_tokens") + number("total_tool_use_tokens"),
        "output": number("total_output_tokens") + number("total_thought_tokens"),
        "of_which_thinking": number("total_thought_tokens"),
        "of_which_tool_use": number("total_tool_use_tokens"),
        "cached": number("total_cached_tokens"),
    }


def count_grounded_queries(usage: dict, tool_queries: dict,
                           tool_calls: dict | None = None) -> tuple[dict, str]:
    """Grounded queries by tool. The usage block wins; else the queries listed in the steps.

    Seen live: `usage.grounding_tool_count` appears only when a tool ran, and its count
    equals the queries listed in the steps (4 + 4 + 3 = 11). A call that lists no query
    still counts as one.
    """
    counted: dict[str, int] = {}
    for entry in usage.get("grounding_tool_count") or []:
        if isinstance(entry, dict) and entry.get("type"):
            counted[str(entry["type"])] = counted.get(str(entry["type"]), 0) + int(
                entry.get("count") or 0
            )
    listed = {tool: len(found) for tool, found in tool_queries.items() if found}
    for tool, number in (tool_calls or {}).items():
        if number:
            listed[tool] = max(listed.get(tool, 0), number)
    if counted:
        for tool, number in listed.items():
            counted[tool] = max(counted.get(tool, 0), number)
        return counted, "usage.grounding_tool_count"
    return listed, "queries listed in the steps"


def price(tokens: dict, grounded: int, grounded_before: int,
          free_queries: int = FREE_GROUNDED_QUERIES_PER_MONTH) -> dict:
    """Cost of one call at list price. The first `free_queries` grounded queries are free."""
    token_cost = (
        tokens["input"] * PRICE_INPUT_PER_MILLION
        + tokens["output"] * PRICE_OUTPUT_PER_MILLION
    ) / 1_000_000
    billable = max(0, grounded_before + grounded - free_queries) - max(
        0, grounded_before - free_queries
    )
    grounding_cost = billable * PRICE_PER_GROUNDED_QUERY
    return {
        "token_cost_usd": round(token_cost, 6),
        "grounding_cost_usd": round(grounding_cost, 6),
        "cost_usd": round(token_cost + grounding_cost, 6),
        "cost_without_free_queries_usd": round(
            token_cost + grounded * PRICE_PER_GROUNDED_QUERY, 6
        ),
    }


class Ledger:
    """One JSON line per API call, in data/gate1/ledger.jsonl. The running total is its sum."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.entries: list[dict] = []
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self.entries.append(json.loads(line))

    def total(self) -> float:
        return round(sum(e.get("cost_usd") or 0 for e in self.entries), 6)

    def total_without_free_queries(self) -> float:
        return round(
            sum(e.get("cost_without_free_queries_usd") or e.get("cost_usd") or 0
                for e in self.entries), 6)

    def largest_call(self) -> float:
        return max((e.get("cost_usd") or 0 for e in self.entries), default=0.0)

    def grounded_this_month(self, month: str) -> int:
        return sum(
            sum((e.get("grounded_queries") or {}).values())
            for e in self.entries
            if str(e.get("at", "")).startswith(month)
        )

    def failures(self, system: str, query: str, round_number: int) -> int:
        """Technical failures already used up for this call (hard stops do not count)."""
        return sum(
            1
            for e in self.entries
            if e.get("system") == system and e.get("query") == query
            and e.get("round") == round_number and e.get("outcome") in RETRYABLE
        )

    def append(self, entry: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.entries.append(entry)

    def check_cap(self, max_usd: float, reserve_usd: float) -> None:
        """Refuse to start a call that could take the total past the cap."""
        total = self.total()
        if total >= max_usd:
            raise Stop(f"spend cap reached: ${total:.4f} of ${max_usd:.2f}. No call started.")
        margin = max(reserve_usd, self.largest_call())
        if total + margin > max_usd:
            raise Stop(
                f"too close to the spend cap: ${total:.4f} spent, the next call may cost "
                f"up to ${margin:.4f}, cap ${max_usd:.2f}. No call started."
            )


RETRYABLE = {"server_error", "network_error", "empty_answer", "not_completed"}
HARD_STOP = "refused"


def classify(result: dict, extracted: dict) -> str:
    """ok, one of RETRYABLE, or HARD_STOP (any 4xx: bad request, key, billing, quota, cap)."""
    status = result["http_status"]
    if status is None:
        return "network_error"
    if 400 <= status < 500:
        return HARD_STOP
    if status >= 500 or result["json"] is None:
        return "server_error"
    if extracted["status"] != "completed":
        return "not_completed"
    if not extracted["text"]:
        return "empty_answer"
    return "ok"


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Runner:
    def __init__(self, key: str, ledger: Ledger, raw_dir: Path, max_usd: float,
                 reserve_usd: float, free_queries: int = FREE_GROUNDED_QUERIES_PER_MONTH,
                 api=None, sleep=None, out=print):
        self.key = key
        self.ledger = ledger
        self.raw_dir = Path(raw_dir)
        self.max_usd = max_usd
        self.reserve_usd = reserve_usd
        self.free_queries = free_queries
        self.api = api or call_api
        self.sleep = sleep or time.sleep
        self.out = out

    def call(self, system: str, query_id: str, round_number: int, body: dict) -> dict:
        """One call with the cap check, the ledger line, the raw file and the retries.

        Returns the summary of the successful attempt. Raises Stop on a hard stop,
        on the cap, or when the retries are used up.
        """
        used = self.ledger.failures(system, query_id, round_number)
        while True:
            if used > MAX_RETRIES:
                raise RetriesUsedUp(
                    f"{system} {query_id} round {round_number}: failed {used} times "
                    f"(1 try + {MAX_RETRIES} retries). Not trying again."
                )
            self.ledger.check_cap(self.max_usd, self.reserve_usd)
            attempt = used + 1
            result = self.api(body, self.key)
            extracted = extract(result["json"])
            outcome = classify(result, extracted)
            tokens = count_tokens(extracted["usage"])
            grounded, basis = count_grounded_queries(extracted["usage"], extracted["tool_queries"],
                                                     extracted["tool_calls"])
            month = now()[:7]
            cost = price(tokens, sum(grounded.values()), self.ledger.grounded_this_month(month),
                         self.free_queries)
            cost_basis = "usage in the response x list price"
            if outcome in ("server_error", "network_error") and not extracted["usage"]:
                # The call may have been billed although nothing came back: assume it was.
                assumed = max(self.reserve_usd, self.ledger.largest_call())
                cost.update(cost_usd=assumed, cost_without_free_queries_usd=assumed)
                cost_basis = "assumed: no usage came back"
            error = (result["json"] or {}).get("error") if isinstance(result["json"], dict) else None
            error_code = (error or {}).get("code") if isinstance(error, dict) else None
            error_message = (error or {}).get("message") if isinstance(error, dict) else None

            raw_path = self.raw_dir / system / f"{query_id}.round{round_number}.attempt{attempt}.json"
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_text(
                json.dumps(
                    {"at": now(), "system": system, "query": query_id, "round": round_number,
                     "attempt": attempt, "api_revision": API_REVISION, "request": body,
                     "http_status": result["http_status"], "seconds": result["seconds"],
                     "outcome": outcome, "response": result["json"]},
                    ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            self.ledger.append(
                {"at": now(), "system": system, "query": query_id, "round": round_number,
                 "attempt": attempt, "model": MODEL, "http_status": result["http_status"],
                 "outcome": outcome, "error_code": error_code or result["error"],
                 "interaction_id": extracted["id"], "tokens": tokens,
                 "grounded_queries": grounded, "grounded_basis": basis, **cost,
                 "cost_basis": cost_basis, "seconds": result["seconds"]}
            )
            self.out(
                f"[{system} {query_id} round {round_number} try {attempt}] {outcome}, "
                f"http {result['http_status']}, {result['seconds']} s, "
                f"tokens in {tokens['input']} / out {tokens['output']} "
                f"(thinking {tokens['of_which_thinking']}), "
                f"grounded queries {sum(grounded.values())}, this call ${cost['cost_usd']:.4f}"
            )
            self.out(
                f"  spent so far: ${self.ledger.total():.4f} of ${self.max_usd:.2f} "
                f"(${self.ledger.total_without_free_queries():.4f} if no grounded query were free)"
            )
            if outcome == "ok":
                return {"round": round_number, "attempts": attempt, "interaction_id": extracted["id"],
                        "text": extracted["text"], "tokens": tokens, "grounded_queries": grounded,
                        "cost_usd": cost["cost_usd"], "seconds": result["seconds"],
                        "tools": [tool.get("type") for tool in body.get("tools") or []],
                        "tool_calls": extracted["tool_calls"],
                        "tool_queries": extracted["tool_queries"],
                        "web_sources": extracted["web_sources"],
                        "maps_sources": extracted["maps_sources"], "answered_at": now()}
            if outcome == HARD_STOP:
                raise Stop(
                    f"the API refused the call (http {result['http_status']}, "
                    f"code {error_code or 'unknown'}): {error_message or 'no message'}. "
                    "This can be a quota or a spend cap. Hard stop: no retry."
                )
            used += 1
            self.out(f"  technical failure ({outcome}); {MAX_RETRIES + 1 - used} tries left")
            if used <= MAX_RETRIES:
                self.sleep(5 * used * used)

    @staticmethod
    def _public(summary: dict, parsed: dict) -> dict:
        """What goes into the committed answers file for one call: no answer text."""
        keep = ("round", "attempts", "interaction_id", "tokens", "grounded_queries", "cost_usd",
                "seconds", "tools", "tool_calls", "tool_queries", "web_sources", "maps_sources",
                "answered_at")
        return {"towns": parsed["towns"], "listed": parsed["listed"], "parse": parsed["parse"],
                **{name: summary[name] for name in keep}}

    def run_single(self, system: str, query_id: str, question: str) -> dict:
        summary = self.call(system, query_id, 1, build_body(system, build_prompt(question)))
        entry = self._public(summary, parse_towns(summary["text"]))
        entry.update(query=query_id, complete=True)
        return entry

    def run_loop(self, query_id: str, question: str, entry: dict | None = None, save=None) -> dict:
        """The maps_loop conversation. `entry` lets an interrupted conversation go on."""
        entry = entry or {"query": query_id, "complete": False, "rounds": []}
        rounds = entry["rounds"]
        while not entry["complete"]:
            number = len(rounds) + 1
            if number == 1:
                body = build_body("maps_loop", build_prompt(question))
            else:
                body = build_body("maps_loop", FOLLOW_UP_PROMPT, rounds[-1]["interaction_id"],
                                  round_number=number)
            try:
                summary = self.call("maps_loop", query_id, number, body)
            except RetriesUsedUp:
                if number == 1:
                    raise
                # A check round kept failing: the last completed list is the final one.
                entry.update(complete=True, stop_reason=f"round {number} failed")
                break
            this = self._public(summary, parse_towns(summary["text"]))
            unchanged = False
            if rounds:
                before = rounds[-1]
                this.update(list_change(before["towns"], this["towns"]))
                unchanged = (this["parse"] == "ok" and before["parse"] == "ok"
                             and same_towns(before["towns"], this["towns"]))
            rounds.append(this)
            if unchanged:
                entry.update(complete=True, stop_reason="same list as the round before")
            elif number >= MAX_ROUNDS:
                entry.update(complete=True, stop_reason=f"{MAX_ROUNDS} rounds reached")
            if save and not entry["complete"]:
                save(entry)
        final = rounds[-1]
        entry.update(
            rounds_used=len(rounds), towns=final["towns"], listed=final["listed"],
            parse=final["parse"], cost_usd=round(sum(r["cost_usd"] for r in rounds), 6),
            tokens={name: sum(r["tokens"][name] for r in rounds) for name in rounds[0]["tokens"]},
        )
        return entry


def maps_entry(loop_entry: dict) -> dict:
    """The system `maps` is round 1 of the maps_loop conversation: no extra call."""
    rounds = loop_entry.get("rounds") or []
    first = dict(rounds[0]) if rounds else failed_entry(loop_entry["query"], "round 1 failed")
    first.update(query=loop_entry["query"], complete=True,
                 taken_from="round 1 of the maps_loop conversation")
    return first


def failed_entry(query_id: str, reason: str) -> dict:
    """A question whose every try failed: answered with no towns, reported as a deviation."""
    return {"query": query_id, "complete": True, "failed": True, "stop_reason": reason,
            "towns": [], "listed": [], "parse": "failed", "rounds": []}


def load_answers(path: Path, system: str) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    tools = {"round 1": tools_for("maps_loop" if system == "maps" else system)}
    if system in CHECK_ROUND_TOOLS:
        tools["check rounds"] = tools_for(system, 2)
    return {
        "system": system,
        "model": MODEL,
        "api": f"Gemini Interactions API (v1beta), Api-Revision {API_REVISION}",
        "thinking_level": THINKING_LEVEL,
        "tools": tools,
        "answers": {},
    }


def save_answers(path: Path, answers: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(answers, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def load_queries(path: Path | None = None) -> dict[str, dict]:
    data = json.loads((path or QUERIES_PATH).read_text(encoding="utf-8"))
    return {q["id"]: q for q in data["queries"] + data["reserve"]}


def api_question_ids(data: dict) -> list[str]:
    """Rival A's questions in their fixed order (gate 1: 5 of the 12, for the budget)."""
    return list(data.get("api_queries") or [q["id"] for q in data["queries"]])


def git(*args: str) -> str:
    done = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def check_preregistered() -> str:
    """Real queries may only run from a pushed, unchanged pre-registration commit."""
    changed = git("status", "--porcelain", "--", "evals/gate1/README.md",
                  "evals/gate1/queries.json", "evals/gate1/run.py")
    if changed:
        raise Stop("the pre-registration files have uncommitted changes:\n" + changed)
    commit = git("rev-parse", "HEAD")
    if not commit or not git("branch", "-r", "--contains", commit):
        raise Stop("the pre-registration commit is not on the remote yet. "
                   "Real queries run only after it is pushed.")
    return commit


def report(ledger: Ledger, out=print) -> None:
    """Spend so far, by system and per question. A cost, not a rule."""
    by_system: dict[str, dict] = {}
    for e in ledger.entries:
        row = by_system.setdefault(e["system"], {"calls": 0, "queries": set(), "cost": 0.0,
                                                  "input": 0, "output": 0, "grounded": 0})
        row["calls"] += 1
        row["queries"].add(e["query"])
        row["cost"] += e.get("cost_usd") or 0
        row["input"] += (e.get("tokens") or {}).get("input", 0)
        row["output"] += (e.get("tokens") or {}).get("output", 0)
        row["grounded"] += sum((e.get("grounded_queries") or {}).values())
    for system, row in sorted(by_system.items()):
        per_query = row["cost"] / max(1, len(row["queries"]))
        out(f"{system:15s} calls {row['calls']:3d}  queries {len(row['queries']):3d}  "
            f"tokens in {row['input']:8d} out {row['output']:8d}  "
            f"grounded {row['grounded']:4d}  ${row['cost']:.4f}  (${per_query:.4f} per query)")
    out(f"total ${ledger.total():.4f}; "
        f"${ledger.total_without_free_queries():.4f} if no grounded query were free")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--system", choices=RUNNABLE + ("maps",), default="maps_loop",
                        help="default maps_loop, the only system gate 1 runs on real questions")
    parser.add_argument("--query", action="append", default=[], help="a query id, e.g. q04")
    parser.add_argument("--all", action="store_true",
                        help="rival A's fixed questions (api_queries in queries.json), in order")
    parser.add_argument("--reserve", action="store_true",
                        help="with --print-app-prompts: the 6 reserve queries (chat apps only)")
    parser.add_argument("--confirm-preregistered", action="store_true",
                        help="needed for real queries: the pre-registration commit is pushed")
    parser.add_argument("--dry-run", metavar="QUESTION",
                        help="a throwaway question that is not in the set")
    parser.add_argument("--dry-run-id", default="dry-01")
    parser.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD,
                        help=f"stop before the ledger total passes this (default {DEFAULT_MAX_USD})")
    parser.add_argument("--call-reserve-usd", type=float, default=DEFAULT_CALL_RESERVE_USD)
    parser.add_argument("--free-grounded-queries", type=int,
                        default=FREE_GROUNDED_QUERIES_PER_MONTH,
                        help="grounded queries a month that Google does not bill (0 = bill all)")
    parser.add_argument("--report", action="store_true", help="print the ledger and exit")
    parser.add_argument("--print-app-prompts", action="store_true",
                        help="print the text to type into a chat app for each query "
                             "(the 12 main ones; with --reserve the 6 reserve ones) and exit")
    args = parser.parse_args(argv)

    if args.print_app_prompts:
        data = json.loads(QUERIES_PATH.read_text(encoding="utf-8"))
        for query in data["reserve" if args.reserve else "queries"]:
            print(f"{query['id']}\t{build_app_prompt(query['question'])}")
        return 0
    ledger = Ledger(DATA_DIR / "ledger.jsonl")
    if args.report:
        report(ledger)
        return 0
    try:
        if args.system == "maps":
            raise Stop("`maps` is not run on its own: it is round 1 of `maps_loop`. "
                       "Run --system maps_loop; both answer files are written.")
        fixed: list[str] = []
        if args.dry_run:
            if args.query or args.all or args.reserve:
                raise Stop("--dry-run takes its own question: do not combine it with query ids")
            todo = [(args.dry_run_id, args.dry_run)]
            answers_dir, commit = DATA_DIR / "dryrun", None
        else:
            if args.system not in GATE1_SYSTEMS:
                raise Stop(f"`{args.system}` is not run in gate 1 (budget): only "
                           f"{', '.join(GATE1_SYSTEMS)} answers real questions. See README.md.")
            if args.reserve:
                raise Stop("gate 1 has no API reserve questions: the reserve is for the chat apps")
            queries = load_queries()
            fixed = api_question_ids(json.loads(QUERIES_PATH.read_text(encoding="utf-8")))
            ids = list(args.query) + (fixed if args.all else [])
            unknown = [i for i in ids if i not in queries]
            if unknown or not ids:
                raise Stop(f"unknown or missing query ids: {unknown or 'none given'}")
            outside = [i for i in dict.fromkeys(ids) if i not in fixed]
            if outside:
                raise Stop(f"rival A answers only {', '.join(fixed)}, in that order; "
                           f"not {', '.join(outside)}")
            if not args.confirm_preregistered:
                raise Stop("real queries need --confirm-preregistered "
                           "(the pre-registration commit must be pushed first)")
            commit = check_preregistered()
            todo = [(i, queries[i]["question"]) for i in fixed if i in ids]  # the fixed order
            answers_dir = ANSWERS_DIR

        runner = Runner(read_key(), ledger, DATA_DIR / "raw", args.max_usd,
                        args.call_reserve_usd, args.free_grounded_queries)
        path = answers_dir / f"{args.system}.json"
        answers = load_answers(path, args.system)
        if commit:
            answers["preregistration_commit"] = commit
        for query_id, question in todo:
            known = answers["answers"].get(query_id)
            if known and known.get("complete"):
                print(f"[{args.system} {query_id}] already answered: one run per query, skipped")
                continue
            earlier = fixed[: fixed.index(query_id)] if query_id in fixed else []
            waiting = [q for q in earlier if not (answers["answers"].get(q) or {}).get("complete")]
            if waiting:
                raise Stop(f"rival A answers its questions in a fixed order ({', '.join(fixed)}): "
                           f"{waiting[0]} comes before {query_id}")
            if args.system == "maps_loop":
                def save(entry: dict) -> None:
                    answers["answers"][entry["query"]] = entry
                    save_answers(path, answers)

                try:
                    entry = runner.run_loop(query_id, question, known, save)
                except RetriesUsedUp as failed:
                    print(f"[maps_loop {query_id}] {failed} Recorded as failed (a deviation).")
                    entry = failed_entry(query_id, "round 1 failed on every try")
                save(entry)
                maps_path = answers_dir / "maps.json"
                maps_answers = load_answers(maps_path, "maps")
                if commit:
                    maps_answers["preregistration_commit"] = commit
                maps_answers["answers"][query_id] = maps_entry(entry)
                save_answers(maps_path, maps_answers)
                print(f"[maps_loop {query_id}] {entry.get('rounds_used', 0)} rounds "
                      f"({entry['stop_reason']}), {len(entry['towns'])} towns: "
                      f"{', '.join(entry['towns'])}")
            else:
                try:
                    entry = runner.run_single(args.system, query_id, question)
                except RetriesUsedUp as failed:
                    print(f"[{args.system} {query_id}] {failed} Recorded as failed (a deviation).")
                    entry = failed_entry(query_id, "failed on every try")
                answers["answers"][query_id] = entry
                save_answers(path, answers)
                print(f"[{args.system} {query_id}] parse {entry['parse']}, "
                      f"{len(entry['towns'])} towns: {', '.join(entry['towns'])}")
    except Stop as stop:
        print(f"STOPPED: {stop}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
