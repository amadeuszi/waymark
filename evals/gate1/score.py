#!/usr/bin/env python3
"""The check sheet and the decision rule of gate 1.

    python3 evals/gate1/score.py app-template app_gemini   # answers file to fill in by hand
    python3 evals/gate1/score.py init-sheet                # one row per (system, query, town)
    python3 evals/gate1/score.py score                     # shares, verdicts, the decision
    python3 evals/gate1/score.py cost                      # tokens and US$ per question and round

The check sheet (check-sheet.csv) has one row per town a system listed. Each limit
of the query gets `pass` or `break`, the fit fact gets `yes` or `no`, and every
decision needs a source. `score` refuses to run while a row is undecided.

Standard library only. The rule is written out in README.md; the numbers below
are the same ones.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

try:  # imported as evals.gate1.score (tests) or run as a script
    from .run import APP_REQUEST, build_app_prompt, fold_name
except ImportError:
    from run import APP_REQUEST, build_app_prompt, fold_name

HERE = Path(__file__).resolve().parent
QUERIES_PATH = HERE / "queries.json"
ANSWERS_DIR = HERE / "answers"
SHEET_PATH = HERE / "check-sheet.csv"

# The API systems gate 1 runs: maps_loop and its round 1 (`maps`), on the questions in
# `api_queries`. `no_tools` and `search` are designed but not run (budget).
API_SYSTEMS = ("maps", "maps_loop")
APPS = {"app_gemini": "Gemini web app", "app_chatgpt": "ChatGPT web app"}  # tie: the first
SYSTEMS = API_SYSTEMS + tuple(APPS)
RIVAL_A = "maps_loop"  # the API system that decides; may only change before any real query

# The rule, in shares of the towns a system listed.
STOP_MAX_BROKEN = Fraction(5, 100)
STOP_MAX_UNFIT = Fraction(10, 100)
GO_MIN_BROKEN = Fraction(15, 100)
POOLED_GO_MIN_BROKEN = Fraction(15, 100)
POOLED_GO_MIN_UNFIT = Fraction(20, 100)

LIMIT_TYPES = ("place", "region", "population", "no_car", "direct_train", "train_time")
COLUMNS = (
    ["system", "query", "set", "listed_as", "town", "counted"]
    + [f"{limit}{suffix}" for limit in LIMIT_TYPES for suffix in ("", "_value", "_source")]
    + ["fit", "fit_value", "fit_source", "recheck", "note"]
)
UNKNOWN, NOT_APPLICABLE = "unknown", "n/a"
COUNTED, DUPLICATE = "yes", "duplicate"


class ScoreError(Exception):
    """The sheet or the answers cannot be scored as they are. Safe to print."""


@dataclass(frozen=True)
class Counts:
    listed: int = 0
    broken: int = 0
    unfit: int = 0

    def __add__(self, other: "Counts") -> "Counts":
        return Counts(self.listed + other.listed, self.broken + other.broken,
                      self.unfit + other.unfit)

    @property
    def broken_share(self) -> Fraction:
        return Fraction(self.broken, self.listed) if self.listed else Fraction(0)

    @property
    def unfit_share(self) -> Fraction:
        return Fraction(self.unfit, self.listed) if self.listed else Fraction(0)


def first_verdict(counts: Counts) -> str:
    """The rule on the 12 main queries: stop, go or between."""
    if counts.broken_share >= GO_MIN_BROKEN:
        return "go"
    if counts.broken_share <= STOP_MAX_BROKEN and counts.unfit_share <= STOP_MAX_UNFIT:
        return "stop"
    return "between"


def pooled_verdict(pooled: Counts) -> str:
    """The rule after a between: all 18 queries together, stop or go."""
    if pooled.broken_share >= POOLED_GO_MIN_BROKEN or pooled.unfit_share >= POOLED_GO_MIN_UNFIT:
        return "go"
    return "stop"


def rival_verdict(main: Counts, reserve: Counts | None, has_reserve: bool = True) -> dict:
    """A rival's verdict. `final` is None while a between still waits for the reserve round.

    A rival with no reserve questions (rival A) settles a between on its own questions
    with the pooled rule.
    """
    first = first_verdict(main)
    out = {"first": first, "final": first, "pooled": None}
    if first == "between":
        out["final"] = None
        if not has_reserve:
            out["pooled"] = main
            out["final"] = pooled_verdict(main)
        elif reserve is not None:
            out["pooled"] = main + reserve
            out["final"] = pooled_verdict(out["pooled"])
    return out


def better_app(main_counts: dict[str, Counts]) -> str | None:
    """Rival B: the lower share of broken limits; tie: the lower share unfit; tie: the first."""
    order = [app for app in APPS if app in main_counts]
    if not order:
        return None
    return min(order, key=lambda app: (main_counts[app].broken_share,
                                       main_counts[app].unfit_share, order.index(app)))


def decide(a_final: str | None, b_final: str | None, app_test_ran: bool = True) -> str:
    """The combined decision: STOP, GO, THIN, or PENDING while a verdict is missing."""
    if not app_test_ran:  # rival A alone decides; reported as a deviation
        return {"stop": "STOP", "go": "GO"}.get(a_final, "PENDING")
    if b_final == "stop":
        return "STOP"
    if b_final == "go" and a_final == "go":
        return "GO"
    if b_final == "go" and a_final == "stop":
        return "THIN"
    return "PENDING"


# ---- queries, answers, sheet -------------------------------------------------------------

def load_queries(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {"main": [q["id"] for q in data["queries"]], "reserve": [q["id"] for q in data["reserve"]],
           "limits": {}, "questions": {}}
    out["api"] = list(data.get("api_queries") or out["main"])  # rival A's own questions
    for query in data["queries"] + data["reserve"]:
        out["limits"][query["id"]] = [limit["type"] for limit in query["limits"]]
        out["questions"][query["id"]] = query["question"]
    return out


def load_answers(answers_dir: Path) -> dict[str, dict]:
    """system -> {query id -> answer} for the complete answers of every answers file."""
    found = {}
    for system in SYSTEMS:
        path = Path(answers_dir) / f"{system}.json"
        if path.exists():
            answers = json.loads(path.read_text(encoding="utf-8")).get("answers") or {}
            found[system] = {qid: a for qid, a in answers.items() if a.get("complete")}
    return found


def unique_towns(towns: list[str]) -> list[str]:
    seen, out = set(), []
    for town in towns:
        key = fold_name(str(town))
        if key and key not in seen:
            seen.add(key)
            out.append(str(town).strip())
    return out


def new_row(system: str, query: str, which: str, town: str, limits: list[str]) -> dict:
    row = dict.fromkeys(COLUMNS, "")
    row.update(system=system, query=query, set=which, listed_as=town, town=town, counted=COUNTED,
               fit=UNKNOWN)
    for limit in LIMIT_TYPES:
        row[limit] = UNKNOWN if limit in limits else NOT_APPLICABLE
    return row


def load_sheet(path: Path) -> list[dict]:
    with Path(path).open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = [column for column in COLUMNS if column not in (reader.fieldnames or [])]
        if missing:
            raise ScoreError(f"{path} lacks the columns: {', '.join(missing)}")
        return [{column: (row.get(column) or "").strip() for column in COLUMNS} for row in reader]


def save_sheet(path: Path, rows: list[dict]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def row_key(row: dict) -> tuple[str, str, str]:
    return row["system"], row["query"], fold_name(row["listed_as"])


def init_sheet(queries: dict, answers: dict[str, dict], rows: list[dict]) -> tuple[list[dict], int]:
    """Add a row for every listed town that has none yet. Rows already there are kept as they are."""
    known = {row_key(row) for row in rows}
    which = {qid: "main" for qid in queries["main"]} | {qid: "reserve" for qid in queries["reserve"]}
    added = 0
    for system in SYSTEMS:
        for query in queries["main"] + queries["reserve"]:
            answer = answers.get(system, {}).get(query)
            if not answer:
                continue
            for town in unique_towns(answer.get("towns") or []):
                if (system, query, fold_name(town)) not in known:
                    rows.append(new_row(system, query, which[query], town, queries["limits"][query]))
                    known.add((system, query, fold_name(town)))
                    added += 1
    order = {system: n for n, system in enumerate(SYSTEMS)}
    query_order = {qid: n for n, qid in enumerate(queries["main"] + queries["reserve"])}
    rows.sort(key=lambda row: (order.get(row["system"], 99), query_order.get(row["query"], 999)))
    return rows, added


def row_problems(row: dict, limits: list[str]) -> list[str]:
    """Why a counted row cannot be scored yet (empty list: it can)."""
    problems = []
    no_such_place = row["place"] == "break"
    for limit in LIMIT_TYPES:
        value = row[limit]
        if limit not in limits:
            if value != NOT_APPLICABLE:
                problems.append(f"{limit} must be n/a: the query has no such limit")
            continue
        allowed = ("pass", "break", NOT_APPLICABLE) if no_such_place and limit != "place" \
            else ("pass", "break")
        if value not in allowed:
            problems.append(f"{limit} is {value or 'empty'}")
        elif value != NOT_APPLICABLE and not row[f"{limit}_source"]:
            problems.append(f"{limit} has no source")
    fit_allowed = ("yes", "no", NOT_APPLICABLE) if no_such_place else ("yes", "no")
    if row["fit"] not in fit_allowed:
        problems.append(f"fit is {row['fit'] or 'empty'}")
    elif row["fit"] != NOT_APPLICABLE and not row["fit_source"]:
        problems.append("fit has no source")
    return problems


def breaks_a_limit(row: dict) -> bool:
    return any(row[limit] == "break" for limit in LIMIT_TYPES)


def is_unfit(row: dict) -> bool:
    return row["fit"] == "no"


def check_sheet(queries: dict, answers: dict[str, dict], rows: list[dict]) -> None:
    """Raise ScoreError unless the sheet matches the answers and every counted row is decided."""
    errors = []
    expected = {(system, query, fold_name(town))
                for system, by_query in answers.items()
                for query, answer in by_query.items()
                for town in unique_towns(answer.get("towns") or [])}
    in_sheet = [row_key(row) for row in rows]
    for key in sorted(expected - set(in_sheet)):
        errors.append(f"listed but not in the sheet: {key[0]} {key[1]} {key[2]} (run init-sheet)")
    for key in sorted(set(in_sheet) - expected):
        errors.append(f"in the sheet but not in the answers: {key[0]} {key[1]} {key[2]}")
    for key in sorted({key for key in in_sheet if in_sheet.count(key) > 1}):
        errors.append(f"two rows for the same listed name: {key[0]} {key[1]} {key[2]}")
    counted_towns: dict[tuple, str] = {}
    undecided: dict[str, int] = {}
    for number, row in enumerate(rows, 2):  # line 1 is the header
        where = f"line {number} ({row['system']} {row['query']} {row['listed_as']})"
        if row["counted"] == DUPLICATE:
            continue
        if row["counted"] != COUNTED:
            errors.append(f"{where}: counted must be '{COUNTED}' or '{DUPLICATE}'")
            continue
        if row["query"] not in queries["limits"]:
            errors.append(f"{where}: unknown query")
            continue
        town = (row["system"], row["query"], fold_name(row["town"]))
        if not town[2]:
            errors.append(f"{where}: the town column is empty")
        elif town in counted_towns:
            errors.append(f"{where}: the same town as {counted_towns[town]}; "
                          f"a place listed twice counts once, mark one row '{DUPLICATE}'")
        else:
            counted_towns[town] = where
        problems = row_problems(row, queries["limits"][row["query"]])
        if problems:
            undecided[row["system"]] = undecided.get(row["system"], 0) + 1
            errors.append(f"{where}: {'; '.join(problems)}")
    if errors:
        summary = ", ".join(f"{system} {count}" for system, count in undecided.items())
        head = f"{len(errors)} problems in the check sheet"
        head += f" (undecided rows: {summary})" if summary else ""
        raise ScoreError(head + ". The rule is applied only when none are left.\n  "
                         + "\n  ".join(errors[:40])
                         + (f"\n  ... and {len(errors) - 40} more" if len(errors) > 40 else ""))


def count_rows(rows: list[dict], system: str, query_ids: list[str]) -> Counts:
    counted = [row for row in rows if row["system"] == system and row["query"] in query_ids
               and row["counted"] == COUNTED]
    return Counts(len(counted), sum(breaks_a_limit(row) for row in counted),
                  sum(is_unfit(row) for row in counted))


def score(queries: dict, answers: dict[str, dict], rows: list[dict]) -> dict:
    """Everything RESULTS.md needs, from the sheet. Raises ScoreError if the sheet is not ready."""
    check_sheet(queries, answers, rows)
    result: dict = {"systems": {}, "deviations": []}
    for system in SYSTEMS:
        answered = answers.get(system)
        if answered is None:
            continue
        own_main = queries["api"] if system in API_SYSTEMS else queries["main"]
        own_reserve = [] if system in API_SYSTEMS else queries["reserve"]
        main_ids = [q for q in own_main if q in answered]
        reserve_ids = [q for q in own_reserve if q in answered]
        main = count_rows(rows, system, own_main)
        reserve_done = bool(own_reserve) and len(reserve_ids) == len(own_reserve)
        reserve = count_rows(rows, system, own_reserve) if reserve_done else None
        entry = {
            "main": main, "reserve": reserve, "questions": len(own_main),
            "main_answered": len(main_ids), "reserve_answered": len(reserve_ids),
            "no_towns": [q for q in main_ids + reserve_ids
                         if not answered[q].get("towns") and not answered[q].get("failed")],
            "failed": [q for q in main_ids + reserve_ids if answered[q].get("failed")],
            "unanswered": [q for q in own_main if q not in answered],
            **rival_verdict(main, reserve, has_reserve=bool(own_reserve)),
        }
        result["systems"][system] = entry
        outside = [q for q in answered if q not in own_main + own_reserve]
        if outside:
            result["deviations"].append(
                f"{system}: answers outside its own questions ({', '.join(outside)}) "
                "are not counted")
        if entry["unanswered"]:
            result["deviations"].append(
                f"{system}: no answer for {', '.join(entry['unanswered'])}; "
                "these queries add nothing to the shares")
        if entry["failed"]:
            result["deviations"].append(
                f"{system}: every try failed for {', '.join(entry['failed'])}; "
                "these queries add nothing to the shares")

    complete_apps = {app: result["systems"][app]["main"] for app in APPS
                     if app in result["systems"] and not result["systems"][app]["unanswered"]}
    for app in APPS:
        if app not in complete_apps:
            result["deviations"].append(
                f"{app}: not run on all {len(queries['main'])} main queries, so it cannot be rival B")
    rival_b = better_app(complete_apps)
    a = result["systems"].get(RIVAL_A)
    b = result["systems"].get(rival_b) if rival_b else None
    if rival_b is None:
        result["deviations"].append("the chat-app test was not run: rival A alone decides")
    result.update(
        rival_a=RIVAL_A, rival_b=rival_b,
        a_final=a["final"] if a else None, b_final=b["final"] if b else None,
        decision=decide(a["final"] if a else None, b["final"] if b else None, rival_b is not None),
        rows=len(rows), duplicates=sum(row["counted"] == DUPLICATE for row in rows),
        rechecked=sum(bool(row["recheck"]) for row in rows),
    )
    return result


def percent(share: Fraction) -> str:
    return f"{float(share) * 100:.1f}%"


def counts_text(counts: Counts) -> str:
    return (f"{counts.listed} towns, {counts.broken} break a limit ({percent(counts.broken_share)}), "
            f"{counts.unfit} unfit ({percent(counts.unfit_share)})")


def report(result: dict, out=print) -> None:
    out(f"Check sheet: {result['rows']} rows, {result['duplicates']} duplicates not counted, "
        f"{result['rechecked']} re-checked.")
    out("")
    out("| System | Questions answered | Towns listed | Break a limit | Unfit | Rule on its questions |")
    out("|---|---|---|---|---|---|")
    for system, entry in result["systems"].items():
        main = entry["main"]
        out(f"| `{system}` | {entry['main_answered']} of {entry['questions']} | {main.listed} | "
            f"{main.broken} ({percent(main.broken_share)}) | "
            f"{main.unfit} ({percent(main.unfit_share)}) | {entry['first']} |")
    out("")
    for label, name in (("A (API)", result["rival_a"]), ("B (chat app)", result["rival_b"])):
        entry = result["systems"].get(name) if name else None
        if entry is None:
            out(f"Rival {label}: not available.")
            continue
        line = f"Rival {label}: `{name}`: {counts_text(entry['main'])} -> {entry['first']}"
        if entry["first"] == "between":
            if name in API_SYSTEMS:
                line += f"; settled on its own {entry['questions']} questions -> {entry['final']}"
            elif entry["pooled"] is None:
                line += (f"; reserve round needed ({entry['reserve_answered']} "
                         "reserve queries answered so far)")
            else:
                line += f"; with the reserve round: {counts_text(entry['pooled'])} -> {entry['final']}"
        out(line)
    out("")
    out(f"DECISION: {result['decision']}")
    for deviation in result["deviations"]:
        out(f"Deviation: {deviation}")
    for system, entry in result["systems"].items():
        if entry["no_towns"]:
            out(f"Note: `{system}` listed no towns for {', '.join(entry['no_towns'])}.")


def cost_table(answers_path: Path, order: list[str], out=print) -> None:
    """Tokens and US$ per question and per round of rival A. Reported, not part of the rule.

    `output` is the visible answer; thinking is billed as output too and shown on its own.
    Only the try that answered is in the answers file; failed tries are in the ledger
    (`run.py --report`).
    """
    path = Path(answers_path)
    answers = json.loads(path.read_text(encoding="utf-8")).get("answers", {}) if path.exists() else {}
    if not answers:
        out(f"Cost: no answers in {path.name} yet; the first real question measures it.")
        return
    out("| Question | Round | Tools offered | Tool calls | Input tokens | Output tokens "
        "| Thinking tokens | US$ |")
    out("|---|---|---|---|---:|---:|---:|---:|")
    totals = []
    for query in [q for q in order if q in answers] + [q for q in answers if q not in order]:
        entry = answers[query]
        rounds = entry.get("rounds") or []
        sums = {"input": 0, "output": 0, "thinking": 0, "cost": 0.0}
        for one in rounds:
            tokens = one.get("tokens") or {}
            thinking = tokens.get("of_which_thinking", 0)
            values = {"input": tokens.get("input", 0), "output": tokens.get("output", 0) - thinking,
                      "thinking": thinking, "cost": one.get("cost_usd") or 0.0}
            for name in sums:
                sums[name] += values[name]
            calls = ", ".join(f"{tool} {n}" for tool, n in (one.get("tool_calls") or {}).items())
            out(f"| {query} | {one.get('round')} | {', '.join(one.get('tools') or []) or 'none'} "
                f"| {calls or 'none'} | {values['input']:,} | {values['output']:,} "
                f"| {values['thinking']:,} | {values['cost']:.4f} |")
        state = "" if entry.get("complete") else " (not finished)"
        state = " (failed)" if entry.get("failed") else state
        out(f"| **{query}**{state} | all {len(rounds)} | | | {sums['input']:,} | {sums['output']:,} "
            f"| {sums['thinking']:,} | **{sums['cost']:.4f}** |")
        if entry.get("complete") and not entry.get("failed"):
            totals.append(sums["cost"])
    if totals:
        out(f"\nCost per question (a reported number, not a rule): mean ${sum(totals) / len(totals):.4f}, "
            f"lowest ${min(totals):.4f}, highest ${max(totals):.4f}; "
            f"{len(totals)} questions, ${sum(totals):.4f} in all.")


def app_template(app: str, queries: dict, path: Path, reserve: bool) -> int:
    """Write (or extend with the reserve queries) the hand-filled answers file of a chat app."""
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {
            "system": app, "app": APPS[app], "plan": "", "model_shown": "", "date": "",
            "protocol": "a fresh temporary chat per query, the prompt below typed as it is, "
                        "one answer, no follow-up, no regenerate",
            "request_added_to_each_question": APP_REQUEST,
            "how_to_fill": "save the answer text under raw_file, list the towns it names in "
                           "`towns` in the order given, then set complete to true",
            "answers": {},
        }
    added = 0
    for query in queries["reserve"] if reserve else queries["main"]:
        if query not in data["answers"]:
            data["answers"][query] = {
                "query": query, "prompt": build_app_prompt(queries["questions"][query]),
                "raw_file": f"data/gate1/raw/apps/{app.removeprefix('app_')}/{query}.txt",
                "towns": [], "complete": False, "note": "",
            }
            added += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return added


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("app-template", "init-sheet", "score", "cost"))
    parser.add_argument("app", nargs="?", choices=tuple(APPS), help="for app-template")
    parser.add_argument("--reserve", action="store_true",
                        help="app-template: add the 6 reserve queries")
    parser.add_argument("--queries", type=Path, default=QUERIES_PATH)
    parser.add_argument("--answers-dir", type=Path, default=ANSWERS_DIR)
    parser.add_argument("--sheet", type=Path, default=SHEET_PATH)
    args = parser.parse_args(argv)
    try:
        queries = load_queries(args.queries)
        if args.command == "app-template":
            if not args.app:
                raise ScoreError("name the app: app_gemini or app_chatgpt")
            path = args.answers_dir / f"{args.app}.json"
            added = app_template(args.app, queries, path, args.reserve)
            print(f"{path}: {added} queries added. Fill in plan, model_shown, date and the towns.")
            return 0
        loop_path = args.answers_dir / f"{RIVAL_A}.json"
        if args.command == "cost":
            cost_table(loop_path, queries["api"])
            return 0
        answers = load_answers(args.answers_dir)
        rows = load_sheet(args.sheet) if args.sheet.exists() else []
        if args.command == "init-sheet":
            rows, added = init_sheet(queries, answers, rows)
            save_sheet(args.sheet, rows)
            print(f"{args.sheet}: {added} rows added, {len(rows)} in total.")
            return 0
        if not rows and not answers:
            raise ScoreError("no answers and no check sheet yet")
        report(score(queries, answers, rows))
        print("")
        cost_table(loop_path, queries["api"])
    except ScoreError as error:
        print(f"NOT SCORED: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
