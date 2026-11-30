"""Build evals/replay/: the stored facts the recorded answers need, and the expected summaries.

    WAYMARK_DATA_DIR=<the main checkout's data/> python3 -m evals.harness.replay_facts

For the maintainer, after gate 1's facts or answers change. It replays gate 1's four systems on dev,
grades them offline against the full facts folder (`$WAYMARK_DATA_DIR/gate1/check/`), and copies
only what the grades read: each Overpass and Wikidata answer used, and each station table cut to
the stations within STATION_KM of a place a listed name was read as (businesses' contact tags are
dropped from the copy; no grade reads them). It then grades again from the copy alone and stops if
a single grade differs. Last, it writes expected-summary.json, which
the CI replay check compares with (DESIGN.md 2.7).

The facts are open data: OpenStreetMap (ODbL) and Wikidata (CC0) answers, and station tables
computed from the public Polish rail timetable feed.
"""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

from evals.gate1 import check_towns as ct
from evals.harness import cli, paths, report
from evals.harness.graders import grade_run
from evals.harness.graders.facts import Facts, FactsCorrupt, read_station_table, read_stored, write_station_table
from evals.harness.results import RUN, RunFolder, write_whole

SYSTEMS = ("maps", "maps_loop", "app_chatgpt", "app_gemini")
STATION_KM = ct.TOWN_STATION_KM + 1.0  # the widest radius gate 1 looks for a town's stations in, plus a margin
EXPECTED = "expected-summary.json"
CONTACT_TAGS = {"email", "phone", "mobile", "fax"}  # OSM contact details: a repo copy has no use for them


def replay_runs(root: Path) -> list[RunFolder]:
    """Gate 1's four systems replayed on dev, one run folder each."""
    with contextlib.redirect_stdout(io.StringIO()):
        for system in SYSTEMS:
            if cli.main(["run", "--system", f"replay:gate1/{system}", "--split", "dev", "--results-dir", str(root)]):
                raise SystemExit(f"replaying {system} failed")
    return [RunFolder.open(root, path.name) for path in sorted(root.iterdir())]


def grade_all(runs: list[RunFolder], folder: Path) -> tuple[list[list[dict]], Facts]:
    """Grade every run offline from one facts folder; the grades, and the facts with what they read."""
    facts = Facts(folder, offline=True)
    grades = []
    for run in runs:
        items = cli.run_items(run.read_json(RUN))
        grades.append(grade_run(run, items, facts, tracing_backend="jsonl"))
    return grades, facts


def near_any(row: dict, places: list[tuple[float, float]]) -> bool:
    if not row.get("lat"):
        return False
    lat, lon = float(row["lat"]), float(row["lon"])
    return any(ct.km_between(lat, lon, plat, plon) <= STATION_KM for plat, plon in places)


def without_contacts(stored: dict) -> dict:
    """A stored Overpass answer without the contact tags of businesses (no grade reads them)."""
    for element in stored.get("answer", {}).get("elements", []):
        tags = element.get("tags")
        if tags:
            element["tags"] = {key: value for key, value in tags.items()
                               if key not in CONTACT_TAGS and not key.startswith("contact:")}
    return stored


def copy_facts(facts: Facts, target: Path) -> dict:
    """Copy what the grades read into `target`: answers whole, station tables cut to the places seen.

    Each source is read checked (a cut or broken file stops the build) and each copy written whole.
    A table keeps at least one station, since an empty one reads as cut: a station farther than
    STATION_KM from every place changes no verdict."""
    shutil.rmtree(target, ignore_errors=True)
    counts = {"answers": 0, "station_tables": 0, "stations": 0}
    for source in sorted(facts.used):
        relative = source.relative_to(facts.folder)
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == ".json":
            write_whole(destination, json.dumps(without_contacts(read_stored(source)), ensure_ascii=False))
            counts["answers"] += 1
            continue
        table = read_station_table(source)
        rows = [row for row in table if near_any(row, facts.places_seen)] or table[:1]
        write_station_table(destination, rows)
        counts["station_tables"] += 1
        counts["stations"] += len(rows)
    return counts


def main(argv: list[str] | None = None) -> int:
    try:
        return build()
    except FactsCorrupt as error:  # a cut or broken source file, named (git checkout evals/replay to undo)
        print(f"error: {error}", file=sys.stderr)
        return 2


def build() -> int:
    source = paths.facts_dir()
    if not (source / "overpass").is_dir():
        print(f"error: no facts at {source}: set WAYMARK_DATA_DIR (DESIGN.md section 6, step 0)", file=sys.stderr)
        return 2
    target = paths.REPLAY_DIR / "facts"
    with tempfile.TemporaryDirectory() as tmp:
        runs = replay_runs(Path(tmp) / "full")
        full, facts = grade_all(runs, source)
        counts = copy_facts(facts, target)
        again = replay_runs(Path(tmp) / "trimmed")
        trimmed, _ = grade_all(again, target)
        for before, after, run in zip(full, trimmed, runs):
            strip = [{**row, "run_id": None} for row in before], [{**row, "run_id": None} for row in after]
            if strip[0] != strip[1]:
                print(f"error: {run.run_id} grades differently from the trimmed facts", file=sys.stderr)
                return 1
        summaries = {}
        for run in again:
            summary = report.report_run(run)
            summaries[summary["system"]] = report.comparable(summary)
            towns = summary["towns"]
            print(f"{summary['system']}: {summary['n_answered']} answered, {towns['counted']} towns, "
                  f"{towns['ungraded']} not graded (facts not stored yet)")
    expected = {"$comment": "The replay check (DESIGN.md 2.7): run, grade --offline --facts evals/replay/facts and "
                            "report of gate 1's four systems on dev must give these summaries exactly (run_id "
                            "aside). Rebuilt by `python3 -m evals.harness.replay_facts`; a pull request that "
                            "changes it says why.",
                "summaries": summaries}
    write_whole(paths.REPLAY_DIR / EXPECTED,
                json.dumps(expected, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    print(f"{target}: {counts['answers']} stored answers, {counts['station_tables']} station tables "
          f"({counts['stations']} stations); {paths.REPLAY_DIR / EXPECTED}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
