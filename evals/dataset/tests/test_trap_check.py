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
import urllib.error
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
        park = trap_check.gate1_rule({"what": "a park", "lookup": "national_park", "within_km": 5.0})
        self.assertTrue(park["park"])
        self.assertTrue(park["keep"]({"boundary": "national_park"}))
        whs = trap_check.gate1_rule({"what": "UNESCO", "lookup": "world_heritage", "within_km": 3.0,
                                     "osm": {"filters": ["nwr{where}"], "match": {"heritage:operator": {"has": "whc"}}}})
        self.assertTrue(whs["wikidata_whs"])


    def test_all_of_parts_become_gate1s_all_of_check(self):
        fit = [item for item in map(json.loads, (DEFAULT_ROOT / "dev.jsonl").read_text(encoding="utf-8").splitlines())
               if item["id"] == "d16"][0]["fit"]
        rule = trap_check.gate1_rule(fit)
        self.assertEqual(list(rule["all_of"]), ["natural=beach area", "natural=coastline way"])
        self.assertTrue(rule["all_of"]["natural=beach area"]({"natural": "beach"}))
        self.assertFalse(rule["all_of"]["natural=beach area"]({"natural": "coastline"}))
        self.assertTrue(rule["keep"]({"natural": "coastline"}))
        self.assertFalse(rule["keep"]({"natural": "sand"}))

        def found(*kinds: str) -> dict:
            answer = {"elements": [{"type": "way", "id": n, "center": {"lat": 54.5, "lon": 18.55},
                                    "tags": {"natural": kind}} for n, kind in enumerate(kinds, start=1)]}
            trap_check.check_towns.FIT[trap_check.TRAP_RULE_ID] = rule
            try:
                with mock.patch.object(trap_check.check_towns, "overpass", lambda q: answer):
                    return trap_check.check_towns.fit_objects(trap_check.TRAP_RULE_ID, place(9, "Morze", 54.5, 18.55))
            finally:
                del trap_check.check_towns.FIT[trap_check.TRAP_RULE_ID]

        self.assertEqual(found("coastline")["objects"], [], "a coastline alone does not fit")
        self.assertEqual(found("coastline")["missing"], ["natural=beach area"])
        self.assertEqual(found("beach")["objects"], [], "a lake beach alone does not fit")
        self.assertEqual(len(found("beach", "coastline")["objects"]), 2)

    def test_a_match_broader_than_its_parts_keeps_only_objects_a_part_matches(self):
        fit = dict(trap_item()["fit"], osm={
            "filters": ["way{where}[\"natural\"]"],
            "match": {"natural": {"in": ["beach", "coastline", "sand"]}},
            "all_of": [{"what": "beach area", "match": {"natural": "beach"}},
                       {"what": "coastline way", "match": {"natural": "coastline"}}]})
        rule = trap_check.gate1_rule(fit)
        self.assertTrue(rule["keep"]({"natural": "beach"}))
        self.assertFalse(rule["keep"]({"natural": "sand"}), "the match keeps sand, but no part asks for it")

        def found(*kinds: str) -> dict:
            answer = {"elements": [{"type": "way", "id": n, "center": {"lat": 54.5, "lon": 18.55},
                                    "tags": {"natural": kind}} for n, kind in enumerate(kinds, start=1)]}
            trap_check.check_towns.FIT[trap_check.TRAP_RULE_ID] = rule
            try:
                with mock.patch.object(trap_check.check_towns, "overpass", lambda q: answer):
                    return trap_check.check_towns.fit_objects(trap_check.TRAP_RULE_ID, place(9, "Morze", 54.5, 18.55))
            finally:
                del trap_check.check_towns.FIT[trap_check.TRAP_RULE_ID]

        self.assertEqual(found("sand", "beach")["objects"], [], "sand does not stand in for the coastline")
        self.assertEqual(found("sand", "beach")["missing"], ["coastline way"])
        both = found("sand", "beach", "coastline")["objects"]
        self.assertEqual(sorted(o["id"] for o in both), [2, 3], "the sand way is not listed as a fit object")

    def test_a_radius_gate1_does_not_use_is_refused(self):
        fit = trap_item()["fit"]
        for within_km in (2.0, 5.0, 3.5):
            with self.subTest(within_km=within_km), self.assertRaisesRegex(ValueError, "looks 3 km around"):
                trap_check.gate1_rule({**fit, "within_km": within_km})
        park = {"what": "a park", "lookup": "national_park", "within_km": 5.0}
        self.assertTrue(trap_check.gate1_rule(park)["park"])
        with self.assertRaisesRegex(ValueError, "looks 5 km around"):
            trap_check.gate1_rule({**park, "within_km": 3.0})
        whs = {"what": "UNESCO", "lookup": "world_heritage", "within_km": 3.0,
               "osm": {"filters": ["nwr{where}"], "match": {"heritage:operator": {"has": "whc"}}}}
        self.assertTrue(trap_check.gate1_rule(whs)["wikidata_whs"])

    def test_every_dev_rule_has_gate1s_radius(self):
        for item in map(json.loads, (DEFAULT_ROOT / "dev.jsonl").read_text(encoding="utf-8").splitlines()):
            with self.subTest(item=item["id"]):
                self.assertIsNone(trap_check.radius_problem(item["fit"]))

    def test_all_of_parts_need_different_names(self):
        part = {"what": "a beach", "match": {"natural": "beach"}}
        fit = {"what": "x", "within_km": 3.0,
               "osm": {"filters": ["way{where}"], "match": {"natural": "beach"}, "all_of": [part, part]}}
        with self.assertRaisesRegex(ValueError, "different names"):
            trap_check.gate1_rule(fit)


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
    def run_main(self, items: list[dict], objects: dict, *argv: str, facts: bool = True) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "heldout.jsonl"
            path.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
            out, self.err = io.StringIO(), io.StringIO()
            facts_args = ["--facts", f"{folder}/facts"] if facts else []
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(self.err):
                code = trap_check.main([str(path), "--date", DAY.isoformat(), *facts_args, *argv],
                                       Fakes(objects).sources())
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
        saved = {name: getattr(check_towns, name)
                 for name in ("GTFS_PATH", "CHECK_DIR", "CACHE_DIR", "OVERPASS_URL", "overpass")}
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
            self.assertIs(check_towns.overpass, trap_check.polite_overpass, "gate 1's checks ask politely too")
        self.assertEqual(check_towns.OVERPASS_URL, saved["OVERPASS_URL"])

    def test_a_trap_with_another_radius_exits_2_before_any_lookup(self):
        item = trap_item()
        item["fit"]["within_km"] = 5.0
        code, out = self.run_main([item], {3: [castle(30)]})
        self.assertEqual(code, 2)
        self.assertIn("heldout.jsonl:1: fit.within_km: 5.0, but gate 1's check looks 3 km", self.err.getvalue())
        self.assertEqual(out, "")

    def test_held_out_items_without_a_facts_folder_exit_2(self):
        code, out = self.run_main([trap_item()], {3: [castle(30)]}, facts=False)
        self.assertEqual(code, 2)
        self.assertIn("held-out items need --facts", self.err.getvalue())
        self.assertNotIn("h01", out, "nothing is checked, so nothing is looked up")

    def test_a_date_must_be_a_saturday_inside_the_snapshot(self):
        for day, why in (("2026-12-06", "Sunday"), ("2027-01-02", "outside the timetable snapshot"),
                         ("2026-11-21", "outside the timetable snapshot")):
            with self.subTest(day=day):
                code, out = self.run_main([trap_item()], {3: [castle(30)]}, "--date", day)
                self.assertEqual(code, 2)
                self.assertIn(f"--date {day}: ", self.err.getvalue())
                self.assertIn(why, self.err.getvalue())
                self.assertEqual(out, "")
        self.assertEqual(self.run_main([trap_item()], {3: [castle(30)]}, "--date", "2026-12-12")[0], 0)

    def test_held_out_items_may_not_use_the_public_facts_folder(self):
        with tempfile.TemporaryDirectory() as data, mock.patch.dict("os.environ", {"WAYMARK_DATA_DIR": data}):
            public = trap_check.facts_dir(trap_check.load_snapshot())
            for facts in (public, Path(data) / "x" / ".." / public.relative_to(data)):
                with self.subTest(facts=str(facts)):
                    code, out = self.run_main([trap_item()], {3: [castle(30)]}, "--facts", str(facts))
                    self.assertEqual(code, 2)
                    self.assertIn("must not use the snapshot's facts folder", self.err.getvalue())
                    self.assertEqual(out, "")

    def test_an_unreachable_overpass_exits_2_naming_instance_and_facts_folder(self):
        class Offline(Fakes):
            def places_near(self, stations, km):
                raise urllib.error.URLError("Temporary failure in name resolution")

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "heldout.jsonl"
            path.write_text(json.dumps(trap_item(), ensure_ascii=False) + "\n", encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = trap_check.main([str(path), "--date", DAY.isoformat(), "--facts", f"{folder}/facts",
                                        "--overpass", "https://example.org/api/interpreter"],
                                       Offline({}).sources())
        self.assertEqual(code, 2)
        self.assertIn("https://example.org/api/interpreter", err.getvalue())
        self.assertIn(f"{folder}/facts", err.getvalue())
        self.assertIn("name resolution", err.getvalue())

    def test_dev_items_may_use_the_snapshots_facts_folder(self):
        dev = trap_item(id="d01", split="dev")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dev.jsonl"
            path.write_text(json.dumps(dev, ensure_ascii=False) + "\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = trap_check.main([str(path), "--date", DAY.isoformat()], Fakes({3: [castle(30)]}).sources())
        self.assertEqual(code, 0)

    def test_an_invalid_file_or_unknown_id_exits_2(self):
        self.assertEqual(self.run_main([trap_item(id="d01")], {})[0], 2)
        self.assertEqual(self.run_main([trap_item()], {}, "--ids", "h09")[0], 2)


# ---- Overpass, politely -------------------------------------------------------------------------

INTERPRETER = "https://overpass.example.org/api/interpreter"
FREE = "Connected as: 1\nRate limit: 2\n2 slots available now.\nCurrently running queries:\n"
BUSY = ("Connected as: 1\nRate limit: 2\nSlot available after: 2026-11-30T14:00:51Z, in 51 seconds.\n"
        "Slot available after: 2026-11-30T14:00:23Z, in 23 seconds.\nCurrently running queries:\n")


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class FakeOverpass:
    """An Overpass instance: GET answers the status page, POST the next of `answers` (an exception is raised)."""

    def __init__(self, answers: list, statuses: list[str] | None = None):
        self.answers, self.statuses, self.log = list(answers), list(statuses or []), []

    def __call__(self, request, timeout):
        if request.get_method() == "GET":
            self.log.append(("status", request.full_url))
            return FakeResponse((self.statuses.pop(0) if self.statuses else FREE).encode())
        self.log.append(("query", request.full_url, request.get_header("User-agent")))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(json.dumps(answer).encode())


def http_error(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = {"Retry-After": retry_after} if retry_after else {}
    return urllib.error.HTTPError(INTERPRETER, code, "busy", headers, io.BytesIO(b""))


class PoliteOverpassTest(unittest.TestCase):
    QUERY = '[out:json];node["place"="town"](50,19,51,20);out body;'
    ANSWER = {"elements": [{"type": "node", "id": 7}]}

    def setUp(self):
        from evals.gate1 import check_towns
        self.check_towns = check_towns
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patcher = mock.patch.multiple(check_towns, CACHE_DIR=Path(folder.name) / "overpass", OVERPASS_URL=INTERPRETER)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.slept: list[float] = []

    def ask(self, server: FakeOverpass) -> dict:
        with contextlib.redirect_stderr(io.StringIO()):
            return trap_check.polite_overpass(self.QUERY, opener=server, sleep=self.slept.append)

    def test_the_status_page_sits_next_to_the_interpreter(self):
        self.assertEqual(trap_check.status_url(INTERPRETER), "https://overpass.example.org/api/status")
        self.assertEqual(trap_check.status_url("https://maps.mail.ru/osm/tools/overpass/api/interpreter/"),
                         "https://maps.mail.ru/osm/tools/overpass/api/status")
        self.assertEqual(trap_check.status_url("https://example.org/api"), "")

    def test_the_status_page_says_how_long_until_a_slot_is_free(self):
        self.assertEqual(trap_check.slot_wait(FREE), 0.0)
        self.assertEqual(trap_check.slot_wait(BUSY), 23.0, "the first slot to free up")
        self.assertEqual(trap_check.slot_wait("Rate limit: 2\n0 slots available now.\n"), None)
        self.assertEqual(trap_check.slot_wait("Rate limit: 0\n"), None, "no rate limit: just ask")
        self.assertEqual(trap_check.slot_wait("Slot available after: 2026-11-30T14:00:00Z, in -2 seconds."), 0.0)

    def test_a_query_waits_for_a_free_slot_and_is_stored_once(self):
        server = FakeOverpass([self.ANSWER], statuses=[BUSY, FREE])
        self.assertEqual(self.ask(server), self.ANSWER)
        self.assertEqual([entry[0] for entry in server.log], ["status", "status", "query"])
        self.assertEqual(server.log[-1][1:], (INTERPRETER, self.check_towns.USER_AGENT), "a generic User-Agent")
        self.assertEqual(self.slept, [24.0, trap_check.QUERY_PAUSE])
        stored = json.loads(next(self.check_towns.CACHE_DIR.iterdir()).read_text(encoding="utf-8"))
        self.assertEqual((stored["endpoint"], stored["query"]), (INTERPRETER, self.QUERY))
        again = FakeOverpass([])
        self.assertEqual(self.ask(again), self.ANSWER)
        self.assertEqual(again.log, [], "a stored answer sends nothing")

    def test_gate1_reads_the_stored_answer_without_the_network(self):
        original = self.check_towns.overpass
        self.ask(FakeOverpass([self.ANSWER]))
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("no network")):
            self.assertEqual(original(self.QUERY), self.ANSWER)

    def test_http_429_waits_as_long_as_retry_after_asks(self):
        server = FakeOverpass([http_error(429, "120"), self.ANSWER])
        self.assertEqual(self.ask(server), self.ANSWER)
        self.assertEqual(self.slept, [120.0, trap_check.QUERY_PAUSE])

    def test_a_busy_server_gets_growing_waits_then_the_error(self):
        busy = {"elements": [], "remark": "runtime error: open64: 0 Success. The server is probably too busy."}
        server = FakeOverpass([http_error(504), busy, urllib.error.URLError("reset"), busy])
        with self.assertRaisesRegex(RuntimeError, "too busy"):
            self.ask(server)
        self.assertEqual(self.slept, [30.0, 60.0, 120.0], "no wait after the last try")
        self.assertEqual(sum(entry[0] == "query" for entry in server.log), trap_check.OVERPASS_TRIES)
        self.assertEqual(list(self.check_towns.CACHE_DIR.glob("*.json")), [], "a failure is not stored")

    def test_a_bad_query_is_not_sent_again(self):
        server = FakeOverpass([http_error(400)])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.ask(server)
        caught.exception.close()
        self.assertEqual(self.slept, [])

    def test_an_unreachable_status_page_does_not_block_the_query(self):
        def opener(request, timeout):
            if request.get_method() == "GET":
                raise urllib.error.URLError("no status page")
            return FakeResponse(json.dumps(self.ANSWER).encode())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(trap_check.polite_overpass(self.QUERY, opener=opener, sleep=self.slept.append),
                             self.ANSWER)


if __name__ == "__main__":
    unittest.main()
