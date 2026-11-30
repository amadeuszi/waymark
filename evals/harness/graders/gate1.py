"""The one adapter to gate 1's checks (DESIGN.md 2.2, layer 1: code).

It turns an item into the query shape gate 1's functions expect, runs gate 1's own checks on
each town of an answer (`judge` for the rail limits, `judge_admin` for region and population,
`pick_place` when several places share a name), and grades the fit with the item's own rule
through the dataset's `fit_matches` (and, for an item with `all_of` parts, `missing_parts`: every
part must be in range, as gate 1 decides r04). For gate 1's questions it builds the same Overpass
query text as gate 1, so the stored facts are reused (graders/facts.py).

One row per town, with gate 1's check-sheet columns (a verdict, a value and a source per limit,
then the fit), the deciding layer and the failure types. Gate 1's code is imported, never edited.

Two choices differ from gate 1's sheet, both because the harness decides by code alone:

* a name that matches no place in Poland breaks `place` (`not_a_place`); gate 1 left it unknown
  and settled it by hand (the grade command prints any row where the two differ: sheet.py);
* the region of a place with no admin_level=4 boundary stays `unknown`, as in gate 1, and that
  town is left out of the shares (summary.json counts it).

A town whose facts cannot be had (offline and not stored, or the lookup failed) is not graded:
`graded: false`, every cell `unknown`, the reason in `place_value`. It is left out of the shares
and counted, like an unknown cell, so a partial replay still reports what it could grade.
"""

from __future__ import annotations

import datetime as dt
import http.client
import json
import urllib.error

from evals.dataset.fit_rule import fit_matches, missing_parts
from evals.gate1 import check_towns as ct
from evals.gate1.score import LIMIT_TYPES, NOT_APPLICABLE, UNKNOWN
from evals.harness.graders.facts import Facts, FactsMissing

CELLS = LIMIT_TYPES + ("fit",)
CELL_COLUMNS = [f"{cell}{suffix}" for cell in CELLS for suffix in ("", "_value", "_source")]
# A check's failure type (DESIGN.md 2.2), in the order a town's first failure is named.
FAILURE_OF = {"place": "not_a_place", "region": "region", "population": "population", "no_car": "no_car",
              "direct_train": "direct_train", "train_time": "train_time", "fit": "unfit"}
# What gate 1's fetches raise when a service is down or busy (check_towns `overpass`, `fetch_json`):
# HTTP and network errors, a cut-off or non-JSON reply, and Overpass's own error remark
# ("Overpass: ..."). A stored file that cannot be read is not one of them: it raises FactsCorrupt
# (facts.py), which stops the grade. Any other error is a bug and is raised, never turned into a
# quiet "not graded".
NETWORK_TROUBLE = (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError,
                   json.JSONDecodeError)
OVERPASS_REMARK = "Overpass: "


def is_network_trouble(error: Exception) -> bool:
    if isinstance(error, RuntimeError):
        return str(error).startswith(OVERPASS_REMARK)
    return isinstance(error, NETWORK_TROUBLE)
PARK_KEEP = {"national_park": lambda tags: tags.get("boundary") == "national_park"
             or (tags.get("boundary") == "protected_area" and tags.get("protect_class") == "2")}


def gate1_query(item: dict) -> dict:
    """An item in the shape of a query in gate 1's queries.json."""
    return {"id": item["id"], "start_city": item["start"]["city"], "start_station": item["start"]["station"],
            "question": item["question"], "limits": item["limits"], "fit": item["fit"]}


def empty_cells() -> dict:
    return {column: "" for column in CELL_COLUMNS}


def limit_types(item: dict) -> set[str]:
    return {limit["type"] for limit in item["limits"]}


def blank_cells(item: dict, verdict: str = UNKNOWN) -> dict:
    """Every cell `verdict` where the item has the limit, n/a where it has not."""
    cells = empty_cells()
    kinds = limit_types(item)
    for kind in LIMIT_TYPES:
        cells[kind] = verdict if kind in kinds else NOT_APPLICABLE
    cells["fit"] = verdict
    return cells


def ungraded_cells(item: dict, reason: str) -> dict:
    """A town whose facts could not be had: every cell the item has stays unknown, with the reason."""
    cells = blank_cells(item)
    cells["place_value"] = reason[:300]
    return cells


def is_graded(cells: dict) -> bool:
    return not cells["place_value"].startswith("not graded: ")


# ---- the fit, with the item's rule ------------------------------------------------------

def _around(km: float) -> int:
    return int(round(km * 1000))


def fit_objects(item: dict, place: dict) -> dict:
    """The fit objects for one place, with the item's rule; the query text is gate 1's."""
    fit = item["fit"]
    lat, lon, name = place["lat"], place["lon"], place["tags"].get("name", "")
    if fit.get("lookup") == "world_heritage":
        found = ct.whs_near(place, km=fit["within_km"])
        if found:  # either source is enough, as in gate 1: the Overpass query is skipped
            return {"objects": [{"type": "wikidata", "id": found["id"], "name": found["name"], "km": None,
                                 "how": f"Wikidata World Heritage item, {found['how']}"}], "boundary": None}
    if fit.get("lookup") == "national_park":
        r = _around(fit["within_km"])
        text = (f'[out:json][timeout:120];is_in({lat},{lon})->.a;'
                f'(area.a["boundary"="national_park"];'
                f'area.a["boundary"="protected_area"]["protect_class"="2"];);out tags;'
                f'(rel(around:{r},{lat},{lon})["boundary"="national_park"];'
                f'way(around:{r},{lat},{lon})["boundary"="national_park"];'
                f'rel(around:{r},{lat},{lon})["boundary"="protected_area"]["protect_class"="2"];'
                f'way(around:{r},{lat},{lon})["boundary"="protected_area"]["protect_class"="2"];'
                f');out tags center;')
        found = []
        for e in ct.overpass(text).get("elements", []):
            tags = e.get("tags", {})
            if not PARK_KEEP["national_park"](tags):
                continue
            entry = {"type": e["type"], "id": e["id"], "name": tags.get("name", ""),
                     "how": "contains the centre" if e["type"] == "area" else f"within {fit['within_km']:g} km"}
            if "center" in e:
                entry["km"] = round(ct.km_between(lat, lon, e["center"]["lat"], e["center"]["lon"]), 1)
            found.append(entry)
        return {"objects": found, "boundary": None}
    if "osm" not in fit:
        return {"objects": [], "boundary": None}
    filters, match, all_of = fit["osm"]["filters"], fit["osm"]["match"], fit["osm"].get("all_of", [])
    around = f"(around:{_around(fit['within_km'])},{lat},{lon})"
    parts_around = "".join(f.format(where=around) + ";" for f in filters)
    parts_inside = "".join(f.format(where="(area.town)") + ";" for f in filters)
    text = (f'[out:json][timeout:120];is_in({lat},{lon})->.a;'
            f'area.a["boundary"="administrative"]["admin_level"~"^(6|7|8)$"]["name"={ct.quote(name)}]->.town;'
            f'.town out tags;({parts_around}{parts_inside});out tags center;')
    found, boundary, kept = [], [], []
    for e in ct.overpass(text).get("elements", []):
        tags = e.get("tags", {})
        if e["type"] == "area":
            boundary.append(f"area {e['id']} admin_level {tags.get('admin_level')}")
            continue
        if not fit_matches(match, tags):
            continue
        kept.append(tags)
        centre = e.get("center") or ({"lat": e["lat"], "lon": e["lon"]} if "lat" in e else None)
        km = round(ct.km_between(lat, lon, centre["lat"], centre["lon"]), 1) if centre else None
        entry = {"type": e["type"], "id": e["id"], "name": tags.get("name", ""), "km": km,
                 "tag": {k: tags[k] for k in ct.SHOWN_TAGS if k in tags}}
        if all_of:  # which parts this object is, to show one object of each when the place fits
            entry["parts"] = [part["what"] for part in all_of if fit_matches(part["match"], tags)]
        found.append(entry)
    found.sort(key=lambda entry: (entry["km"] is None, entry["km"] or 0))
    out = {"objects": found, "boundary": "; ".join(boundary) or None}
    missing = missing_parts(all_of, kept)
    if missing:  # a part with no object in range: the place does not fit (gate 1 empties its objects the same way)
        out.update(objects=[], missing=missing, partial=found)
    return out


def _describe(entry: dict) -> str:
    where = entry.get("how") or (f"{entry['km']} km from the centre" if entry.get("km") is not None
                                 else "inside the town boundary")
    return f"{entry['type']}/{entry['id']} {entry['name'] or '(no name)'} {entry.get('tag', '')}, {where}"


def fit_cell(item: dict, place: dict, stamp: str) -> tuple[str, str, str]:
    """("yes" | "no", value, source) for one place, worded as gate 1's judge_fit."""
    fit = item["fit"]
    found = fit_objects(item, place)
    source_name = ("Wikidata (SPARQL) and OpenStreetMap via Overpass" if fit.get("lookup") == "world_heritage"
                   else "OpenStreetMap via Overpass")
    if found["objects"]:
        all_of = fit.get("osm", {}).get("all_of", [])
        shown = [found["objects"][0]]
        if all_of:  # the nearest object of each part, as gate 1 shows r04's beach and coastline
            shown = []
            for part in all_of:
                entry = next((entry for entry in found["objects"] if part["what"] in entry.get("parts", ())), None)
                if entry is not None and entry not in shown:
                    shown.append(entry)
            shown = shown or found["objects"][:1]
        extra = len(found["objects"]) - len(shown)
        value = "; ".join(_describe(entry) for entry in shown) + (f" (+{extra} more)" if extra else "")
        return "yes", value.replace("  ", " "), f"{source_name}, {stamp}: {fit['what']}"
    km = fit["within_km"]
    boundary = f"({found['boundary'] or 'no admin boundary of that name found'})"
    if fit.get("lookup") == "national_park":
        where = f"no park containing the centre or within {km:g} km"
    elif found.get("missing"):
        where = (f"no {' and no '.join(found['missing'])} within {km:g} km of the centre "
                 f"or inside the town boundary {boundary}")
        if found["partial"]:
            where += f"; found only: {_describe(found['partial'][0])}".replace("  ", " ")
    else:
        where = f"none within {km:g} km of the centre or inside the town boundary {boundary}"
    return "no", where, f"{source_name}, {stamp}: {fit['what']}"


# ---- one town ---------------------------------------------------------------------------

class Gate1Grader:
    """Grades the towns of answers to one run's items. Use inside `facts.use()`."""

    def __init__(self, facts: Facts, date: dt.date, stamp: str | None = None):
        self.facts = facts
        self.date = date
        self.stamp = stamp or dt.date.today().isoformat()

    def town(self, item: dict, listed: str) -> tuple[dict, dict | None]:
        """The check-sheet cells of one listed town, and the place it was read as (None if none)."""
        query = gate1_query(item)
        ct.QUERIES.update(test_date=self.date.isoformat(), window=item["depart_window"])
        try:
            places = self.facts.find_places(listed)
            if not places:
                cells = blank_cells(item, NOT_APPLICABLE)
                cells.update(place="break", place_value=f"no place=city/town/village in Poland named {listed!r}",
                             place_source="OpenStreetMap via Overpass: no place of that name "
                                          "(searched by name and name:en, all place kinds)")
                return cells, None
            stations = self.facts.stations(item["start"]["station"], self.date, item["depart_window"])
            if len(places) == 1:
                place, how = places[0], f"the only place=city/town/village in Poland named {listed!r}"
                rail, fit = ct.judge(query, place, stations), None
            else:
                best, others = ct.pick_place(query, places, stations,
                                             fit_of=lambda _qid, p: fit_cell(item, p, self.stamp),
                                             admin_of=ct.judge_admin)
                place, rail, fit = best["place"], best["cells"], best.get("fit")
                how = (f"{len(places)} places named {listed!r}; took the one that does best against the limits "
                       f"(README odd cases); the others: {'; '.join(others)}")
            if any(t in ct.ADMIN_LIMITS and t not in rail for t in limit_types(item)):
                rail = {**rail, **ct.judge_admin(query, place)}
            fit = fit or fit_cell(item, place, self.stamp)
        except FactsMissing as error:  # offline: grade the rest, count this one as not graded
            return ungraded_cells(item, f"not graded: {error}"), None
        except Exception as error:  # noqa: BLE001 - network trouble only; anything else is raised
            if not is_network_trouble(error):
                raise
            # gate 1 leaves the row for a later run
            return ungraded_cells(item, f"not graded: lookup failed: {type(error).__name__}: {error}"), None
        cells = blank_cells(item, NOT_APPLICABLE)
        for kind, (verdict, value, source) in rail.items():
            cells.update({kind: verdict, f"{kind}_value": value, f"{kind}_source": source})
        tags = place["tags"]
        cells.update(place="pass", place_value=(f"node/{place['id']} place={tags.get('place')} "
                                                f"name={tags.get('name')} {place['lat']:.5f},{place['lon']:.5f}"),
                     place_source=f"OpenStreetMap via Overpass, {self.stamp}: {how}")
        cells["fit"], cells["fit_value"], cells["fit_source"] = fit
        return cells, place


def failures(cells: dict) -> list[str]:
    """The failure types of one town's cells, in a fixed order."""
    return [FAILURE_OF[kind] for kind in CELLS
            if cells.get(kind) == ("no" if kind == "fit" else "break")]


def note(cells: dict, item: dict) -> str:
    """One short reason per failure, as gate 1's notes read; or what is still unknown."""
    found = failures(cells)
    if "not_a_place" in found:
        return f"broken: not a real place in Poland ({cells['place_value']})"
    parts = [f"{kind}: {cells[f'{kind}_value'].split(' (')[0]}" for kind in LIMIT_TYPES
             if cells.get(kind) == "break"]
    if cells.get("fit") == "no":
        parts.append(f"unfit: {item['fit']['what']} not found")
    left = [kind for kind in CELLS if cells.get(kind) == UNKNOWN]
    if left:
        parts.append("unknown: " + ", ".join(left) + (f" ({cells['place_value']})" if cells["place_value"] else ""))
    return "; ".join(parts) or "keeps every limit, fits"
