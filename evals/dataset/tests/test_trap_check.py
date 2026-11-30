"""Tests for trap_check on a small fake table: 0 fits passes, 1 fit fails.

The rail limits go through gate 1's own judge; the timetable, Overpass and Wikidata are fakes.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.dataset import trap_check
from evals.dataset.fit_rule import fit_matches
from evals.dataset.load import DEFAULT_ROOT
from evals.gate1.check_towns import QUERIES, km_between

DAY = dt.date(2026, 12, 5)
LATER = dt.date(2026, 12, 12)


def row(station_id: str, name: str, lat: float, minutes: float | str = "", direct: float | str = "") -> dict:
    """One station-table row in the shape of gate 1's train_time.station_table."""
    return {"station_id": station_id, "station": name, "lat": lat, "lon": 20.0, "calls_that_day": 10,
            "fastest_min": minutes, "departure": "08:00" if minutes != "" else "", "arrival": "09:00",
            "changes": 0, "uses_bus": "no", "legs": "fake", "direct_min": direct, "direct_departure": "08:00",
            "direct_arrival": "09:00", "direct_train": "R 1" if direct != "" else ""}


TABLE = [row("S0", "Startowo Główne", 50.0),         # the start
         row("S1", "Zamkowo", 50.5, 60),               # in the 2-hour limit, changes needed
         row("S2", "Dalekowo", 51.5, 300)]             # outside it


def place(node_id: int, name: str, lat: float, lon: float = 20.0) -> dict:
    return {"id": node_id, "lat": lat, "lon": lon, "tags": {"name": name, "place": "town"}}


PLACES = [place(1, "Startowo", 50.005), place(2, "Zamkowo", 50.505), place(3, "Dalekowo", 51.505),
          place(4, "Pustkowo", 50.5, 20.12)]  # about 8.5 km from Zamkowo's station: breaks "no car"


def trap_item(**changes) -> dict:
    """Dev item d01 (castles within 2 hours, no car) moved to a fake start and made a trap."""
    item = json.loads((DEFAULT_ROOT / "dev.jsonl").read_text(encoding="utf-8").splitlines()[0])
    item.update({"id": "h01", "split": "heldout", "origin": "new", "trap": True,
                 "start": {"city": "Startowo", "station": "Startowo Główne"},
                 "written": {"on": "2026-11-30", "by": "a test", "blind": True}, **changes})
    return item


class Fakes:
    """Sources backed by the table above; `objects` maps a place id to the OSM objects around it."""

    def __init__(self, objects: dict[int, list[dict]], tables: dict[dt.date, list[dict]] | None = None,
                 admin: dict[int, dict] | None = None):
        self.objects, self.tables, self.admin_cells = objects, tables or {}, admin or {}
        self.fit_calls: list[list[int]] = []

    def sources(self) -> trap_check.Sources:
        return trap_check.Sources(stations=self.stations, places_near=self.places_near, fits=self.fits,
                                  admin=lambda item, p: self.admin_cells.get(p["id"], {}))

    def stations(self, item: dict, day: dt.date) -> tuple[list[dict], str]:
        return self.tables.get(day, TABLE), "S0"

    def places_near(self, stations: list[dict], km: float) -> list[dict]:
        return [p for p in PLACES
                if any(km_between(p["lat"], p["lon"], float(s["lat"]), float(s["lon"])) <= km for s in stations)]

    def fits(self, item: dict, places: list[dict]) -> dict[int, list[dict]]:
        self.fit_calls.append([p["id"] for p in places])
        match = item["fit"]["osm"]["match"]
        found = {p["id"]: [o for o in self.objects.get(p["id"], []) if fit_matches(match, o["tags"])]
                 for p in places}
        return {pid: objects for pid, objects in found.items() if objects}


def castle(object_id: int, castle_type: str | None = None) -> dict:
    tags = {"historic": "castle", **({"castle_type": castle_type} if castle_type else {})}
    return {"type": "way", "id": object_id, "name": f"Zamek {object_id}", "km": 0.4, "tags": tags}


class CheckItemTest(unittest.TestCase):
    def test_zero_fits_passes(self):
        fakes = Fakes({2: [castle(20, "manor")], 3: [castle(30)], 4: [castle(40)]})
        report = trap_check.check_item(trap_item(), [DAY], fakes.sources())
        self.assertTrue(report.ok)
        self.assertEqual([p["tags"]["name"] for p in report.kept], ["Startowo", "Zamkowo"])
        self.assertEqual(fakes.fit_calls, [[1, 2]], "the fit check runs on every place that keeps the limits")
        self.assertEqual(report.stations, 2, "the start and Zamkowo")

    def test_one_fit_fails(self):
        report = trap_check.check_item(trap_item(), [DAY], Fakes({2: [castle(21)]}).sources())
        self.assertFalse(report.ok)
        self.assertEqual([hit["place"]["tags"]["name"] for hit in report.fitting], ["Zamkowo"])

    def test_the_start_city_counts(self):
        report = trap_check.check_item(trap_item(), [DAY], Fakes({1: [castle(10)]}).sources())
        self.assertEqual([hit["place"]["tags"]["name"] for hit in report.fitting], ["Startowo"])

    def test_a_place_kept_on_any_day_counts(self):
        slow = [row("S0", "Startowo Główne", 50.0), row("S1", "Zamkowo", 50.5, 200)]
        fakes = Fakes({2: [castle(21)]}, tables={DAY: slow})
        self.assertTrue(trap_check.check_item(trap_item(), [DAY], fakes.sources()).ok)
        self.assertFalse(trap_check.check_item(trap_item(), [DAY, LATER], fakes.sources()).ok)

    def test_a_direct_question_needs_a_direct_train(self):
        item = trap_item()
        item["limits"][1] = {"type": "direct_train", "rule": "one train", "source": "GTFS feed"}
        item["limits"][2].update(direct_only=True, station_within_km=5.0)
        fakes = Fakes({2: [castle(21)]})
        self.assertTrue(trap_check.check_item(item, [DAY], fakes.sources()).ok, "Zamkowo needs a change")
        direct = [row("S0", "Startowo Główne", 50.0), row("S1", "Zamkowo", 50.5, 60, 70)]
        fakes = Fakes({2: [castle(21)]}, tables={DAY: direct})
        self.assertFalse(trap_check.check_item(item, [DAY], fakes.sources()).ok)

    def test_region_and_population_limits(self):
        item = trap_item()
        item["limits"].insert(1, {"type": "population", "rule": "under 5,000 residents", "under": 5000,
                                  "source": "Wikidata"})
        too_big = Fakes({2: [castle(21)]}, admin={2: {"population": ("break", "12,000", "Wikidata")}})
        self.assertTrue(trap_check.check_item(item, [DAY], too_big.sources()).ok)
        unknown = Fakes({2: [castle(21)]}, admin={2: {"population": ("unknown", "no P1082", "Wikidata")}})
        self.assertFalse(trap_check.check_item(item, [DAY], unknown.sources()).ok, "a missing fact never passes a trap")

    def test_gate1_state_is_restored(self):
        before = dict(QUERIES)
        trap_check.check_item(trap_item(), [DAY], Fakes({}).sources())
        self.assertEqual(dict(QUERIES), before)


class RuleShapeTest(unittest.TestCase):
    def test_a_tag_rule_becomes_a_gate1_fit_entry(self):
        rule = trap_check.gate1_rule(trap_item()["fit"])
        self.assertEqual(rule["filters"], ['nwr{where}["historic"="castle"]'])
        self.assertTrue(rule["keep"]({"historic": "castle"}))
        self.assertFalse(rule["keep"]({"historic": "castle", "castle_type": "manor"}))

    def test_lookups_use_gate1s_own_checks(self):
        park = trap_check.gate1_rule({"what": "a park", "lookup": "national_park"})
        self.assertTrue(park["park"])
        self.assertTrue(park["keep"]({"boundary": "national_park"}))
        whs = trap_check.gate1_rule({"what": "UNESCO", "lookup": "world_heritage",
                                     "osm": {"filters": ["nwr{where}"], "match": {"heritage:operator": {"has": "whc"}}}})
        self.assertTrue(whs["wikidata_whs"])


class PrefilterTest(unittest.TestCase):
    def test_the_box_is_wide_enough_on_every_side(self):
        south, west, north, east = trap_check.widened_box(PLACES, 30.0)
        lats, lons = [p["lat"] for p in PLACES], [p["lon"] for p in PLACES]
        self.assertGreaterEqual(km_between(min(lats), 20.0, south, 20.0), 30.0)
        self.assertGreaterEqual(km_between(max(lats), 20.0, north, 20.0), 30.0)
        # east-west, measured at the northern edge, where a degree of longitude is shortest
        self.assertGreaterEqual(km_between(max(lats), min(lons), max(lats), west), 30.0)
        self.assertGreaterEqual(km_between(max(lats), max(lons), max(lats), east), 30.0)

    def test_only_places_near_a_matching_object_go_on(self):
        answer = {"elements": [
            {"type": "way", "id": 1, "center": {"lat": 50.52, "lon": 20.0}, "tags": {"historic": "castle"}},
            {"type": "node", "id": 2, "lat": 50.0, "lon": 20.0, "tags": {"historic": "castle", "castle_type": "manor"}},
        ]}
        sent = []
        with mock.patch.object(trap_check.check_towns, "overpass", lambda q: sent.append(q) or answer):
            near = trap_check.near_any_object(trap_item()["fit"], PLACES)
        self.assertEqual([p["tags"]["name"] for p in near], ["Zamkowo", "Pustkowo"],
                         "Startowo is far from the castle, and the manor near it does not match")
        self.assertEqual(len(sent), 1)
        self.assertRegex(sent[0], r'^\[out:json\]\[timeout:180\];\(nwr\(\d+\.\d{4},\d+\.\d{4},\d+\.\d{4},\d+\.\d{4}\)'
                                  r'\["historic"="castle"\];\);out tags center;$')


class RealSourcesTest(unittest.TestCase):
    """The Overpass-backed sources, with Overpass and Wikidata faked."""

    def test_places_near_keeps_only_places_within_the_radius(self):
        answer = {"elements": [dict(id=p["id"], lat=p["lat"], lon=p["lon"], tags=p["tags"]) for p in PLACES]}
        sent = []
        with mock.patch.object(trap_check.check_towns, "overpass", lambda q: sent.append(q) or answer):
            near = trap_check.overpass_places_near(TABLE[:2], 2.2)
        self.assertEqual([p["tags"]["name"] for p in near], ["Startowo", "Zamkowo"])
        self.assertEqual(len(sent), 1, "one box query for all the stations")
        self.assertIn('node["place"~"^(city|town|village)$"](', sent[0])
        self.assertEqual(trap_check.overpass_places_near([], 2.0), [])

    def test_admin_adds_the_inside_poland_cell(self):
        item = trap_item()
        with mock.patch.object(trap_check.check_towns, "judge_admin", return_value={}), \
                mock.patch.object(trap_check.check_towns, "in_poland", return_value=False):
            cells = trap_check.overpass_admin(item, PLACES[1])
        self.assertEqual(cells["place"][0], "break")

    def test_a_fitting_place_outside_poland_does_not_break_a_trap(self):
        fakes = Fakes({2: [castle(21)]}, admin={2: {"place": ("break", "outside Poland", "OSM")}})
        self.assertTrue(trap_check.check_item(trap_item(), [DAY], fakes.sources()).ok)


class CommandTest(unittest.TestCase):
    def run_main(self, items: list[dict], objects: dict, *argv: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "heldout.jsonl"
            path.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = trap_check.main([str(path), "--date", DAY.isoformat(), *argv], Fakes(objects).sources())
        return code, out.getvalue()

    def test_a_good_trap_exits_0(self):
        code, out = self.run_main([trap_item()], {3: [castle(30)]})
        self.assertEqual(code, 0)
        self.assertIn("h01 (trap): from Startowo Główne, on 2026-12-05", out)
        self.assertIn("OK: no place that keeps every limit fits", out)

    def test_a_broken_trap_exits_1_and_prints_the_place(self):
        code, out = self.run_main([trap_item()], {2: [castle(21)]})
        self.assertEqual(code, 1)
        self.assertIn("FITS: Zamkowo (node/2): way/21 Zamek 21 0.4 km from the centre", out)
        self.assertIn("1 item(s) checked, 1 broken trap(s)", out)

    def test_items_that_are_not_traps_are_skipped_unless_named(self):
        normal = trap_item(id="h02", trap=False)
        code, out = self.run_main([normal], {2: [castle(21)]})
        self.assertEqual(code, 0)
        self.assertIn("no trap items to check", out)
        code, out = self.run_main([normal], {2: [castle(21)]}, "--ids", "h02")
        self.assertEqual(code, 0, "a normal item may fit")
        self.assertIn("h02 (not a trap)", out)

    def test_real_runs_point_gate1_at_the_local_data_and_the_chosen_overpass(self):
        from evals.gate1 import check_towns
        saved = {name: getattr(check_towns, name) for name in ("GTFS_PATH", "CHECK_DIR", "CACHE_DIR", "OVERPASS_URL")}
        with tempfile.TemporaryDirectory() as folder, mock.patch.multiple(check_towns, **saved), \
                mock.patch.dict("os.environ", {"WAYMARK_DATA_DIR": folder}):
            path = Path(folder) / "heldout.jsonl"
            path.write_text(json.dumps(trap_item(), ensure_ascii=False) + "\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = trap_check.main([str(path), "--facts", f"{folder}/facts", "--overpass", "https://example.org/api"])
            self.assertEqual(code, 2, "no timetable in the data folder")
            self.assertIn("set WAYMARK_DATA_DIR", err.getvalue())
            self.assertEqual(check_towns.GTFS_PATH, Path(folder) / "gtfs" / "polish_trains.zip")
            self.assertEqual(check_towns.CACHE_DIR, Path(folder) / "facts" / "overpass")
            self.assertEqual(check_towns.OVERPASS_URL, "https://example.org/api")
        self.assertEqual(check_towns.OVERPASS_URL, saved["OVERPASS_URL"])

    def test_an_invalid_file_or_unknown_id_exits_2(self):
        self.assertEqual(self.run_main([trap_item(id="d01")], {})[0], 2)
        self.assertEqual(self.run_main([trap_item()], {}, "--ids", "h09")[0], 2)


if __name__ == "__main__":
    unittest.main()
