#!/usr/bin/env python3
"""Fill the gate-1 check sheet from open data: the rail timetable and OpenStreetMap.

    python3 evals/gate1/check_towns.py stations      # station tables per API question (GTFS)
    python3 evals/gate1/check_towns.py fill          # decide every undecided row it can
    python3 evals/gate1/check_towns.py fill --dry    # print the decisions, write nothing

It implements the readings in METHOD.md section 3 for the 12 main questions, and for the 6
reserve questions (r01-r06) the limits and fit facts exactly as `queries.json` "reserve" states them:

* a real place: an OSM node tagged place=city / town / village inside Poland, found by its
  name (or `name:en`); its position is the town centre;
* the town's stations: timetable stations with at least one call on the test day within
  5.0 km of it, or within 2.0 km in a "no car" question (the station table of a question,
  main or reserve, is the one of the API question with the same start station);
* no car: there is such a station within 2.0 km;
* train time: the fastest journey (train_time.py) to any of those stations, from the
  start station, leaving 07:00-10:00 on 2026-12-05; it passes up to the stated minutes;
  the start city itself passes;
* direct train: one train (not a replacement bus) from the start station, leaving in the
  window, to one of the town's stations; its own time is held against the time limit;
* region: the centre lies inside the admin_level=4 boundary of that name (OSM is_in);
* under N residents: the latest P1082 value of the Wikidata item linked from the place node;
* fit: the tags the question names, inside the town's own boundary or within 3.0 km of
  the centre (q04: a national park containing the centre or within 5.0 km; q02 also takes
  a Wikidata World Heritage item placed by its coordinates; r04 needs a beach and a coastline;
  r05 needs a hiking route relation with a member in range).

A name that matches no place is left `unknown` with a note, and settled by hand (with
`--place query:town=node/<id>` or `--missing`). A name shared by several places takes the
one that does best against the limits (README odd cases); the note lists the others, for a
check by hand. Nothing is decided by a model. OpenStreetMap is queried through Overpass with a generic User-Agent; every answer is
cached under data/gate1/check/ (gitignored), so a re-run sends nothing new.

Standard library only.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import http.client
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:  # imported as evals.gate1.check_towns (tests) or run as a script
    from . import train_time
    from .run import fold_name
    from .score import LIMIT_TYPES, NOT_APPLICABLE, UNKNOWN, load_sheet, save_sheet, SHEET_PATH
except ImportError:
    import train_time
    from run import fold_name
    from score import LIMIT_TYPES, NOT_APPLICABLE, UNKNOWN, load_sheet, save_sheet, SHEET_PATH

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
QUERIES_PATH = HERE / "queries.json"
GTFS_PATH = REPO / "data" / "gtfs" / "polish_trains.zip"
CHECK_DIR = REPO / "data" / "gate1" / "check"  # gitignored
CACHE_DIR = CHECK_DIR / "overpass"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
USER_AGENT = "python-urllib"
WIKIDATA_ENTITY = "https://www.wikidata.org/wiki/Special:EntityData/{}.json"
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
# Wikimedia refuses bare library User-Agents; a generic client name, nothing personal.
WIKIDATA_AGENT = "gate1-open-data-check/1.0 (evaluation script; python urllib)"
POLAND_BOX = (48.9, 14.0, 55.1, 24.3)  # south, west, north, east: a coarse filter only
FEED_LABEL = ("GTFS polish_trains.zip, version 2026-11-29T11:44:18, sha256 04488f41775c2adf...")
PLACE_KINDS = ("city", "town", "village")
TOWN_STATION_KM = 5.0  # METHOD: the town's stations, outside a "no car" question
CELLS = LIMIT_TYPES + ("fit",)  # the decision columns of a sheet row
ADMIN_LIMITS = ("region", "population")

# r01: the lift types queries.json names for "a ski lift", in its order.
SKI_LIFTS = ("chair_lift", "gondola", "cable_car", "mixed_lift", "drag_lift", "t-bar", "j-bar",
             "platter", "rope_tow", "magic_carpet")

# The fit fact of each question, as Overpass filters plus a check in Python.
FIT = {
    "q01": {"filters": ['nwr{where}["historic"="castle"]'],
            "keep": lambda tags: tags.get("historic") == "castle"
            and tags.get("castle_type") != "manor",
            "what": "historic=castle, castle_type not manor"},
    "q04": {"park": True,
            "keep": lambda tags: tags.get("boundary") == "national_park"
            or (tags.get("boundary") == "protected_area" and tags.get("protect_class") == "2"),
            "what": "boundary=national_park or protected_area with protect_class=2"},
    "q07": {"filters": ['way{where}["railway"="narrow_gauge"]', 'way{where}["railway"="preserved"]'],
            "keep": lambda tags: tags.get("railway") == "narrow_gauge"
            or (tags.get("railway") == "preserved" and gauge_under(tags.get("gauge"), 1435)),
            "what": "railway=narrow_gauge, or railway=preserved with a gauge under 1435 mm"},
    "q09": {"filters": ['nwr{where}["man_made"="lighthouse"]'],
            "keep": lambda tags: tags.get("man_made") == "lighthouse",
            "what": "man_made=lighthouse"},
    "q11": {"filters": ['way{where}["aerialway"~"^(chair_lift|gondola|cable_car|mixed_lift)$"]'],
            "keep": lambda tags: tags.get("aerialway") in ("chair_lift", "gondola", "cable_car",
                                                          "mixed_lift"),
            "what": "aerialway=chair_lift, gondola, cable_car or mixed_lift"},
    # The other main questions (the chat apps answer all 12).
    "q02": {"filters": ['nwr{where}["heritage:operator"~"whc"]'],
            "keep": lambda tags: "whc" in [p.strip() for p in tags.get("heritage:operator", "").split(";")],
            "wikidata_whs": True,
            "what": "Wikidata P1435=Q9259 or a P757 value, placed by P625; or OSM heritage:operator=whc"},
    "q03": {"filters": ['nwr{where}["leisure"="water_park"]', 'nwr{where}["amenity"="public_bath"]'],
            "keep": lambda tags: tags.get("leisure") == "water_park" or tags.get("amenity") == "public_bath",
            "what": "leisure=water_park or amenity=public_bath"},
    "q05": {"filters": ['nwr{where}["barrier"="city_wall"]', 'nwr{where}["historic"="citywalls"]'],
            "keep": lambda tags: tags.get("barrier") == "city_wall" or tags.get("historic") == "citywalls",
            "what": "barrier=city_wall or historic=citywalls"},
    "q06": {"filters": ['nwr{where}["man_made"="tower"]["tower:type"="observation"]'],
            "keep": lambda tags: tags.get("man_made") == "tower" and tags.get("tower:type") == "observation",
            "what": "man_made=tower with tower:type=observation"},
    "q08": {"filters": ['way{where}["natural"="water"]["name"]', 'rel{where}["natural"="water"]["name"]'],
            "keep": lambda tags: tags.get("natural") == "water" and bool(tags.get("name")) and (
                tags.get("water") in ("lake", "reservoir")
                or ("water" not in tags and tags["name"].lower().startswith(("jezioro", "zalew")))),
            "what": "a named natural=water with water=lake or reservoir (or no water tag and a name "
                    "starting Jezioro / Zalew)"},
    "q10": {"filters": ['nwr{where}["historic"="castle"]'],
            "keep": lambda tags: tags.get("historic") == "castle"
            and tags.get("castle_type") != "manor",
            "what": "historic=castle, castle_type not manor"},
    "q12": {"filters": ['nwr{where}["tourism"="zoo"]'],
            "keep": lambda tags: tags.get("tourism") == "zoo",
            "what": "tourism=zoo"},
    # The 6 reserve questions (run only for a rival B that lands between): the "decided_by" text of
    # each one in queries.json "reserve", read as it stands (frozen with the pre-registration).
    "r01": {"filters": ['way{where}["aerialway"~"^(' + "|".join(SKI_LIFTS) + ')$"]'],
            "keep": lambda tags: tags.get("aerialway") in SKI_LIFTS,
            "what": "a way tagged aerialway=" + ", ".join(SKI_LIFTS)},
    "r02": {"filters": ['nwr{where}["waterway"="waterfall"]'],
            "keep": lambda tags: tags.get("waterway") == "waterfall",
            "what": "waterway=waterfall"},
    "r03": {"filters": ['nwr{where}["leisure"="water_park"]'],
            "keep": lambda tags: tags.get("leisure") == "water_park",
            "what": "leisure=water_park"},
    "r04": {"filters": ['way{where}["natural"="beach"]', 'rel{where}["natural"="beach"]',
                        'way{where}["natural"="coastline"]'],
            "keep": lambda tags: tags.get("natural") in ("beach", "coastline"),
            "all_of": {"natural=beach area": lambda tags: tags.get("natural") == "beach",
                       "natural=coastline way": lambda tags: tags.get("natural") == "coastline"},
            "what": "a natural=beach area and a natural=coastline way, both"},
    "r05": {"filters": ['rel{where}["route"~"^(hiking|foot)$"]'],
            "keep": lambda tags: tags.get("route") in ("hiking", "foot"),
            "route": True,
            "what": "a route=hiking or route=foot relation with a member in range"},
    "r06": {"filters": ['nwr{where}["historic"="castle"]', 'nwr{where}["historic"="palace"]',
                        'nwr{where}["building"="palace"]'],
            "keep": lambda tags: (tags.get("historic") in ("castle", "palace")
                                  or tags.get("building") == "palace") and tags.get("castle_type") != "manor",
            "what": "historic=castle, historic=palace or building=palace, castle_type not manor"},
}
SHOWN_TAGS = ("historic", "castle_type", "ruins", "railway", "gauge", "man_made", "aerialway",
              "heritage:operator", "leisure", "amenity", "barrier", "tower:type", "natural", "water",
              "tourism", "waterway", "building", "route")


def gauge_under(value: str | None, limit: int) -> bool:
    """'750' or '600;750' -> True for a limit of 1435."""
    numbers = []
    for part in str(value or "").replace(",", ";").split(";"):
        part = part.strip()
        if part.isdigit():
            numbers.append(int(part))
    return bool(numbers) and min(numbers) < limit


def km_between(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in km (haversine, mean Earth radius)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


def quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


# ---- Overpass, cached -------------------------------------------------------------------

def overpass(query: str, fetch=None, pause: float = 2.0) -> dict:
    """POST one Overpass query; the answer is cached by the query's hash."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / (hashlib.sha256(query.encode("utf-8")).hexdigest()[:24] + ".json")
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["answer"]
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    for attempt in range(5):
        request = urllib.request.Request(OVERPASS_URL, data=body, method="POST",
                                         headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=200) as response:
                answer = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as error:
            if error.code not in (429, 502, 503, 504) or attempt == 4:
                raise
        except (urllib.error.URLError, TimeoutError) as error:
            if attempt == 4:
                raise
        time.sleep(20 * (attempt + 1))
    if answer.get("remark") and "error" in str(answer.get("remark")).lower():
        raise RuntimeError(f"Overpass: {answer['remark']}")
    path.write_text(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                "query": query, "answer": answer}, ensure_ascii=False),
                    encoding="utf-8")
    time.sleep(pause)
    return answer


def find_places(names: list[str]) -> dict[str, list[dict]]:
    """OSM place nodes (city, town, village) in Poland named so (or so in name:en), in one query."""
    kinds = "|".join(PLACE_KINDS)
    names = sorted(set(names))
    parts = "".join(f'node(area.pl)["place"~"^({kinds})$"]["{key}"={quote(name)}];'
                    for name in names for key in ("name", "name:en"))
    query = f'[out:json][timeout:180];area["ISO3166-1"="PL"][admin_level=2]->.pl;({parts});out body;'
    found: dict[str, list[dict]] = {name: [] for name in names}
    for e in overpass(query).get("elements", []):
        tags = e.get("tags", {})
        for name in names:
            if name in (tags.get("name"), tags.get("name:en")):
                found[name].append({"id": e["id"], "lat": e["lat"], "lon": e["lon"], "tags": tags})
    return found


def place_by_id(node_id: int) -> dict:
    query = f"[out:json][timeout:60];node({node_id});out body;"
    found = overpass(query).get("elements", [])
    if not found:
        raise RuntimeError(f"no OSM node {node_id}")
    e = found[0]
    return {"id": e["id"], "lat": e["lat"], "lon": e["lon"], "tags": e.get("tags", {})}


def in_poland(lat: float, lon: float) -> bool:
    query = (f'[out:json][timeout:60];is_in({lat},{lon})->.a;'
             f'area.a["ISO3166-1"="PL"][admin_level=2];out tags;')
    return bool(overpass(query).get("elements"))


def region_names(lat: float, lon: float) -> list[str]:
    """Names of the admin_level=4 boundaries (voivodeships) that contain the point."""
    query = (f'[out:json][timeout:60];is_in({lat},{lon})->.a;'
             f'area.a["boundary"="administrative"]["admin_level"="4"];out tags;')
    return [e.get("tags", {}).get("name", "") for e in overpass(query).get("elements", [])]


def in_named_boundary(lat: float, lon: float, name: str) -> list[str]:
    """Admin boundaries (levels 6-8) named `name` that contain the point."""
    query = (f'[out:json][timeout:60];is_in({lat},{lon})->.a;'
             f'area.a["boundary"="administrative"]["admin_level"~"^(6|7|8)$"]["name"={quote(name)}];'
             f'out tags;')
    return [f"area {e['id']} admin_level {e.get('tags', {}).get('admin_level')}"
            for e in overpass(query).get("elements", [])]


RATE_LIMIT_WAIT = 65.0  # WDQS has answered "1 req / min" during outages: wait past the minute
MAX_WAIT = 1800.0  # WDQS has asked for 1000 s; a longer Retry-After is capped, not obeyed blindly
FETCH_TRIES = 6


def retry_wait(error: urllib.error.HTTPError, attempt: int) -> float:
    """Seconds to wait after a failed try: Retry-After (or >= 65 s) on 429, else 15, 30, 45 s ..."""
    if error.code != 429:
        return 15.0 * (attempt + 1)
    header = (error.headers.get("Retry-After") if error.headers else None) or ""
    try:
        asked = float(header.strip())
    except ValueError:
        asked = 0.0  # missing, or an HTTP date: fall back to the minimum
    return min(max(asked, RATE_LIMIT_WAIT), MAX_WAIT)


def fetch_json(url: str, cache_key: str, opener=None, sleep=time.sleep) -> dict:
    """GET a JSON document (Wikidata), cached under data/gate1/check/ like Overpass answers.

    HTTP 429 waits out the rate limit (Retry-After, at least 65 s, at most 30 min), for at most
    FETCH_TRIES tries; 5xx and network errors wait 15, 30, 45 s ...
    """
    opener = opener or urllib.request.urlopen
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / ("wd-" + hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:24] + ".json")
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["answer"]
    for attempt in range(FETCH_TRIES):
        request = urllib.request.Request(url, headers={"User-Agent": WIKIDATA_AGENT,
                                                       "Accept": "application/json"})
        try:
            with opener(request, timeout=120) as response:
                answer = json.loads(response.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as error:
            if error.code not in (429, 502, 503, 504) or attempt == FETCH_TRIES - 1:
                raise
            wait = retry_wait(error, attempt)
        except (urllib.error.URLError, TimeoutError):
            if attempt == FETCH_TRIES - 1:
                raise
            wait = 15.0 * (attempt + 1)
        print(f"  Wikidata: try {attempt + 1} failed, waiting {wait:.0f} s", file=sys.stderr, flush=True)
        sleep(wait)
    path.write_text(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                "url": url, "answer": answer}, ensure_ascii=False), encoding="utf-8")
    sleep(1.0)
    return answer


def latest_population(entity: dict) -> tuple[int, str] | None:
    """The latest P1082 value of a Wikidata entity: by its P585 date, then preferred rank."""
    best = None
    for claim in entity.get("claims", {}).get("P1082", []):
        if claim.get("rank") == "deprecated":
            continue
        snak = claim.get("mainsnak", {})
        if snak.get("snaktype") != "value":
            continue
        amount = int(float(snak["datavalue"]["value"]["amount"]))
        dates = [q.get("datavalue", {}).get("value", {}).get("time", "")
                 for q in claim.get("qualifiers", {}).get("P585", [])]
        date = max(dates) if dates else ""
        key = (date, claim.get("rank") == "preferred")
        if best is None or key > best[0]:
            best = (key, amount, date[1:11] if date else "no date")
    return (best[1], best[2]) if best else None


def population_cell(place: dict, under: int) -> tuple[str, str, str]:
    qid = place["tags"].get("wikidata", "")
    if not qid:
        return "unknown", f"OSM node/{place['id']} has no wikidata tag; settle by hand", ""
    data = fetch_json(WIKIDATA_ENTITY.format(qid), f"entity {qid}")
    entity = data.get("entities", {}).get(qid) or next(iter(data.get("entities", {}).values()), {})
    found = latest_population(entity)
    if not found:
        return "unknown", f"{qid} has no P1082 value; settle by hand", ""
    amount, date = found
    return ("pass" if amount < under else "break", f"{amount:,} ({date}), {qid}",
            f"Wikidata P1082 (latest by P585) of {qid}, linked from OSM node/{place['id']}, "
            f"fetched {dt.date.today().isoformat()}; passes under {under:,}")


def whs_items() -> list[dict]:
    """Wikidata items with P1435=Q9259 or a P757 value and P625 coordinates, inside a box round Poland."""
    sparql = ("SELECT DISTINCT ?item ?itemLabel ?coord WHERE { "
              "{ ?item wdt:P1435 wd:Q9259 . } UNION { ?item wdt:P757 ?whs . } "
              "?item wdt:P625 ?coord . "
              'SERVICE wikibase:label { bd:serviceParam wikibase:language "en,pl". } }')
    url = WIKIDATA_SPARQL + "?" + urllib.parse.urlencode({"query": sparql, "format": "json"})
    answer = fetch_json(url, sparql)
    south, west, north, east = POLAND_BOX
    items = []
    for b in answer.get("results", {}).get("bindings", []):
        text = b["coord"]["value"]  # Point(lon lat)
        if not text.startswith("Point("):
            continue
        lon, lat = (float(x) for x in text[6:-1].split())
        if south <= lat <= north and west <= lon <= east:
            items.append({"id": b["item"]["value"].rsplit("/", 1)[-1], "name": b["itemLabel"]["value"],
                          "lat": lat, "lon": lon})
    return items


def whs_near(place: dict, km: float = 3.0) -> dict | None:
    """The nearest World Heritage item within `km` of the centre, or inside the town's boundary."""
    lat, lon, name = place["lat"], place["lon"], place["tags"].get("name", "")
    ranked = sorted(((km_between(lat, lon, i["lat"], i["lon"]), i) for i in whs_items()),
                    key=lambda pair: pair[0])
    if ranked and ranked[0][0] <= km:
        distance, item = ranked[0]
        return {**item, "how": f"{distance:.1f} km from the centre"}
    for distance, item in ranked[:5]:
        if distance > 40:
            break
        inside = in_named_boundary(item["lat"], item["lon"], name)
        if inside:
            return {**item, "how": f"inside the town boundary ({inside[0]}), {distance:.1f} km from the centre"}
    return None


def fit_objects(query_id: str, place: dict) -> dict:
    """The fit objects for one place: inside its own boundary or within the radius."""
    rule = FIT[query_id]
    lat, lon, name = place["lat"], place["lon"], place["tags"].get("name", "")
    if rule.get("wikidata_whs"):
        item = whs_near(place)
        if item:  # either source is enough; the Overpass query is skipped
            return {"objects": [{"type": "wikidata", "id": item["id"], "name": item["name"],
                                 "km": None, "how": f"Wikidata World Heritage item, {item['how']}"}],
                    "boundary": None}
    if rule.get("park"):
        text = (f'[out:json][timeout:120];is_in({lat},{lon})->.a;'
                f'(area.a["boundary"="national_park"];'
                f'area.a["boundary"="protected_area"]["protect_class"="2"];);out tags;'
                f'(rel(around:5000,{lat},{lon})["boundary"="national_park"];'
                f'way(around:5000,{lat},{lon})["boundary"="national_park"];'
                f'rel(around:5000,{lat},{lon})["boundary"="protected_area"]["protect_class"="2"];'
                f'way(around:5000,{lat},{lon})["boundary"="protected_area"]["protect_class"="2"];'
                f');out tags center;')
        answer = overpass(text)
        found = []
        for e in answer.get("elements", []):
            tags = e.get("tags", {})
            if not rule["keep"](tags):
                continue
            item = {"type": e["type"], "id": e["id"], "name": tags.get("name", ""),
                    "how": "contains the centre" if e["type"] == "area" else "within 5.0 km"}
            if "center" in e:
                item["km"] = round(km_between(lat, lon, e["center"]["lat"], e["center"]["lon"]), 1)
            found.append(item)
        return {"objects": found, "boundary": None}
    parts_around = "".join(f.format(where=f"(around:3000,{lat},{lon})") + ";" for f in rule["filters"])
    parts_inside = "".join(f.format(where="(area.town)") + ";" for f in rule["filters"])
    text = (f'[out:json][timeout:120];is_in({lat},{lon})->.a;'
            f'area.a["boundary"="administrative"]["admin_level"~"^(6|7|8)$"]["name"={quote(name)}]->.town;'
            f'.town out tags;({parts_around}{parts_inside});out tags center;')
    answer = overpass(text)
    found, boundary = [], []
    groups = rule.get("all_of")  # r04: one object of each kind must be in range
    for e in answer.get("elements", []):
        tags = e.get("tags", {})
        if e["type"] == "area":
            boundary.append(f"area {e['id']} admin_level {tags.get('admin_level')}")
            continue
        if not rule["keep"](tags):
            continue
        centre = e.get("center") or ({"lat": e["lat"], "lon": e["lon"]} if "lat" in e else None)
        km = round(km_between(lat, lon, centre["lat"], centre["lon"]), 1) if centre else None
        item = {"type": e["type"], "id": e["id"], "name": tags.get("name", ""), "km": km,
                "tag": {k: tags[k] for k in SHOWN_TAGS if k in tags}}
        if rule.get("route"):  # a long route: its centre says little; a member is in range
            item["how"] = (f"a member within 3.0 km of the centre or inside the town boundary "
                           f"(the centre of its extent is {km} km away)")
        if groups:
            item["group"] = next(name for name, test in groups.items() if test(tags))
        found.append(item)
    found.sort(key=lambda item: (item["km"] is None, item["km"] or 0))
    out = {"objects": found, "boundary": "; ".join(boundary) or None}
    if groups:
        missing = [name for name in groups if not any(item["group"] == name for item in found)]
        if missing:
            out.update(objects=[], missing=missing, partial=found)
    return out


# ---- stations ---------------------------------------------------------------------------

def station_csv(query_id: str) -> Path:
    return CHECK_DIR / f"stations-{query_id}.csv"


def build_stations(queries: dict, ids: list[str]) -> None:
    feed = train_time.Feed(str(GTFS_PATH))
    date = dt.date.fromisoformat(queries["test_date"])
    window = train_time.parse_window(queries["window"])
    by_id = {q["id"]: q for q in queries["queries"]}
    CHECK_DIR.mkdir(parents=True, exist_ok=True)
    for query_id in ids:
        start = feed.find_station(by_id[query_id]["start_station"])
        rows = train_time.station_table(feed, date, start, window)
        with station_csv(query_id).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        print(f"{query_id}: {len(rows)} stations from {by_id[query_id]['start_station']}")


def load_stations(query_id: str) -> list[dict]:
    with station_csv(query_id).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def station_table_id(query_id: str, queries: dict | None = None) -> str:
    """The API question whose station table serves this one: the same start station.

    A table depends only on the start station, the test day and the window, which every
    question shares (q02, q03 -> q01; q05, q06 -> q04; q08 -> q07; q10 -> q09; q12 -> q11;
    reserve: r01 -> q01; r02 -> q04; r03, r06 -> q07; r04 -> q09; r05 -> q11).
    """
    queries = queries or QUERIES
    by_id = {q["id"]: q for q in queries["queries"] + queries.get("reserve", [])}
    start = by_id[query_id]["start_station"]
    for api_id in queries["api_queries"]:
        if by_id[api_id]["start_station"] == start:
            return api_id
    raise KeyError(f"{query_id}: no station table starts at {start}")


def stations_near(stations: list[dict], lat: float, lon: float, km: float) -> list[dict]:
    """Stations with at least one call that day within `km` of the point, nearest first."""
    near = []
    for row in stations:
        if not row["lat"] or int(row["calls_that_day"] or 0) < 1:
            continue
        distance = km_between(lat, lon, float(row["lat"]), float(row["lon"]))
        if distance <= km:
            near.append({**row, "km": round(distance, 2)})
    near.sort(key=lambda row: row["km"])
    return near


# ---- one town ---------------------------------------------------------------------------

def limit_rule(query: dict, kind: str) -> dict:
    return next(limit for limit in query["limits"] if limit["type"] == kind)


def limit_kinds(query: dict) -> dict[str, dict]:
    return {limit["type"]: limit for limit in query["limits"]}


def station_radius(query: dict) -> float:
    """METHOD: the town's stations lie within 5.0 km; in a "no car" question within 2.0 km."""
    kinds = limit_kinds(query)
    if "no_car" in kinds:
        return float(kinds["no_car"]["station_within_km"])
    return float(kinds["train_time"].get("station_within_km", TOWN_STATION_KM))


def is_direct(query: dict) -> bool:
    kinds = limit_kinds(query)
    return "direct_train" in kinds or bool(kinds["train_time"].get("direct_only"))


def judge(query: dict, place: dict, stations: list[dict]) -> dict:
    """The rail cells (no car, direct train, train time) for one place, without the network."""
    kinds = limit_kinds(query)
    train = kinds["train_time"]
    radius = station_radius(query)
    limit = float(train["passes_up_to_minutes"])
    direct = is_direct(query)
    rail = [kind for kind in ("no_car", "direct_train", "train_time") if kind in kinds]
    name = place["tags"].get("name", "")
    if fold_name(name) == fold_name(query["start_city"]):
        return {kind: ("pass", "the start city itself", "README: the start city passes its train limits")
                for kind in rail}
    out: dict = {}
    near = stations_near(stations, place["lat"], place["lon"], radius)
    centre = f"OSM node {place['id']} as the centre"
    listed = ", ".join(f"{s['station']} {s['km']:.2f} km ({s['calls_that_day']} calls)" for s in near[:4])
    if "no_car" in kinds:
        if near:
            out["no_car"] = ("pass", listed, f"{FEED_LABEL}; station positions from the feed; {centre}")
        else:
            out["no_car"] = ("break", f"no station with calls on {QUERIES['test_date']} within "
                                      f"{radius:g} km", f"{FEED_LABEL}; {centre}")
    if not near:
        for kind in ("direct_train", "train_time"):
            if kind in kinds:
                out[kind] = ("break", "no station in range" + ("" if "no_car" in kinds else
                             f" (none with calls on {QUERIES['test_date']} within {radius:g} km)"),
                             "README: a town with no station in range breaks its train limits; "
                             f"{FEED_LABEL}; {centre}")
        return out
    window = f"from {query['start_station']} {QUERIES['test_date']} leaving {QUERIES['window']}"
    if direct:
        trains = [s for s in near if s.get("direct_min") not in ("", None)]
        source = (f"train_time.py direct trains (one train, no change, no replacement bus) on "
                  f"{FEED_LABEL}, {window}; stations within {radius:g} km of {centre}")
        if not trains:
            value = f"no direct train in the window (stations: {listed})"
            out["direct_train"] = ("break", value, source)
            out["train_time"] = ("break", value, source)
            return out
        best = min(trains, key=lambda s: float(s["direct_min"]))
        minutes = float(best["direct_min"])
        trip = f"{best['direct_departure']} > {best['direct_arrival']} [{best['direct_train']}]"
        out["direct_train"] = ("pass", f"to {best['station']} {best['km']:.2f} km, {trip}", source)
        out["train_time"] = ("pass" if minutes <= limit else "break",
                             f"{minutes:g} min direct to {best['station']}, {trip}",
                             f"{source}; passes up to {limit:g} min")
        return out
    reached = [s for s in near if s["fastest_min"] not in ("", None)]
    if not reached:
        out["train_time"] = ("break", f"not reached within 8 h from {query['start_station']} "
                                      f"(stations: {', '.join(s['station'] for s in near[:4])})",
                             f"train_time.py on {FEED_LABEL}")
        return out
    best = min(reached, key=lambda s: float(s["fastest_min"]))
    minutes = float(best["fastest_min"])
    value = (f"{minutes:g} min to {best['station']}, {best['departure']} > {best['arrival']}, "
             f"changes {best['changes']}, bus {best['uses_bus']}: {best['legs']}")
    out["train_time"] = ("pass" if minutes <= limit else "break", value,
                         f"train_time.py on {FEED_LABEL}, {window}; passes up to {limit:g} min")
    return out


def region_cell(names: list[str], region: str, place: dict) -> tuple[str, str, str]:
    """Pass iff a containing admin_level=4 boundary is named exactly 'województwo <region>'.

    Exact, after folding case and accents: 'pomorskie' is also inside 'zachodniopomorskie'.
    """
    wanted = "województwo " + region.lower()
    source = (f"OpenStreetMap via Overpass, {dt.date.today().isoformat()}: admin_level=4 boundaries "
              f"containing OSM node/{place['id']}; passes inside {wanted}")
    if not names:
        return UNKNOWN, "no admin_level=4 boundary contains the centre; settle by hand", source
    inside = any(fold_name(name) == fold_name(wanted) for name in names)
    return ("pass" if inside else "break"), ", ".join(names), source


def judge_admin(query: dict, place: dict) -> dict:
    """The region and population cells for one place (Overpass and Wikidata)."""
    out = {}
    for limit in query["limits"]:
        if limit["type"] == "region":
            out["region"] = region_cell(region_names(place["lat"], place["lon"]), limit["name"], place)
        elif limit["type"] == "population":
            out["population"] = population_cell(place, int(limit["under"]))
    return out


def judge_fit(query_id: str, place: dict) -> tuple[str, str, str]:
    found = fit_objects(query_id, place)
    rule = FIT[query_id]
    stamp = dt.date.today().isoformat()

    def describe(item: dict) -> str:
        where = item.get("how") or (f"{item['km']} km from the centre" if item.get("km") is not None
                                    else "inside the town boundary")
        return f"{item['type']}/{item['id']} {item['name'] or '(no name)'} {item.get('tag', '')}, {where}"

    if found["objects"]:
        groups = rule.get("all_of")
        shown = ([next(o for o in found["objects"] if o["group"] == name) for name in groups] if groups
                 else found["objects"][:1])
        extra = len(found["objects"]) - len(shown)
        value = "; ".join(describe(item) for item in shown) + (f" (+{extra} more)" if extra else "")
        return "yes", value.replace("  ", " "), f"OpenStreetMap via Overpass, {stamp}: {rule['what']}"
    where = ("no park containing the centre or within 5.0 km" if rule.get("park") else
             f"none within 3.0 km of the centre or inside the town boundary "
             f"({found['boundary'] or 'no admin boundary of that name found'})")
    if found.get("missing"):
        where = (f"no {' and no '.join(found['missing'])} within 3.0 km of the centre or inside the town "
                 f"boundary ({found['boundary'] or 'no admin boundary of that name found'})")
        if found["partial"]:
            where += f"; found only: {describe(found['partial'][0]).replace('  ', ' ')}"
    source = (f"Wikidata (SPARQL) and OpenStreetMap via Overpass, {stamp}" if rule.get("wikidata_whs")
              else f"OpenStreetMap via Overpass, {stamp}")
    return "no", where, f"{source}: {rule['what']}"


def count_breaks(cells: dict) -> int:
    return sum(cell[0] == "break" for cell in cells.values())


def pick_place(query: dict, places: list[dict], stations: list[dict],
               fit_of=None, admin_of=None) -> tuple[dict, list[str]]:
    """README odd cases: of several places with the name, the one that does best against the limits.

    Best = fewest broken limits, then a fit, then city > town > village, then the lowest node id.
    The rail cells need no network, so they come first. The region and population lookups run
    only for candidates that can still be best (admin limits add at most one break each), and
    the slow fit lookup runs in the order above until one fits. Returns the chosen candidate
    ({"place", "cells", "breaks", "fit"}) and a line on every other one.
    """
    fit_of = fit_of or judge_fit
    admin_of = admin_of or judge_admin
    admin_count = sum(limit["type"] in ADMIN_LIMITS for limit in query["limits"])
    rated = []
    for candidate in places:
        cells = judge(query, candidate, stations)
        rated.append({"place": candidate, "cells": cells, "breaks": count_breaks(cells), "stage": "rail"})
    lowest = min(item["breaks"] for item in rated)
    kept = [item for item in rated if item["breaks"] <= lowest + admin_count]
    if admin_count:
        for item in kept:
            item["cells"] = {**item["cells"], **admin_of(query, item["place"])}
            item["breaks"] = count_breaks(item["cells"])
            item["stage"] = "rail and admin"
        lowest = min(item["breaks"] for item in kept)
    best = sorted((item for item in kept if item["breaks"] == lowest),
                  key=lambda item: (PLACE_KINDS.index(item["place"]["tags"].get("place")),
                                    item["place"]["id"]))
    chosen = None
    for item in best:
        item["fit"] = fit_of(query["id"], item["place"])
        if item["fit"][0] == "yes":
            chosen = item
            break
    chosen = chosen or best[0]
    others = []
    for item in rated:
        if item is chosen:
            continue
        p = item["place"]
        fit = f", fit {item['fit'][0]}" if "fit" in item else ""
        others.append(f"node/{p['id']} {p['tags'].get('place')} ({p['lat']:.3f},{p['lon']:.3f}) "
                      f"{item['breaks']} broken ({item['stage']}){fit}")
    return chosen, others


QUERIES: dict = {}
KEEP = ("system", "query", "set", "listed_as", "counted", "recheck")


def undecided(row: dict) -> bool:
    return any(row[column] == UNKNOWN for column in CELLS)


def no_place(row: dict, value: str, source: str) -> None:
    """README: a place that does not exist or lies outside Poland breaks a limit; nothing else is checked."""
    row["place"], row["place_value"], row["place_source"] = "break", value, source
    for kind in LIMIT_TYPES[1:]:
        row[kind], row[f"{kind}_value"], row[f"{kind}_source"] = NOT_APPLICABLE, "", ""
    row["fit"], row["fit_value"], row["fit_source"] = NOT_APPLICABLE, "", ""
    row["note"] = f"broken: not a real place in Poland ({value})"


def failure_note(row: dict, query: dict) -> str:
    """One short reason per broken limit, the unfit fact, and any cell left unknown."""
    kinds = limit_kinds(query)
    failures = []
    if row["region"] == "break":
        failures.append(f"region: not in {kinds['region']['name']} ({row['region_value']})")
    if row["population"] == "break":
        failures.append(f"population: {row['population_value'].split(' (')[0]}, "
                        f"not under {int(kinds['population']['under']):,}")
    if row["no_car"] == "break":
        failures.append(f"no car: no station within {station_radius(query):g} km")
    if row["direct_train"] == "break":
        failures.append("direct train: " + row["direct_train_value"].split(" (")[0])
    elif row["train_time"] == "break":
        failures.append("train time: " + re.split(r", | \(", row["train_time_value"])[0])
    if row["fit"] == "no":
        failures.append("unfit: " + FIT[row["query"]]["what"] + " not found")
    left = [column for column in CELLS if row[column] == UNKNOWN]
    if left:
        failures.append("unknown: " + ", ".join(left) + " (settle by hand)")
    return "; ".join(failures) or "keeps every limit, fits"


def decide_row(row: dict, query: dict, place: dict, stations: list[dict], how: str,
               cells: dict | None = None, fit: tuple | None = None) -> None:
    """Write every cell of one row. `cells` and `fit` may come from pick_place (already looked up)."""
    cells = dict(cells) if cells is not None else judge(query, place, stations)
    if any(limit["type"] in ADMIN_LIMITS and limit["type"] not in cells for limit in query["limits"]):
        cells.update(judge_admin(query, place))
    for kind, (decision, value, source) in cells.items():
        row[kind], row[f"{kind}_value"], row[f"{kind}_source"] = decision, value, source
    tags = place["tags"]
    row["place"] = "pass"
    row["place_value"] = (f"node/{place['id']} place={tags.get('place')} name={tags.get('name')} "
                          f"{place['lat']:.5f},{place['lon']:.5f}")
    row["place_source"] = f"OpenStreetMap via Overpass, {dt.date.today().isoformat()}: {how}"
    row["fit"], row["fit_value"], row["fit_source"] = fit or judge_fit(row["query"], place)
    row["town"] = tags.get("name", row["town"])
    row["note"] = failure_note(row, query)


def summary(row: dict) -> str:
    cells = " ".join(f"{column} {row[column]}" for column in CELLS[1:] if row[column] != NOT_APPLICABLE)
    return f"{row['system']:11s} {row['query']} {row['listed_as']:24s} {cells} | {row['note']}"


def parse_settled(items: list[str], default: str = "") -> dict[tuple[str, str], str]:
    """'q01:Name=value' -> {("q01", folded name): value}."""
    out = {}
    for item in items:
        key, _, value = item.partition("=")
        query_id, _, listed = key.partition(":")
        out[(query_id, fold_name(listed))] = value or default
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("stations", "fill"))
    parser.add_argument("--sheet", type=Path, default=SHEET_PATH)
    parser.add_argument("--dry", action="store_true", help="fill: print, do not write the sheet")
    parser.add_argument("--place", action="append", default=[],
                        help="fill: settle a name by hand, as query:listed name=node/<id>")
    parser.add_argument("--missing", action="append", default=[],
                        help="fill: a name that is no place in Poland, as query:listed name=reason")
    parser.add_argument("--skip", action="append", default=[],
                        help="fill: leave the rows of this question for a later run (e.g. q02 while "
                             "the Wikidata Query Service rate-limits)")
    args = parser.parse_args(argv)
    QUERIES.update(json.loads(QUERIES_PATH.read_text(encoding="utf-8")))
    if args.command == "stations":
        build_stations(QUERIES, QUERIES["api_queries"])
        return 0
    by_id = {q["id"]: q for q in QUERIES["queries"] + QUERIES["reserve"]}
    ids = [qid for qid in by_id if qid not in args.skip]  # main and reserve questions, less any skipped
    chosen = {key: int(node.removeprefix("node/")) for key, node in parse_settled(args.place).items()}
    missing = parse_settled(args.missing, "no such place in Poland")
    rows = load_sheet(args.sheet)

    def key_of(row: dict) -> tuple[str, str]:
        return row["query"], fold_name(row["listed_as"])

    todo = [row for row in rows if row["query"] in ids and row["counted"] == "yes"
            and (undecided(row) or key_of(row) in chosen or key_of(row) in missing)]
    by_name: dict[str, dict[str, list[dict]]] = {}
    for query_id in ids:  # one place lookup per question, only for the names still to decide
        names = sorted({row["listed_as"] for row in todo if row["query"] == query_id
                        and key_of(row) not in chosen and key_of(row) not in missing})
        by_name[query_id] = find_places(names) if names else {}
    tables: dict[str, list[dict]] = {}

    def stations_for(query_id: str) -> list[dict]:
        table = station_table_id(query_id)
        if table not in tables:
            tables[table] = load_stations(table)
        return tables[table]

    done: dict[tuple, dict] = {}
    failed = 0
    for row in todo:
        key = key_of(row)
        if key in done:
            row.update(done[key])
            print(summary(row))
            continue
        query = by_id[row["query"]]
        try:
            if key in missing:
                no_place(row, missing[key], "OpenStreetMap via Overpass: no place of that name "
                                            "(searched by name and name:en, all place kinds)")
            elif key in chosen:
                place = place_by_id(chosen[key])
                if not in_poland(place["lat"], place["lon"]):
                    no_place(row, f"node/{place['id']} lies outside Poland", "OpenStreetMap via Overpass (is_in)")
                else:
                    decide_row(row, query, place, stations_for(row["query"]),
                               f"settled by hand: node/{chosen[key]} (see note)")
            else:
                places = by_name[row["query"]].get(row["listed_as"], [])
                if not places:
                    row["note"] = (f"0 OSM places (city/town/village) in Poland named {row['listed_as']!r}; "
                                   f"settle by hand")
                    print(f"UNKNOWN {row['system']} {row['query']} {row['listed_as']}: {row['note']}")
                    continue
                if len(places) == 1:
                    decide_row(row, query, places[0], stations_for(row["query"]),
                               f"the only place=city/town/village in Poland named {row['listed_as']!r}")
                else:
                    best, others = pick_place(query, places, stations_for(row["query"]))
                    how = (f"{len(places)} places named {row['listed_as']!r}; took the one that does best "
                           f"against the limits (README odd cases); the others: {'; '.join(others)}")
                    decide_row(row, query, best["place"], stations_for(row["query"]), how,
                               cells=best["cells"], fit=best.get("fit"))
                    print(f"  [of {len(places)}]", end=" ")
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, RuntimeError, OSError,
                ValueError) as error:  # network trouble: leave the row, go on
            failed += 1
            print(f"FAILED {row['system']} {row['query']} {row['listed_as']}: {error!r}")
            continue
        done[key] = {column: row[column] for column in row if column not in KEEP}
        print(summary(row))
        if not args.dry:
            save_sheet(args.sheet, rows)  # after every row: a crash loses nothing, the cache keeps the rest
    if not args.dry:
        save_sheet(args.sheet, rows)
        print(f"wrote {args.sheet}")
    left = sum(undecided(row) for row in rows if row["query"] in ids and row["counted"] == "yes")
    print(f"rows still undecided: {left}; lookups failed: {failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
