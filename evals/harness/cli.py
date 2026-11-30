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
import time
from pathlib import Path
from typing import Iterator

from evals.dataset.load import check_date, load_snapshot, load_split
from evals.harness import paths, report, results, tracing
from evals.harness.cost import Budget, Prices
from evals.harness.graders import GradeError, grade_run, sheet
from evals.harness.graders.facts import Facts, FactsCorrupt
from evals.harness.graders.gate1 import CELLS
from evals.harness.results import ANSWERS, GRADES, RUN, TRACES, ResultsError, RunFolder
from evals.harness.systems import (RunContext, SkipItem, SystemSpecError, answer_problems, error_answer,
                                   make_system)

DEFAULT_DATE = dt.date(2026, 12, 5)  # gate 1's Saturday: its recorded answers name this day
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")


RESULTS_HELP = "the folder of run folders (default evals/results/)"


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


def answer_all(system, items: list[dict], date: dt.date, k: int = 1, tracer=None,
               **context) -> Iterator[tuple[dict, int, dict | None]]:
    """(item, repeat, answer) for every item and repeat; the answer is None when skipped.

    A system that raises becomes an `error` answer, never a crashed run (DESIGN.md 2.5).
    """
    tracer = tracer or tracing.null_tracer()
    for item in items:
        filled = fill_date(item, date)
        for repeat in range(1, k + 1):
            ctx = RunContext(date=date, repeat=repeat, tracer=tracer, **context)
            with tracer.span("eval.item", {"eval.item.id": item["id"], "eval.repeat": repeat,
                                           "eval.system": system.name}) as span:
                started = time.monotonic()
                try:
                    answer = system.answer(filled, ctx)
                except SkipItem:
                    answer = None
                except Exception as error:  # noqa: BLE001 - any failure of a system is its answer
                    answer = error_answer(item["id"], system.name, repeat, f"{type(error).__name__}: {error}",
                                          seconds=round(time.monotonic() - started, 3))
                if answer is not None:
                    answer = checked(answer, item["id"], system.name, repeat, started)
                if answer is None:
                    span.set_attribute("eval.skipped", True)
                else:
                    span.set_attributes({"eval.skipped": False, "eval.answer.status": answer["status"],
                                         "eval.answer.towns": len(answer["towns"])})
                    if answer["status"] == "error":
                        span.set_error(answer["error"] or "error")
            yield item, repeat, answer


def dataset_record(path: Path, version: str = "file", split: str | None = None) -> dict:
    """Which items a run used: their version, split, file and sha256."""
    path = Path(path).resolve()
    try:
        shown = str(path.relative_to(paths.REPO))
    except ValueError:
        shown = path.name  # outside the repo (a private held-out folder): no absolute path is stored
    return {"version": version, "split": split or path.stem, "file": shown,
            "sha256": results.sha256_file(path)}


def run_record(run_id: str, system, *, dataset: dict, date: dt.date, k: int, seed: int,
               max_usd: float | None, created: dt.datetime) -> dict:
    """run.json: all that is needed to repeat the run (DESIGN.md 2.6). Totals come at the end."""
    return {
        "run_id": run_id,
        "created": results.iso(created),
        "git_sha": results.git_sha(),
        "git_dirty": results.git_dirty(),
        "system": {"name": system.name, "config": dict(getattr(system, "config", {}) or {})},
        "models": list(getattr(system, "models", []) or []),
        "prompt_sha256": getattr(system, "prompt_sha256", None),
        "dataset": dataset,
        "travel_date": date.isoformat(),
        "timetable_sha256": None,
        "facts_snapshot": None,
        "prices_sha256": Prices.load().sha256,
        "semconv": dict(tracing.SEMCONV),
        "k": k,
        "max_usd": max_usd,
        "seed": seed,
        "preregistered_commit": None,
        "totals": None,
    }


def execute_run(system, items: list[dict], *, dataset: dict, root: Path = paths.RESULTS_DIR,
                date: dt.date = DEFAULT_DATE, k: int = 1, seed: int = 1,
                max_usd: float | None = None, run_id: str | None = None,
                tracing_backend: str = "auto", **context) -> RunFolder:
    """Answer every item k times; write run.json, one answers.jsonl row per answer and the spans."""
    created = results.utc_now()
    record = run_record("", system, dataset=dataset, date=date, k=k, seed=seed, max_usd=max_usd,
                        created=created)
    record.update(snapshot_record(date))
    record["run_id"] = run_id or results.make_run_id(system.name, created, record["git_sha"])
    folder = RunFolder.create(root, record["run_id"])
    folder.write_json(RUN, record)
    started = time.monotonic()
    answers, skipped = [], 0
    if max_usd is not None:  # gate 1's ledger, one per run, in the ignored data folder
        context["budget"] = Budget(max_usd, paths.data_dir() / "harness" / "ledgers" / f"{record['run_id']}.jsonl")
    tracer = tracing.Tracer(folder.file(TRACES), backend=tracing_backend)
    try:
        with tracer.span("eval.run", {"eval.run.id": record["run_id"], "eval.system": system.name,
                                      "eval.split": dataset["split"], "eval.k": k}) as span:
            for item, repeat, answer in answer_all(system, items, date, k, tracer=tracer, **context):
                if answer is None:
                    skipped += 1
                    continue
                folder.append(ANSWERS, answer)
                answers.append(answer)
            record["totals"] = results.totals(answers, len(items), skipped, time.monotonic() - started)
            span.set_attributes({f"eval.totals.{key}": value for key, value in record["totals"].items()})
    finally:
        tracer.close()
    folder.write_json(RUN, record)
    return folder


def checked(answer, item_id: str, system_name: str, repeat: int, started: float) -> dict:
    """The answer if it is valid and answers this item; otherwise an `error` answer saying why."""
    problems = answer_problems(answer) if isinstance(answer, dict) else ["$: not an object"]
    if not problems and (answer["item_id"], answer["repeat"]) != (item_id, repeat):
        problems = [f"answers {answer['item_id']} repeat {answer['repeat']}, not {item_id} repeat {repeat}"]
    if not problems:
        return answer
    trace_id = answer.get("trace_id") if isinstance(answer, dict) else None
    return error_answer(item_id, system_name, repeat, "invalid answer: " + "; ".join(problems[:5]),
                        seconds=round(time.monotonic() - started, 3),
                        trace_id=trace_id if isinstance(trace_id, str) and len(trace_id) == 32 else None)


def snapshot_record(date: dt.date, root: Path = paths.DATASET_DIR) -> dict:
    """The timetable snapshot the run uses; a date it does not cover is refused."""
    snapshot = load_snapshot(root)
    try:
        check_date(snapshot, date)
    except ValueError as error:
        raise UsageError(str(error)) from None
    return {"timetable_sha256": snapshot["timetable"]["sha256"], "facts_snapshot": snapshot["facts"]["id"]}


def load_items(args) -> tuple[list[dict], dict]:
    """The items of --split (A's load_split, validated) or of --items, and their dataset record."""
    if args.split:
        root = args.data_root or paths.DATASET_DIR
        try:
            items = load_split(args.split, root)
        except (ValueError, FileNotFoundError) as error:
            raise UsageError(str(error)) from None
        return items, dataset_record(Path(root) / f"{args.split}.jsonl", Path(root).name, args.split)
    return read_items(args.items), dataset_record(args.items)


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
                     help="nearest | replay:gate1/<name> | plain | command[:<label>]")
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--split", choices=("dev", "heldout"), help="a split of dataset v1")
    source.add_argument("--items", type=Path, help="items to answer, one JSON object per line")
    run.add_argument("--data-root", type=Path, help="the split's folder (the private one for heldout)")
    run.add_argument("--date", type=parse_date, help=f"travel date (default {DEFAULT_DATE})")
    run.add_argument("--k", type=int, default=1, help="repeats per item (default 1)")
    run.add_argument("--model", help="plain: the model id")
    run.add_argument("--provider", default="google", help="plain: google, openai or openrouter (default google)")
    run.add_argument("--max-output-tokens", type=int, help="plain: output tokens allowed per call")
    run.add_argument("--command", help="command: the program to run for each item")
    run.add_argument("--max-usd", type=float, help="the most this run may spend; a paid system needs it")
    run.add_argument("--max-steps", type=int, default=20, help="step cap per answer (default 20)")
    run.add_argument("--deadline", type=float, default=300.0, help="seconds per answer (default 300)")
    run.add_argument("--seed", type=int, default=1, help="bootstrap seed, stored in run.json (default 1)")
    run.add_argument("--results-dir", type=Path, default=paths.RESULTS_DIR, help=RESULTS_HELP)
    run.set_defaults(handler=cmd_run)

    grade = commands.add_parser("grade", help="grade a run's answers; writes grades.jsonl")
    grade.add_argument("run_id", help="a run id under evals/results/, or a path to a run folder")
    grade.add_argument("--offline", action="store_true", help="never call the network; a town whose facts are not stored is left ungraded and counted")
    grade.add_argument("--facts", type=Path, help="the facts folder (default: the snapshot's, under WAYMARK_DATA_DIR)")
    grade.add_argument("--data-root", type=Path, help="the split's folder (the private one for heldout)")
    grade.add_argument("--strict", action="store_true",
                       help="exit 1 when a replay of a gate 1 system differs from gate 1's check sheet "
                            "(a cell gate 1 settled by hand is printed, not counted)")
    grade.add_argument("--results-dir", type=Path, default=paths.RESULTS_DIR, help=RESULTS_HELP)
    grade.set_defaults(handler=cmd_grade)

    report_parser = commands.add_parser("report", help="statistics per run and the results table")
    report_parser.add_argument("run_ids", nargs="*", help="graded runs to report (default: every graded run)")
    report_parser.add_argument("--expect", type=Path,
                               help="exit 1 unless the summaries match this file (the replay check: "
                                    "evals/replay/expected-summary.json)")
    report_parser.add_argument("--results-dir", type=Path, default=paths.RESULTS_DIR, help=RESULTS_HELP)
    report_parser.set_defaults(handler=cmd_report)
    return parser


def travel_date(system, asked: dt.date | None) -> dt.date:
    """The date asked for; a recording answers only for the date it was recorded on."""
    fixed = getattr(system, "fixed_date", None)
    if fixed and asked and asked != fixed:
        raise UsageError(f"{system.name} was recorded for {fixed}; it cannot answer for {asked}")
    return asked or fixed or DEFAULT_DATE


def cmd_run(args) -> int:
    if args.k < 1:
        raise UsageError("--k must be 1 or more")
    system = make_system(args.system, {"model": args.model, "provider": args.provider,
                                       "max_output_tokens": args.max_output_tokens, "command": args.command})
    if getattr(system, "recorded", False) and args.k > 1:
        raise UsageError(f"{system.name} is a recording: every repeat would be the same answer, so pass^k would "
                         "only repeat pass^1; run it with --k 1")
    if getattr(system, "paid", False) and args.max_usd is None:
        raise UsageError(f"{system.name} makes paid model calls: give the run a budget with --max-usd")
    items, dataset = load_items(args)
    folder = execute_run(system, items, dataset=dataset, root=args.results_dir,
                         date=travel_date(system, args.date), k=args.k, seed=args.seed, max_usd=args.max_usd,
                         max_steps=args.max_steps, deadline_seconds=args.deadline)
    total = folder.read_json(RUN)["totals"]
    print(f"{folder.run_id}: {total['answers']} answers ({total['ok']} ok, {total['no_answer']} no answer, "
          f"{total['error']} error), {total['skipped']} skipped, of {total['items']} items x {args.k}")
    print(f"  {folder.path}")
    if total["error"] and total["error"] == total["answers"]:
        print(f"warning: every answer is an error, so the system did not run; the first: "
              f"{folder.rows(ANSWERS)[0]['error']}", file=sys.stderr)
    return 0


def run_items(record: dict, data_root: Path | None = None) -> dict[str, dict]:
    """The items a run answered, by id, read again from the dataset it names."""
    dataset = record["dataset"]
    if dataset["version"] == "v1":
        path = Path(data_root or paths.DATASET_DIR) / f"{dataset['split']}.jsonl"
    else:
        path = Path(data_root) / Path(dataset["file"]).name if data_root else paths.REPO / dataset["file"]
    try:
        items = load_split(dataset["split"], path.parent) if dataset["version"] == "v1" else read_items(path)
    except (ValueError, FileNotFoundError) as error:
        hint = ("" if data_root or path.is_file() else
                f"; a run whose items came from outside the repo (only the file name is stored) needs "
                f"--data-root <the folder holding {path.name}>")
        raise UsageError(f"cannot read the run's items: {error}{hint}") from None
    if path.is_file() and results.sha256_file(path) != dataset["sha256"]:
        print(f"warning: {path.name} changed since the run (sha256 differs)", file=sys.stderr)
    return {item["id"]: item for item in items}


def run_facts(args) -> Facts:
    """The facts folder the grade reads: --facts, else the snapshot's under WAYMARK_DATA_DIR.

    It must exist, and offline it must hold stored facts: a wrong path stops the grade, never
    leaves every town ungraded as if the facts were simply not fetched yet."""
    snapshot = load_snapshot(paths.DATASET_DIR)
    gtfs = paths.data_dir() / snapshot["timetable"]["file"]
    folder = Path(args.facts) if args.facts else paths.data_dir() / snapshot["facts"]["folder"]
    where = ("--facts" if args.facts else "the snapshot's facts folder under WAYMARK_DATA_DIR: set it as DESIGN.md "
             "section 6, step 0 says, or pass --facts")
    if not folder.is_dir():
        raise UsageError(f"no facts folder at {folder} ({where})")
    if args.offline and not any((folder / "overpass").glob("*.json")):
        raise UsageError(f"--offline needs stored facts, and {folder} holds none (no overpass/*.json; {where})")
    return Facts(folder, offline=args.offline, gtfs=gtfs)


def plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def check_against_sheet(record: dict, rows: list[dict], items: dict[str, dict]) -> list[str]:
    """For a replay of a gate 1 system: every difference from gate 1's decided check-sheet rows.

    The cells gate 1 settled by hand that code decides otherwise are printed too, after the
    differences, but are not returned: `--strict` passes on them (graders/sheet.py)."""
    system = sheet.sheet_system(record["system"]["name"])
    if system is None or not sheet.SHEET_PATH.is_file():
        return []
    reference = sheet.load_decided(system)
    found = sheet.compare(rows, items, reference)
    strict = sheet.differences(found)
    by_hand = [mismatch for mismatch in found if mismatch.by_hand]
    extra = f"; {plural(len(by_hand), 'cell')} settled by hand there, decided otherwise by code here" if by_hand else ""
    print(f"gate 1's check sheet: {plural(len(reference), 'decided row')} for {system}, "
          f"{plural(len(strict), 'difference')}{extra}")
    for mismatch in strict + by_hand:
        print(f"  {mismatch}")
    return [str(mismatch) for mismatch in strict]


def cmd_grade(args) -> int:
    folder = RunFolder.open(args.results_dir, args.run_id)
    record = folder.read_json(RUN)
    items = run_items(record, args.data_root)
    rows = grade_run(folder, items, run_facts(args))
    towns = [row for row in rows if row["kind"] == "town"]
    ungraded = [row for row in towns if not row["graded"]]
    unknown = [row for row in towns if row["graded"] and "unknown" in (row[cell] for cell in CELLS)]
    print(f"{folder.run_id}: {len(towns)} towns, {len(towns) - len(ungraded)} graded, "
          f"{sum(bool(r['failures']) for r in towns)} with a failure, {len(unknown)} with a cell left unknown")
    if ungraded:
        failed = sum(row["place_value"].startswith("not graded: lookup failed") for row in ungraded)
        causes = ([f"{len(ungraded) - failed} with facts not stored{' (offline)' if args.offline else ''}"]
                  if failed < len(ungraded) else [])
        causes += [f"{failed} whose lookup failed (network or service trouble)"] if failed else []
        print(f"warning: {len(ungraded)} towns not graded ({'; '.join(causes)}); they are left out of the "
              "shares and counted", file=sys.stderr)
    differences = check_against_sheet(record, rows, items)
    return 1 if differences and args.strict else 0


def cmd_report(args) -> int:
    if args.run_ids:
        folders = [RunFolder.open(args.results_dir, run_id) for run_id in args.run_ids]
    else:
        folders = [folder for folder in results.list_runs(args.results_dir) if folder.has(GRADES)]
        if not folders:
            raise UsageError(f"no graded run under {args.results_dir}: run `grade <run_id>` first")
    summaries = [report.summarize_folder(folder) for folder in folders]  # all checked before any is written
    for folder, summary in zip(folders, summaries):
        report.write_summary(folder, summary)
        print(f"{folder.run_id}: {report.headline(summary)}")
    print(f"table: {report.write_table(args.results_dir)}")
    failed = [(folder, summary) for folder, summary in zip(folders, summaries) if report.all_errors(summary)]
    for folder, summary in failed:  # reported as they are (Answered says it), but never read as a score
        print(f"warning: {folder.run_id}: every answer is an error ({summary['answers']['error']}), so the system "
              f"did not run and its shares measure nothing of it; the first: {folder.rows(ANSWERS)[0]['error']}",
              file=sys.stderr)
    if args.expect:
        try:
            expected = json.loads(args.expect.read_text(encoding="utf-8"))["summaries"]
        except (OSError, ValueError, KeyError) as error:
            raise UsageError(f"cannot read the expected summaries {args.expect}: {error}") from None
        found = report.check_expected(summaries, expected)
        for line in found:
            print(f"  {line}")
        print(f"replay check: {'FAILED, ' + str(len(found)) + ' differences' if found else 'the summaries match'} "
              f"({args.expect})")
        return 1 if found or failed else 0
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except (UsageError, SystemSpecError, ResultsError, GradeError, FactsCorrupt) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
