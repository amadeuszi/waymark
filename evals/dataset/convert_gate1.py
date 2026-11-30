#!/usr/bin/env python3
"""Turn gate 1's 18 questions into v1 dev items.

    python3 -m evals.dataset.convert_gate1                       # print the 18 items (JSONL)
    python3 -m evals.dataset.convert_gate1 --out evals/data/v1/dev.jsonl
    python3 -m evals.dataset.convert_gate1 --check evals/data/v1/dev.jsonl   # exit 1 if it differs

Gate 1 (evals/gate1/queries.json) is read, never changed. Its 12 main questions become d01 to d12
(from q01 to q12) and its 6 reserve questions d13 to d18 (from r01 to r06). For each one:

* the limits are copied unchanged, so gate 1's checks run on them as they are;
* the date in the question becomes `{date}`, which a run fills in from a covered day;
* the fit rule comes from FIT_RULES below, written by hand from the `decided_by` text of
  queries.json and checked against gate 1's FIT dict in check_towns.py (the same Overpass filters,
  character for character, and the same keep verdicts; see tests/test_gate1_equivalence.py);
* provenance: origin `gate1:qNN`, written on 2026-11-29 by "gate 1", blind (gate 1 wrote its
  questions before any system was asked).

Standard library only.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
QUERIES_PATH = REPO / "evals" / "gate1" / "queries.json"
WRITTEN = {"on": "2026-11-29", "by": "gate 1", "blind": True}
DATE_SLOT = "{date}"

CASTLE = {"filters": ['nwr{where}["historic"="castle"]'],
          "match": {"historic": "castle", "castle_type": {"not": "manor"}}}
MAIN_LIFTS = ["chair_lift", "gondola", "cable_car", "mixed_lift"]
SKI_LIFTS = MAIN_LIFTS + ["drag_lift", "t-bar", "j-bar", "platter", "rope_tow", "magic_carpet"]

# The fit rule of each gate 1 question: Overpass filters ({where} is the town's radius or its own
# area) and the tag match, or a named lookup the grader runs in code.
FIT_RULES: dict[str, dict] = {
    "q01": {"osm": CASTLE},
    "q02": {"osm": {"filters": ['nwr{where}["heritage:operator"~"whc"]'],
                    "match": {"heritage:operator": {"has": "whc"}}},
            "lookup": "world_heritage"},
    "q03": {"osm": {"filters": ['nwr{where}["leisure"="water_park"]', 'nwr{where}["amenity"="public_bath"]'],
                    "match": [{"leisure": "water_park"}, {"amenity": "public_bath"}]}},
    "q04": {"lookup": "national_park"},
    "q05": {"osm": {"filters": ['nwr{where}["barrier"="city_wall"]', 'nwr{where}["historic"="citywalls"]'],
                    "match": [{"barrier": "city_wall"}, {"historic": "citywalls"}]}},
    "q06": {"osm": {"filters": ['nwr{where}["man_made"="tower"]["tower:type"="observation"]'],
                    "match": {"man_made": "tower", "tower:type": "observation"}}},
    "q07": {"osm": {"filters": ['way{where}["railway"="narrow_gauge"]', 'way{where}["railway"="preserved"]'],
                    "match": [{"railway": "narrow_gauge"},
                              {"railway": "preserved", "gauge": {"below": 1435}}]}},
    "q08": {"osm": {"filters": ['way{where}["natural"="water"]["name"]', 'rel{where}["natural"="water"]["name"]'],
                    "match": [{"natural": "water", "name": {"missing": False},
                               "water": {"in": ["lake", "reservoir"]}},
                              {"natural": "water", "water": {"missing": True},
                               "name": {"starts": ["jezioro", "zalew"]}}]}},
    "q09": {"osm": {"filters": ['nwr{where}["man_made"="lighthouse"]'], "match": {"man_made": "lighthouse"}}},
    "q10": {"osm": CASTLE},
    "q11": {"osm": {"filters": ['way{where}["aerialway"~"^(chair_lift|gondola|cable_car|mixed_lift)$"]'],
                    "match": {"aerialway": {"in": MAIN_LIFTS}}}},
    "q12": {"osm": {"filters": ['nwr{where}["tourism"="zoo"]'], "match": {"tourism": "zoo"}}},
    "r01": {"osm": {"filters": ['way{where}["aerialway"~"^(' + "|".join(SKI_LIFTS) + ')$"]'],
                    "match": {"aerialway": {"in": SKI_LIFTS}}}},
    "r02": {"osm": {"filters": ['nwr{where}["waterway"="waterfall"]'], "match": {"waterway": "waterfall"}}},
    "r03": {"osm": {"filters": ['nwr{where}["leisure"="water_park"]'], "match": {"leisure": "water_park"}}},
    "r04": {"osm": {"filters": ['way{where}["natural"="beach"]', 'rel{where}["natural"="beach"]',
                                'way{where}["natural"="coastline"]'],
                    "match": {"natural": {"in": ["beach", "coastline"]}},
                    "all_of": [{"what": "natural=beach area", "match": {"natural": "beach"}},
                               {"what": "natural=coastline way", "match": {"natural": "coastline"}}]},
            "notes": "Gate 1 reads 'a beach on the sea' as a natural=beach area and a natural=coastline way, "
                     "both in range: the match keeps either kind of object, and all_of asks for one of each."},
    "r05": {"osm": {"filters": ['rel{where}["route"~"^(hiking|foot)$"]'],
                    "match": {"route": {"in": ["hiking", "foot"]}}}},
    "r06": {"osm": {"filters": ['nwr{where}["historic"="castle"]', 'nwr{where}["historic"="palace"]',
                                'nwr{where}["building"="palace"]'],
                    "match": [{"historic": "castle", "castle_type": {"not": "manor"}},
                              {"historic": "palace", "castle_type": {"not": "manor"}},
                              {"building": "palace", "castle_type": {"not": "manor"}}]}},
}


def spoken_date(day: dt.date) -> str:
    """2026-12-05 -> 'Saturday 5 December 2026', the way gate 1's questions name the day."""
    return f"{day:%A} {day.day} {day:%B %Y}"


def gate1_order(queries: dict) -> list[tuple[str, dict]]:
    """(item id, gate 1 question) in gate 1's order: q01-q12 as d01-d12, then r01-r06 as d13-d18."""
    ordered = list(queries["queries"]) + list(queries.get("reserve", []))
    return [(f"d{number:02d}", question) for number, question in enumerate(ordered, start=1)]


def date_free(question: str, day: dt.date) -> str:
    named = spoken_date(day)
    if question.count(named) != 1:
        raise ValueError(f"expected {named!r} once in: {question}")
    if DATE_SLOT in question:
        raise ValueError(f"{DATE_SLOT} already in: {question}")
    return question.replace(named, DATE_SLOT)


def convert_one(item_id: str, query: dict, day: dt.date, window: str) -> dict:
    rule = copy.deepcopy(FIT_RULES[query["id"]])
    notes = rule.pop("notes", None)
    source = query["fit"]
    fit = {"what": source["what"], "source": source["source"], "within_km": source["within_km"],
           "where": source["where"], **rule}
    item = {
        "id": item_id,
        "split": "dev",
        "origin": f"gate1:{query['id']}",
        "written": dict(WRITTEN),
        "question": date_free(query["question"], day),
        "start": {"city": query["start_city"], "station": query["start_station"]},
        "depart_window": window,
        "limits": copy.deepcopy(query["limits"]),
        "fit": fit,
        "trap": False,
    }
    if notes:
        item["notes"] = notes
    return item


def convert(queries: dict) -> list[dict]:
    """Gate 1's query file -> the 18 dev items, in order."""
    day = dt.date.fromisoformat(queries["test_date"])
    pairs = gate1_order(queries)
    missing = sorted({q["id"] for _, q in pairs} ^ set(FIT_RULES))
    if missing:
        raise ValueError(f"FIT_RULES and gate 1's questions differ on: {', '.join(missing)}")
    return [convert_one(item_id, query, day, queries["window"]) for item_id, query in pairs]


def to_jsonl(items: list[dict]) -> str:
    return "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--queries", type=Path, default=QUERIES_PATH, help="gate 1's queries.json")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--out", type=Path, help="write the items to this file instead of printing them")
    target.add_argument("--check", type=Path, help="exit 1 if this file differs from a fresh conversion")
    args = parser.parse_args(argv)

    text = to_jsonl(convert(json.loads(args.queries.read_text(encoding="utf-8"))))
    if args.check:
        same = args.check.read_text(encoding="utf-8") == text
        print(f"{args.check}: {'matches' if same else 'differs from'} the conversion of {args.queries.name}")
        return 0 if same else 1
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {text.count(chr(10))} items to {args.out}")
        return 0
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
