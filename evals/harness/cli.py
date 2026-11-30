"""The command line: run, grade, report.

    python3 -m evals.harness run --system replay:gate1/maps_loop --items <file.jsonl>
    python3 -m evals.harness grade <run_id>
    python3 -m evals.harness report

`run` answers every item (k times), `grade` grades a run's answers, `report` computes the
statistics and the results table. Answering and grading are separate, so old answers can be
graded again after a grader fix without paying again (DESIGN.md section 4).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Iterator

from evals.harness.systems import RunContext, SkipItem, SystemSpecError, make_system

DEFAULT_DATE = dt.date(2026, 12, 5)  # gate 1's Saturday: its recorded answers name this day
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")


class UsageError(Exception):
    """A problem with the command line or its inputs. Safe to print."""


def spoken_date(date: dt.date) -> str:
    """2026-12-12 -> 'Saturday 12 December 2026', in English whatever the locale."""
    return f"{DAYS[date.weekday()]} {date.day} {MONTHS[date.month - 1]} {date.year}"


def fill_date(item: dict, date: dt.date) -> dict:
    """A copy of the item with `{date}` in its question filled in."""
    if "{date}" not in item.get("question", ""):
        raise UsageError(f"item {item.get('id')}: the question has no {{date}}")
    return {**item, "question": item["question"].replace("{date}", spoken_date(date))}


def read_items(path: Path) -> list[dict]:
    """Items from a JSONL file, one per line, in file order. Blank lines are skipped."""
    items = []
    with Path(path).open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError as error:
                raise UsageError(f"{path}:{number}: not JSON ({error})") from None
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                raise UsageError(f"{path}:{number}: an item must be an object with an id")
            items.append(item)
    if not items:
        raise UsageError(f"{path}: no items")
    return items


def answer_all(system, items: list[dict], date: dt.date, k: int = 1,
               **context) -> Iterator[tuple[dict, int, dict | None]]:
    """(item, repeat, answer) for every item and repeat; the answer is None when skipped."""
    for item in items:
        filled = fill_date(item, date)
        for repeat in range(1, k + 1):
            ctx = RunContext(date=date, repeat=repeat, **context)
            try:
                yield item, repeat, system.answer(filled, ctx)
            except SkipItem:
                yield item, repeat, None


def parse_date(text: str) -> dt.date:
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a date (YYYY-MM-DD): {text!r}") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m evals.harness",
                                     description="Waymark's eval harness: answer, grade, report.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="{run,grade,report}")

    run = commands.add_parser("run", help="answer every item with one system; writes a run folder")
    run.add_argument("--system", required=True,
                     help="nearest | replay:gate1/<name> | plain | command")
    run.add_argument("--items", type=Path, required=True, help="items to answer, one JSON object per line")
    run.add_argument("--date", type=parse_date, help=f"travel date (default {DEFAULT_DATE})")
    run.add_argument("--k", type=int, default=1, help="repeats per item (default 1)")
    run.set_defaults(handler=cmd_run)

    grade = commands.add_parser("grade", help="grade a run's answers; writes grades.jsonl")
    grade.add_argument("run_id")
    grade.set_defaults(handler=cmd_grade)

    report = commands.add_parser("report", help="statistics per run and the results table")
    report.add_argument("run_ids", nargs="*", help="runs to report (default: every run)")
    report.set_defaults(handler=cmd_report)
    return parser


def cmd_run(args) -> int:
    system = make_system(args.system, {})
    items = read_items(args.items)
    date = args.date or DEFAULT_DATE
    answered = skipped = 0
    for item, repeat, answer in answer_all(system, items, date, args.k):
        if answer is None:
            skipped += 1
        else:
            answered += 1
    print(f"{system.name}: {answered} answers, {skipped} skipped, {len(items)} items")
    return 0


def cmd_grade(args) -> int:
    raise UsageError("grading arrives with the graders (DESIGN.md 6.2, step 11)")


def cmd_report(args) -> int:
    raise UsageError("reports arrive with report.py (DESIGN.md 6.2, step 13)")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (UsageError, SystemSpecError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
