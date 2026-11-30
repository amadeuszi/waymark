#!/usr/bin/env python3
"""Check split files: the item schema, plus what a schema cannot say.

    python3 -m evals.dataset.validate evals/data/v1/dev.jsonl
    python3 -m evals.dataset.validate "$WAYMARK_HELDOUT_DIR/heldout.jsonl"

Exit 0 when every file is valid, 1 when any problem is found (one line each, as
`file:line: field: problem`), 2 when a file cannot be read.

A held-out file (named heldout.jsonl, checked with --split heldout, or holding only items whose split is
"heldout", whatever its name) must also be the file whose sha256 the
repo commits in evals/data/v1/heldout.sha256: an edited or swapped copy is a problem.

Beyond the schema (evals/schema/item.schema.json):

* a file holds at least one item (an empty or blank-only file is a problem, never "0 items valid");
* ids are unique in a file, and their letter matches the split (d = dev, h = heldout);
* the split matches the file (dev.jsonl holds dev items, heldout.jsonl held-out items);
* a held-out item is new: gate 1's questions are public, so none may come back as held-out;
* `{date}` appears exactly once in the question; the date the item was written is a real day;
* the departure window is a real window (start before end, hours 00-23);
* each limit type appears at most once, `place` and `train_time` are always there, each limit has
  the fields its type needs and no field of another type, and a direct-train question asks
  train_time for direct trains only;
* each Overpass filter holds `{where}` exactly once;
* `fit.within_km` is the radius the `where` text names and the radius gate 1's fit check looks in
  (5 km for a national-park lookup, 3 km otherwise), so the text a model reads and the grader agree;
* each `all_of` part can be fetched by a filter and kept by the item's `match` (a part no object can
  satisfy would make every place a non-fit, or hide a typo).
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

from .fit_rule import fit_matches
from .jsonschema_lite import validate as schema_problems

__all__ = ["HELDOUT_HASH_PATH", "SPLITS", "check_file", "gate1_radius_km", "check_items", "heldout_hash_problem", "read_jsonl"]

REPO = Path(__file__).resolve().parents[2]
ITEM_SCHEMA_PATH = REPO / "evals" / "schema" / "item.schema.json"
HELDOUT_HASH_PATH = REPO / "evals" / "data" / "v1" / "heldout.sha256"
SPLITS = ("dev", "heldout")
ID_LETTER = {"dev": "d", "heldout": "h"}
DATE_SLOT = "{date}"
WHERE_SLOT = "{where}"
REQUIRED_LIMITS = ("place", "train_time")

# The fields each limit type needs, and every type-specific field (gate 1's shapes).
LIMIT_NEEDS = {
    "place": (),
    "region": ("name",),
    "population": ("under",),
    "no_car": ("station_within_km",),
    "train_time": ("max_minutes", "passes_up_to_minutes", "direct_only", "station_within_km"),
    "direct_train": (),
}
COMMON_LIMIT_FIELDS = {"type", "rule", "source"}
WINDOW = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")


def read_jsonl(path: Path) -> tuple[list[tuple[int, object]], list[str]]:
    """(line number, value) for every non-blank line, and a problem for each line that is not JSON."""
    lines, problems = [], []
    with Path(path).open(encoding="utf-8") as handle:
        for number, text in enumerate(handle, start=1):
            if not text.strip():
                continue
            try:
                lines.append((number, json.loads(text)))
            except json.JSONDecodeError as error:
                problems.append(f"{path}:{number}: item: not valid JSON ({error.msg}, column {error.colno})")
    return lines, problems


def check_file(path: Path, split: str | None = None, *, check_hash: bool = False) -> tuple[list[dict], list[str]]:
    """The items of one file and every problem found. `split` defaults to the file's name when it is
    dev.jsonl or heldout.jsonl; otherwise each item's own split is used.

    With `check_hash`, a held-out file must also match the sha256 the repo commits (validate.py and
    load_split ask for it; trap_check.py does not, so a new held-out file passes its trap check before
    its hash is committed)."""
    path = Path(path)
    if split is None and path.stem in SPLITS:
        split = path.stem
    lines, problems = read_jsonl(path)
    if not lines and not problems:
        problems.append(f"{path}: item: no items (the file is empty or blank)")
    problems += check_items(path, lines, split)
    # a held-out file is recognised by its name, by the split asked for, or by what its items say
    held_out = split == "heldout" or (split is None and bool(lines) and all(
        isinstance(item, dict) and item.get("split") == "heldout" for _, item in lines))
    if check_hash and held_out and (problem := heldout_hash_problem(path)):
        problems.insert(0, problem)
    return [item for _, item in lines], problems


def heldout_hash_problem(path: Path) -> str | None:
    """None when `path` is the held-out file whose sha256 the repo commits (HELDOUT_HASH_PATH);
    otherwise the problem, naming the file and both hashes."""
    committed = HELDOUT_HASH_PATH
    shown = committed.relative_to(REPO) if committed.is_relative_to(REPO) else committed
    try:
        expected = committed.read_text(encoding="utf-8").split()[0]
    except (OSError, IndexError):
        return f"{path}: sha256: no committed hash to check against in {shown}"
    actual = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if actual == expected:
        return None
    return (f"{path}: sha256: the file hashes to {actual}, but {shown} commits {expected}: this is not the "
            f"committed held-out file (if the change is meant, run trap_check.py, then commit the new hash)")


def check_items(path: Path, lines: list[tuple[int, object]], split: str | None = None) -> list[str]:
    schema = json.loads(ITEM_SCHEMA_PATH.read_text(encoding="utf-8"))
    problems: list[str] = []
    seen: dict[str, int] = {}
    for line, item in lines:
        found = [_field(message) for message in schema_problems(item, schema)]
        if isinstance(item, dict):
            found += _id_problems(item, split, seen, line)
            found += _text_problems(item)
            found += _limit_problems(item.get("limits"))
            found += _fit_problems(item.get("fit"))
        problems += [f"{path}:{line}: {problem}" for problem in found]
    return problems


# ---- the checks -------------------------------------------------------------------------------

def _id_problems(item: dict, split: str | None, seen: dict[str, int], line: int) -> list[str]:
    out = []
    item_id, item_split = item.get("id"), item.get("split")
    if split is not None and item_split is not None and item_split != split:
        out.append(f"split: {item_split!r} in the {split} file")
    expected = split or item_split
    if isinstance(item_id, str):
        if item_id in seen:
            out.append(f"id: {item_id!r} again (first on line {seen[item_id]})")
        else:
            seen[item_id] = line
        if expected in ID_LETTER and not item_id.startswith(ID_LETTER[expected]):
            out.append(f"id: {item_id!r} in the {expected} split must start with {ID_LETTER[expected]!r}")
    if expected == "heldout" and item.get("origin") not in (None, "new"):
        out.append(f"origin: {item['origin']!r}; a held-out item must be new (gate 1's questions are public)")
    return out


def _text_problems(item: dict) -> list[str]:
    out = []
    question = item.get("question")
    if isinstance(question, str) and question.count(DATE_SLOT) > 1:
        out.append(f"question: {DATE_SLOT} appears {question.count(DATE_SLOT)} times, once is allowed")
    written = item.get("written")
    if isinstance(written, dict) and isinstance(written.get("on"), str):
        try:
            dt.date.fromisoformat(written["on"])
        except ValueError:
            out.append(f"written.on: {written['on']!r} is not a real date")
    window = item.get("depart_window")
    if isinstance(window, str) and (match := WINDOW.match(window)):
        start_h, start_m, end_h, end_m = (int(group) for group in match.groups())
        if start_h > 23 or end_h > 23:
            out.append(f"depart_window: {window!r} has an hour past 23")
        elif (start_h, start_m) >= (end_h, end_m):
            out.append(f"depart_window: {window!r} must start before it ends")
    return out


def _limit_problems(limits: object) -> list[str]:
    if not isinstance(limits, list):
        return []
    out = []
    types = [limit.get("type") for limit in limits if isinstance(limit, dict)]
    for kind in REQUIRED_LIMITS:
        if kind not in types:
            out.append(f"limits: no {kind!r} limit; every item needs one")
    for kind in sorted({t for t in types if isinstance(t, str) and types.count(t) > 1}):
        out.append(f"limits: {kind!r} appears {types.count(kind)} times, once is allowed")
    typed_fields = {field for needs in LIMIT_NEEDS.values() for field in needs}
    for index, limit in enumerate(limits):
        if not isinstance(limit, dict) or limit.get("type") not in LIMIT_NEEDS:
            continue  # the schema reports it
        needs = LIMIT_NEEDS[limit["type"]]
        for field in needs:
            if field not in limit:
                out.append(f"limits[{index}].{field}: a {limit['type']} limit needs it")
        for field in sorted(set(limit) - COMMON_LIMIT_FIELDS - set(needs)):
            if field in typed_fields:
                out.append(f"limits[{index}].{field}: not used by a {limit['type']} limit")
        if limit["type"] == "train_time" and {"max_minutes", "passes_up_to_minutes"} <= set(limit):
            if _number(limit["passes_up_to_minutes"]) and _number(limit["max_minutes"]) \
                    and limit["passes_up_to_minutes"] < limit["max_minutes"]:
                out.append(f"limits[{index}].passes_up_to_minutes: below max_minutes")
    train = next((l for l in limits if isinstance(l, dict) and l.get("type") == "train_time"), None)
    if "direct_train" in types and train is not None and train.get("direct_only") is False:
        index = limits.index(train)
        out.append(f"limits[{index}].direct_only: false, but the item has a direct_train limit")
    return out


def gate1_radius_km(fit: dict) -> float:
    """The radius gate 1's fit_objects looks in: 5 km for a national park, 3 km for everything else
    (its Overpass `around:3000` and whs_near's default). It is fixed in gate 1's code."""
    return 5.0 if fit.get("lookup") == "national_park" else 3.0


def _radius_problems(fit: dict) -> list[str]:
    within = fit.get("within_km")
    if not _number(within) or within <= 0:
        return []  # the schema reports it
    out = []
    named = {float(km) for km in re.findall(r"(\d+(?:\.\d+)?)\s*km\b", fit.get("where") or "")}
    if named and named != {float(within)}:
        out.append(f"fit.within_km: {within!r}, but fit.where says "
                   f"{' and '.join(f'{km:g} km' for km in sorted(named))}")
    if float(within) != gate1_radius_km(fit):
        out.append(f"fit.within_km: {within!r}, but gate 1's check looks {gate1_radius_km(fit):g} km "
                   f"around a town for this kind of rule")
    return out


def _fit_problems(fit: object) -> list[str]:
    if not isinstance(fit, dict):
        return []
    out = _radius_problems(fit)
    if not isinstance(fit.get("osm"), dict):
        return out
    for index, text in enumerate(fit["osm"].get("filters") or []):
        if isinstance(text, str) and text.count(WHERE_SLOT) > 1:
            out.append(f"fit.osm.filters[{index}]: {WHERE_SLOT} appears {text.count(WHERE_SLOT)} times, "
                       f"once is allowed")
    return out + _all_of_problems(fit["osm"])


FILTER_TAG = re.compile(r'\[\s*(!?)\s*"([^"]+)"\s*(?:(!?[=~])\s*"([^"]*)"\s*)?\]')


def _filter_fetches(text: str, tags: dict[str, str]) -> bool:
    """Could the Overpass filter `text` (e.g. `way{where}["natural"="beach"]`) return an object with `tags`?
    Only the tag tests (`["k"="v"]`, `!=`, `~`, `!~`, `["k"]`, `[!"k"]`) are read."""
    for negate, key, operator, value in FILTER_TAG.findall(text):
        have = tags.get(key)
        if operator == "=":
            ok = have == value
        elif operator == "!=":
            ok = have != value
        elif operator == "~":
            ok = have is not None and re.search(value, have) is not None
        elif operator == "!~":
            ok = have is None or re.search(value, have) is None
        else:
            ok = have is not None
        if negate:
            ok = have is None
        if not ok:
            return False
    return True


def _samples(match: object) -> list[dict[str, str]]:
    """Tag sets that satisfy `match` (one candidate per alternative and per value of an `in` list)."""
    out = []
    for one in match if isinstance(match, list) else [match]:
        sets: list[dict[str, str]] = [{}]
        for key, condition in one.items():
            if isinstance(condition, str):
                values = [condition]
            elif "in" in condition:
                values = list(condition["in"])
            elif "has" in condition:
                values = [condition["has"]]
            elif "starts" in condition:
                values = [text + "x" for text in condition["starts"]]
            elif "below" in condition:
                values = ["0"]
            elif condition.get("missing") is False:
                values = ["x"]
            else:  # not, missing:true: the tag is simply left off
                values = [None]
            sets = [dict(tags, **({key: value} if value is not None else {})) for tags in sets for value in values]
        out += sets
    return out


def _all_of_problems(osm: dict) -> list[str]:
    parts, match = osm.get("all_of"), osm.get("match")
    if not isinstance(parts, list) or not match:
        return []
    out = []
    filters = [f for f in osm.get("filters") or [] if isinstance(f, str)]
    for index, part in enumerate(parts):
        try:
            samples = _samples(part["match"])
            fetched = [tags for tags in samples if any(_filter_fetches(f, tags) for f in filters)]
            kept = [tags for tags in samples if fit_matches(match, tags)]
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # a match this file cannot read: the schema or fit_matches reports it
        name = f"fit.osm.all_of[{index}]"
        if not fetched:
            out.append(f"{name}: no filter fetches objects of {part.get('what')!r} ({part['match']})")
        if not kept:
            out.append(f"{name}: the item's match never keeps objects of {part.get('what')!r} ({part['match']})")
    return out


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _field(message: str) -> str:
    """'$.limits[0].max_minutes: …' -> 'limits[0].max_minutes: …'; '$: …' -> 'item: …'."""
    if message.startswith("$."):
        return message[2:]
    if message.startswith("$["):
        return message[1:]
    return "item" + message[1:] if message.startswith("$") else message


# ---- command line -----------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("files", nargs="+", type=Path, help="split files (JSONL), e.g. evals/data/v1/dev.jsonl")
    parser.add_argument("--split", choices=SPLITS, help="the split every file holds (default: from the file name)")
    args = parser.parse_args(argv)

    status = 0
    for path in args.files:
        try:
            items, problems = check_file(path, args.split, check_hash=True)
        except (OSError, UnicodeDecodeError) as error:
            print(f"{path}: cannot read: {error}", file=sys.stderr)
            return 2
        for problem in problems:
            print(problem)
        if problems:
            status = 1
            print(f"{path}: {len(problems)} problem(s) in {len(items)} item(s)", file=sys.stderr)
        else:
            traps = sum(isinstance(i, dict) and i.get("trap") is True for i in items)
            print(f"{path}: {len(items)} items valid ({traps} trap(s))")
    return status


if __name__ == "__main__":
    sys.exit(main())
