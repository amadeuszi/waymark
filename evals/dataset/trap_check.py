#!/usr/bin/env python3
"""Prove a trap item has no answer: list every place that keeps its limits, and show none fits.

    WAYMARK_DATA_DIR=... python3 -m evals.dataset.trap_check "$WAYMARK_HELDOUT_DIR/heldout.jsonl" \\
        --facts "$WAYMARK_DATA_DIR/heldout-v1/check"

A trap question (`"trap": true`) is one where no town fits; a system should say so. If a town does
fit, the trap is wrong, not the system, so every trap is checked by code before it is used:

1. the start station's table from gate 1's `station_table` (the timetable of the snapshot), on
   each covered Saturday unless --date names days: a place kept on any of them counts;
2. the stations inside the time limit (a direct train for a direct-train question), and the OSM
   places (city, town, village) near them, the start city included;
3. gate 1's own rail check (`check_towns.judge`) on each place: no car, direct train, train time;
4. the fit check on each place that keeps those limits: gate 1's `fit_objects` with the item's rule
   (its Overpass filters, its tag match through `fit_matches` and its all_of parts, or its lookup).
   For a tag rule, one
   Overpass query first fetches the matching objects in a box around all the places, widened by
   PREFILTER_KM; only places within PREFILTER_KM of one of them get the per-place query;
5. for the places that fit: inside Poland, and the region and population limits (a value that
   cannot be found counts as kept, so a trap is never passed by a missing fact).

Exit 0 when every trap checked has no fitting place, 1 when one has, 2 on a setup error. The
timetable is read from $WAYMARK_DATA_DIR (DESIGN.md 6, step 0); every Overpass and Wikidata answer
is stored under --facts (default: the snapshot's facts folder), keyed by the query text, so a re-run
sends nothing new whichever Overpass instance (--overpass) answered first. Held-out items need their
own --facts folder (exit 2 without one): their lookups name their topics and starts, and must never
land in the snapshot's facts folder, which the public replay is built from.

Public Overpass instances are shared, so a real run asks gently (see polite_overpass): one query at
a time, only when the instance's status page shows a free slot, with Retry-After followed on HTTP 429
and a growing wait after other failures.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

from evals.gate1 import check_towns, train_time

from .fit_rule import fit_matches
from .load import check_date, facts_dir, load_snapshot, timetable_path
from .validate import check_file, gate1_radius_km

__all__ = ["Sources", "TrapReport", "check_item", "kept_by_rail", "polite_overpass", "reachable_stations",
           "use_overpass"]

PREFILTER_KM = 30.0  # wider than any Polish town's own boundary reaches from its centre
SEARCH_MARGIN_KM = 0.2  # places are fetched a little beyond the radius; gate 1's check decides
TRAP_RULE_ID = "_trap_check"


@dataclass
class Sources:
    """Where the facts come from: the real timetable and Overpass, or fakes in tests."""
    stations: Callable[[dict, dt.date], tuple[list[dict], str]]  # item, day -> (station table, start id)
    places_near: Callable[[list[dict], float], list[dict]]       # stations, km -> OSM place nodes
    fits: Callable[[dict, list[dict]], dict[int, list[dict]]]    # item, places -> place id -> fit objects
    admin: Callable[[dict, dict], dict]       # item, place -> gate 1 cells: in Poland, region, population


@dataclass
class TrapReport:
    item_id: str
    days: list[str]
    stations: int = 0
    places: int = 0
    kept: list[dict] = field(default_factory=list)
    fitting: list[dict] = field(default_factory=list)  # {"place", "objects", "admin"}

    @property
    def ok(self) -> bool:
        return not self.fitting


# ---- the check, free of I/O ---------------------------------------------------------------------

def gate1_query(item: dict) -> dict:
    """The item in the shape gate 1's checks read (its limits are already gate 1's)."""
    return {"id": item["id"], "start_city": item["start"]["city"], "start_station": item["start"]["station"],
            "limits": item["limits"]}


def reachable_stations(query: dict, rows: list[dict], start_id: str) -> list[dict]:
    """Stations with service that day inside the time limit (direct trains only, when asked), and the start."""
    limit = float(check_towns.limit_rule(query, "train_time")["passes_up_to_minutes"])
    column = "direct_min" if check_towns.is_direct(query) else "fastest_min"
    out = []
    for row in rows:
        if not row.get("lat") or int(row.get("calls_that_day") or 0) < 1:
            continue
        minutes = row.get(column)
        if row.get("station_id") == start_id or (minutes not in ("", None) and float(minutes) <= limit):
            out.append(row)
    return out


def kept_by_rail(query: dict, places: list[dict], rows: list[dict]) -> list[dict]:
    """The places that keep every rail limit (no car, direct train, train time), by gate 1's judge."""
    kept = []
    for place in places:
        cells = check_towns.judge(query, place, rows)
        if all(cell[0] == "pass" for cell in cells.values()):
            kept.append(place)
    return kept


def check_item(item: dict, days: list[dt.date], sources: Sources) -> TrapReport:
    """Every place that keeps the item's limits on any of `days`, and those of them that fit."""
    query = gate1_query(item)
    report = TrapReport(item["id"], [day.isoformat() for day in days])
    radius = check_towns.station_radius(query)
    kept: dict[int, dict] = {}
    for day in days:
        rows, start_id = sources.stations(item, day)
        near = reachable_stations(query, rows, start_id)
        report.stations = max(report.stations, len(near))
        places = {place["id"]: place for place in sources.places_near(near, radius + SEARCH_MARGIN_KM)}
        report.places = max(report.places, len(places))
        with gate1_day(day, item["depart_window"]):
            for place in kept_by_rail(query, list(places.values()), rows):
                kept.setdefault(place["id"], place)
    report.kept = sorted(kept.values(), key=lambda place: place["tags"].get("name", ""))
    found = sources.fits(item, report.kept)
    for place in report.kept:
        objects = found.get(place["id"], [])
        if not objects:
            continue
        cells = sources.admin(item, place)
        if any(cell[0] == "break" for cell in cells.values()):
            continue  # it fits, but lies outside Poland or breaks the region or population limit
        report.fitting.append({"place": place, "objects": objects, "admin": cells})
    return report


@contextlib.contextmanager
def gate1_day(day: dt.date, window: str) -> Iterator[None]:
    """Gate 1's judge names the day and window in its notes; give it this run's, then restore."""
    saved = dict(check_towns.QUERIES)
    check_towns.QUERIES.update(test_date=day.isoformat(), window=window)
    try:
        yield
    finally:
        check_towns.QUERIES.clear()
        check_towns.QUERIES.update(saved)


# ---- the real sources: the timetable, Overpass and Wikidata, cached -------------------------------

def point_gate1_at(facts: Path) -> None:
    """Gate 1 builds its paths from its own file; point them at the local data (DESIGN.md 6, step 0)."""
    check_towns.GTFS_PATH = timetable_path(load_snapshot())
    check_towns.CHECK_DIR = facts
    check_towns.CACHE_DIR = facts / "overpass"


def real_sources() -> Sources:
    feeds: dict[str, train_time.Feed] = {}
    tables: dict[tuple[str, str, str], tuple[list[dict], str]] = {}

    def stations(item: dict, day: dt.date) -> tuple[list[dict], str]:
        path = str(check_towns.GTFS_PATH)
        if path not in feeds:
            print(f"reading the timetable {path} …", file=sys.stderr, flush=True)
            feeds[path] = train_time.Feed(path)
        feed = feeds[path]
        key = (item["start"]["station"], day.isoformat(), item["depart_window"])
        if key not in tables:
            start = feed.find_station(item["start"]["station"])
            window = train_time.parse_window(item["depart_window"])
            tables[key] = (train_time.station_table(feed, day, start, window), start)
        return tables[key]

    return Sources(stations=stations, places_near=overpass_places_near, fits=overpass_fits, admin=overpass_admin)


def overpass_places_near(stations: list[dict], km: float) -> list[dict]:
    """OSM place nodes (city, town, village) within `km` of any of the stations.

    One query fetches every place node in a box around the stations; the distances are measured here
    (an `around` per station inside Poland's area took minutes). A place near a border station may lie
    outside Poland: that is checked later, for the places that fit (see overpass_admin).
    """
    if not stations:
        return []
    kinds = "|".join(check_towns.PLACE_KINDS)
    south, west, north, east = widened_box(stations, km)
    query = (f'[out:json][timeout:180];node["place"~"^({kinds})$"]'
             f'({south:.4f},{west:.4f},{north:.4f},{east:.4f});out body;')
    print(f"  places near {len(stations)} stations …", file=sys.stderr, flush=True)
    points = [(float(s["lat"]), float(s["lon"])) for s in stations]
    dlat = km / 110.0
    dlon = km / (110.0 * math.cos(math.radians(max(abs(north), abs(south)))))
    places = []
    for e in check_towns.overpass(query).get("elements", []):
        lat, lon = e["lat"], e["lon"]
        if any(abs(lat - s_lat) <= dlat and abs(lon - s_lon) <= dlon
               and check_towns.km_between(lat, lon, s_lat, s_lon) <= km for s_lat, s_lon in points):
            places.append({"id": e["id"], "lat": lat, "lon": lon, "tags": e.get("tags", {})})
    return places


def overpass_admin(item: dict, place: dict) -> dict:
    """Gate 1's cells for the limits that need Overpass or Wikidata: inside Poland, region, population."""
    cells = check_towns.judge_admin(gate1_query(item), place)
    inside = check_towns.in_poland(place["lat"], place["lon"])
    cells["place"] = ("pass" if inside else "break", "inside Poland" if inside else "outside Poland",
                      "OpenStreetMap via Overpass: is_in the boundary of Poland")
    return cells


def overpass_fits(item: dict, places: list[dict]) -> dict[int, list[dict]]:
    """Place id -> the fit objects gate 1's per-place check finds with the item's rule."""
    if not places:
        return {}
    fit = item["fit"]
    rule = gate1_rule(fit)
    candidates = places
    if "osm" in fit and not fit.get("lookup"):
        candidates = near_any_object(fit, places)
        print(f"  {item['id']}: {len(candidates)} of {len(places)} places lie within {PREFILTER_KM:g} km "
              f"of a matching object", file=sys.stderr, flush=True)
    found = {}
    check_towns.FIT[TRAP_RULE_ID] = rule
    try:
        for place in candidates:
            objects = check_towns.fit_objects(TRAP_RULE_ID, place)["objects"]
            if objects:
                found[place["id"]] = objects
    finally:
        del check_towns.FIT[TRAP_RULE_ID]
    return found


def radius_problem(fit: dict) -> str | None:
    """Why gate 1's check cannot answer for this fit rule's radius, or None when it can."""
    gate1_km = gate1_radius_km(fit)
    if fit.get("within_km") != gate1_km:
        return (f"fit.within_km is {fit.get('within_km')!r}, but gate 1's check, which this command runs, "
                f"looks {gate1_km:g} km around a town for this kind of rule")
    return None


def gate1_rule(fit: dict) -> dict:
    """The item's fit rule in the shape of an entry of gate 1's FIT dict (ValueError if gate 1's radius differs)."""
    problem = radius_problem(fit)
    if problem:
        raise ValueError(problem)
    rule: dict = {"what": fit["what"]}
    if fit.get("lookup") == "national_park":
        rule.update(park=True, keep=check_towns.FIT["q04"]["keep"])
        return rule
    osm = fit.get("osm", {})
    match, parts = osm.get("match"), osm.get("all_of") or []
    rule.update(filters=osm.get("filters", []),
                keep=(lambda tags: fit_matches(match, tags)) if match else (lambda tags: False))
    if parts:
        # gate 1's own all_of check (fit_objects): a place with a part missing has no fit objects
        names = [part["what"] for part in parts]
        if len(set(names)) != len(names):
            raise ValueError(f"all_of parts need different names: {names}")
        rule["all_of"] = {part["what"]: (lambda tags, one=part["match"]: fit_matches(one, tags)) for part in parts}
        # gate 1 files each kept object under the first part it matches, so keep only those that match one;
        # an object no part matches cannot change which parts are missing
        rule["keep"] = lambda tags: fit_matches(match, tags) and any(test(tags) for test in rule["all_of"].values())
    if fit.get("lookup") == "world_heritage":
        rule["wikidata_whs"] = True
    return rule


def near_any_object(fit: dict, places: list[dict]) -> list[dict]:
    """One Overpass query: the places with a matching object within PREFILTER_KM of their centre.

    The query asks for a box around all the places, widened by PREFILTER_KM, and the distances are
    measured here: Overpass answers a box quickly, while `around` over hundreds of points can time out.
    """
    south, west, north, east = widened_box(places, PREFILTER_KM)
    box = f"({south:.4f},{west:.4f},{north:.4f},{east:.4f})"
    parts = "".join(f.format(where=box) + ";" for f in fit["osm"]["filters"])
    query = f"[out:json][timeout:180];({parts});out tags center;"
    objects = []
    for e in check_towns.overpass(query).get("elements", []):
        if not fit_matches(fit["osm"]["match"], e.get("tags", {})):
            continue
        centre = e.get("center") or ({"lat": e["lat"], "lon": e["lon"]} if "lat" in e else None)
        if centre:
            objects.append(centre)
    return [place for place in places
            if any(check_towns.km_between(place["lat"], place["lon"], o["lat"], o["lon"]) <= PREFILTER_KM
                   for o in objects)]


def widened_box(places: list[dict], km: float) -> tuple[float, float, float, float]:
    """(south, west, north, east) around the places, widened by at least `km` on every side."""
    lats = [float(p["lat"]) for p in places]
    lons = [float(p["lon"]) for p in places]
    # km per degree, rounded down (110 instead of about 111.2) so the box is never too small; a degree of
    # longitude is measured at the box's edge farthest from the equator, where it is shortest
    dlat = km / 110.0
    edge = max(abs(min(lats)), abs(max(lats))) + dlat
    dlon = km / (110.0 * math.cos(math.radians(edge)))
    return min(lats) - dlat, min(lons) - dlon, max(lats) + dlat, max(lons) + dlon


# ---- Overpass, politely -------------------------------------------------------------------------

OVERPASS_TRIES = 4      # a query that keeps failing is not sent again and again to a shared server
SLOT_ROUNDS = 10        # status checks before a query is sent anyway (its 429 path then waits)
MAX_SLOT_WAIT = 600.0   # a status page asking for longer is capped
QUERY_PAUSE = 2.0       # seconds between two queries, as gate 1 pauses


def use_overpass(url: str) -> None:
    """Send every uncached Overpass query of gate 1's checks to `url`, politely (see polite_overpass)."""
    check_towns.OVERPASS_URL = url
    check_towns.overpass = polite_overpass


def status_url(interpreter: str) -> str:
    """The instance's status page (.../api/interpreter -> .../api/status), or "" when the URL has no such shape."""
    base, _, last = interpreter.rstrip("/").rpartition("/")
    return f"{base}/status" if base and last == "interpreter" else ""


def slot_wait(status: str) -> float | None:
    """Seconds until a query slot is free, read from an Overpass status page: 0 when one is free now,
    None when the page says neither (no rate limit, or an unknown format: just send the query)."""
    if re.search(r"^\s*[1-9]\d* slots? available now", status, re.M):
        return 0.0
    waits = [float(s) for s in re.findall(r"Slot available after: \S+, in (-?\d+) seconds", status)]
    return max(0.0, min(waits)) if waits else None


def backoff(attempt: int) -> float:
    """Seconds to wait after a failure that names no wait: 30, 60, 120 … s, at most MAX_SLOT_WAIT."""
    return min(30.0 * 2 ** attempt, MAX_SLOT_WAIT)


def wait_for_slot(opener=urllib.request.urlopen, sleep=time.sleep) -> None:
    """Before a query, read the status page and wait until it shows a free slot (at most SLOT_ROUNDS reads)."""
    url = status_url(check_towns.OVERPASS_URL)
    if not url:
        return
    for _ in range(SLOT_ROUNDS):
        request = urllib.request.Request(url, headers={"User-Agent": check_towns.USER_AGENT})
        try:
            with opener(request, timeout=30) as response:
                status = response.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, OSError):
            return  # no status page: the query's own retries handle a busy server
        wait = slot_wait(status)
        if not wait:
            return
        print(f"  Overpass: no free slot, waiting {wait + 1:.0f} s", file=sys.stderr, flush=True)
        sleep(min(wait + 1.0, MAX_SLOT_WAIT))


def polite_overpass(query: str, opener=urllib.request.urlopen, sleep=time.sleep) -> dict:
    """Gate 1's cached Overpass call (same cache file and format), gentle with a busy public instance.

    An uncached query waits for a free slot on the status page, then is POSTed with gate 1's generic
    User-Agent. HTTP 429 waits as long as Retry-After asks (gate 1's retry_wait: at least 65 s, at most
    30 min); 502-504, network errors and an error remark ("too busy", "timed out") wait 30, 60, 120 s.
    At most OVERPASS_TRIES tries. The stored answer also names the instance that gave it.
    """
    path = check_towns.CACHE_DIR / (hashlib.sha256(query.encode("utf-8")).hexdigest()[:24] + ".json")
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["answer"]
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    for attempt in range(OVERPASS_TRIES):
        last = attempt == OVERPASS_TRIES - 1
        wait_for_slot(opener, sleep)
        request = urllib.request.Request(check_towns.OVERPASS_URL, data=body, method="POST",
                                         headers={"User-Agent": check_towns.USER_AGENT})
        try:
            with opener(request, timeout=200) as response:
                answer = json.loads(response.read().decode("utf-8"))
            remark = str(answer.get("remark") or "")
            if "error" not in remark.lower():
                break
            if last:
                raise RuntimeError(f"Overpass: {remark}")
            why, wait = f"remark {remark[:80]!r}", backoff(attempt)
        except urllib.error.HTTPError as error:
            if error.code not in (429, 502, 503, 504) or last:
                raise
            why = f"HTTP {error.code}"
            wait = check_towns.retry_wait(error, attempt) if error.code == 429 else backoff(attempt)
            error.close()  # free the connection before waiting
        except (urllib.error.URLError, TimeoutError) as error:
            if last:
                raise
            why, wait = f"{type(error).__name__}", backoff(attempt)
        print(f"  Overpass: try {attempt + 1} failed ({why}), waiting {wait:.0f} s", file=sys.stderr, flush=True)
        sleep(wait)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                "endpoint": check_towns.OVERPASS_URL, "query": query, "answer": answer},
                               ensure_ascii=False), encoding="utf-8")
    sleep(QUERY_PAUSE)
    return answer


# ---- command line -------------------------------------------------------------------------------

def print_report(item: dict, report: TrapReport) -> None:
    label = "trap" if item.get("trap") else "not a trap"
    print(f"{report.item_id} ({label}): from {item['start']['station']}, on {', '.join(report.days)}")
    print(f"  {report.stations} stations in the time limit, {report.places} places near them, "
          f"{len(report.kept)} keep the rail limits")
    for hit in report.fitting:
        place, first = hit["place"], hit["objects"][0]
        where = first.get("how") or (f"{first['km']} km from the centre" if first.get("km") is not None
                                     else "inside the town boundary")
        admin = "; ".join(f"{kind} {cell[0]} ({cell[1]})" for kind, cell in hit["admin"].items())
        print(f"  FITS: {place['tags'].get('name', '?')} (node/{place['id']}): {first['type']}/{first['id']} "
              f"{first.get('name') or ''} {where}" + (f"; {admin}" if admin else ""))
    if report.ok:
        print("  OK: no place that keeps every limit fits")
    else:
        verdict = "this trap is wrong" if item.get("trap") else "places fit"
        print(f"  {len(report.fitting)} place(s) keep every limit and fit: {verdict}")


def main(argv: list[str] | None = None, sources: Sources | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file", type=Path, help="a split file (JSONL)")
    parser.add_argument("--ids", help="comma-separated item ids to check (default: every trap item)")
    parser.add_argument("--date", action="append", type=dt.date.fromisoformat,
                        help="a travel day, YYYY-MM-DD: a Saturday inside the snapshot's timetable "
                             "(repeatable; default: every Saturday of the snapshot)")
    parser.add_argument("--facts", type=Path,
                        help="the facts folder for Overpass and Wikidata answers (default: the snapshot's)")
    parser.add_argument("--overpass", default=check_towns.OVERPASS_URL,
                        help="the Overpass API interpreter to ask for answers not yet stored (default: "
                             "gate 1's, %(default)s; another public instance from the OSM wiki's Overpass "
                             "API page when that one is full)")
    args = parser.parse_args(argv)

    items, problems = check_file(args.file)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        print(f"{args.file}: fix the problems above first (python3 -m evals.dataset.validate)", file=sys.stderr)
        return 2
    snapshot = load_snapshot()
    days = args.date or [dt.date.fromisoformat(day) for day in snapshot["timetable"]["saturdays"]]
    for day in args.date or []:
        try:
            check_date(snapshot, day)
        except ValueError as error:
            print(f"--date {day.isoformat()}: {error}", file=sys.stderr)
            return 2
        if day.weekday() != 5:
            print(f"--date {day.isoformat()}: a {day.strftime('%A')}; the method needs a Saturday "
                  f"(the question says so)", file=sys.stderr)
            return 2
    wanted = set(args.ids.split(",")) if args.ids else None
    chosen = [i for i in items if (i["id"] in wanted if wanted else i.get("trap"))]
    if wanted and len(chosen) != len(wanted):
        print(f"no such item(s): {', '.join(sorted(wanted - {i['id'] for i in chosen}))}", file=sys.stderr)
        return 2
    if not chosen:
        print(f"{args.file}: no trap items to check")
        return 0
    radii = [f"{item['id']}: {problem}" for item in chosen if (problem := radius_problem(item["fit"]))]
    if radii:
        print("\n".join(radii), file=sys.stderr)
        return 2
    if args.facts is None and any(item["split"] == "heldout" for item in chosen):
        print("held-out items need --facts with a private folder: their lookups would land in the snapshot's "
              "facts folder, which the public replay is built from", file=sys.stderr)
        return 2
    public = facts_dir(snapshot)
    if args.facts is not None and any(item["split"] == "heldout" for item in chosen) \
            and args.facts.expanduser().resolve() == public.resolve():
        print(f"held-out items must not use the snapshot's facts folder {public}: the public replay is built "
              f"from it; give --facts a private folder", file=sys.stderr)
        return 2
    facts = args.facts or public
    if sources is None:
        point_gate1_at(facts)
        use_overpass(args.overpass)
        if not check_towns.GTFS_PATH.is_file():
            print(f"no timetable at {check_towns.GTFS_PATH}; set WAYMARK_DATA_DIR", file=sys.stderr)
            return 2
        sources = real_sources()
    broken = 0
    for item in chosen:
        try:
            report = check_item(item, days, sources)
        except (urllib.error.URLError, TimeoutError) as error:  # polite_overpass raises it after its last try
            print(f"{item['id']}: no answer from Overpass instance {args.overpass} after {OVERPASS_TRIES} tries "
                  f"({error}); the answers stored so far are in {facts}. Check the network or pass another "
                  f"--overpass, then run again: stored answers are not asked twice", file=sys.stderr)
            return 2
        print_report(item, report)
        broken += bool(item.get("trap")) and not report.ok
    print(f"{len(chosen)} item(s) checked, {broken} broken trap(s)")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
