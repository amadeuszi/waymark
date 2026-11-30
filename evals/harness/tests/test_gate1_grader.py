"""The gate 1 grader adapter: gate 1's checks on fake facts, offline grading, and gate 1's own sheet."""

from __future__ import annotations

import contextlib
import csv
import datetime as dt
import http.client
import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from evals.dataset.load import load_split
from evals.gate1 import check_towns as ct
from evals.harness import cli, paths
from evals.harness.graders import answer_row, sheet
from evals.harness.graders.facts import PLACES_QUERY_START, Facts, FactsCorrupt, FactsMissing, cache_name
from evals.harness.graders.gate1 import Gate1Grader, failures, fit_cell, fit_objects, note
from evals.harness.results import GRADES, RUN, RunFolder, result_problems

FIXTURE_ITEMS = Path(__file__).parent / "fixtures" / "items3.jsonl"
DAY = dt.date(2026, 12, 12)  # not gate 1's day, so the station table comes from the fake facts' own folder
ITEM = {
    "id": "d01", "origin": "gate1:q01", "question": "Castles near Kraków on {date}?", "trap": False,
    "start": {"city": "Kraków", "station": "Kraków Główny"}, "depart_window": "07:00-10:00",
    "limits": [{"type": "place", "rule": "a real place in Poland", "source": "OSM"},
               {"type": "no_car", "rule": "a station within 2 km", "station_within_km": 2.0, "source": "GTFS"},
               {"type": "train_time", "rule": "120 min or less", "max_minutes": 120, "passes_up_to_minutes": 130,
                "direct_only": False, "station_within_km": 2.0, "source": "GTFS"}],
    "fit": {"what": "a castle", "source": "OSM", "within_km": 3.0, "where": "within 3 km",
            "osm": {"filters": ['nwr{where}["historic"="castle"]'],
                    "match": {"historic": "castle", "castle_type": {"not": "manor"}}}},
}
PLACES = {  # name: OSM place nodes (id, lat, lon, place kind)
    "Zamkowo": [(1, 50.00, 20.00, "town")],  # a castle, a quick train
    "Daleko": [(2, 51.00, 21.00, "town")],  # a station but a slow train, no castle
    "Pustki": [(3, 52.00, 22.00, "village")],  # no station at all
    "Bliźniak": [(4, 53.00, 23.00, "village"), (5, 50.01, 20.01, "town")],  # two places: the near one is best
}
CASTLES = {1, 5}  # the places with a castle
OTHER_TAGS = {1: {"name:en": "Castleton", "wikidata": "Q1"}, 2: {"wikidata": "Q2"}}
STATIONS = [  # gate 1's station table columns
    {"station_id": "1", "station": "Zamkowo", "lat": "50.002", "lon": "20.0", "calls_that_day": "12",
     "fastest_min": "45", "departure": "07:10", "arrival": "07:55", "changes": "0", "uses_bus": "no",
     "legs": "07:10 Kraków Główny > 07:55 Zamkowo [R 1]", "direct_min": "45", "direct_departure": "07:10",
     "direct_arrival": "07:55", "direct_train": "R 1"},
    {"station_id": "2", "station": "Daleko", "lat": "51.001", "lon": "21.0", "calls_that_day": "3",
     "fastest_min": "190", "departure": "07:00", "arrival": "10:10", "changes": "1", "uses_bus": "no",
     "legs": "07:00 Kraków Główny > 10:10 Daleko [R 2]", "direct_min": "", "direct_departure": "",
     "direct_arrival": "", "direct_train": ""},
]


def fake_overpass(cache: Path, asked: list[str]):
    """Gate 1's overpass, faked: answers from PLACES and CASTLES, stored the way gate 1 stores them."""
    def overpass(query: str, *args, **kwargs) -> dict:
        asked.append(query)
        if query.startswith(PLACES_QUERY_START):  # gate 1 asks for name and name:en of each name searched
            elements = []
            for name, nodes in PLACES.items():
                for pid, lat, lon, kind in nodes:
                    tags = {"place": kind, "name": name, **OTHER_TAGS.get(pid, {})}
                    if any(f'["{key}"={ct.quote(tags[key])}]' in query for key in ("name", "name:en") if key in tags):
                        elements.append({"type": "node", "id": pid, "lat": lat, "lon": lon, "tags": tags})
        else:  # a fit query: a castle just north of places 1 and 5
            elements = [{"type": "node", "id": 100 + pid, "lat": lat + 0.001, "lon": lon,
                         "tags": {"historic": "castle", "name": f"Zamek {pid}"}}
                        for nodes in PLACES.values() for pid, lat, lon, _kind in nodes
                        if pid in CASTLES and f"is_in({lat},{lon})" in query]
        answer = {"elements": elements}
        cache.mkdir(parents=True, exist_ok=True)
        (cache / cache_name(query)).write_text(json.dumps({"at": "now", "query": query, "answer": answer}),
                                               encoding="utf-8")
        return answer
    return overpass


def write_stations(folder: Path, facts: Facts) -> None:
    path = facts.station_path(ITEM["start"]["station"], DAY, ITEM["depart_window"])
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(STATIONS[0]))
        writer.writeheader()
        writer.writerows(STATIONS)


class FakeFacts(unittest.TestCase):
    """Gate 1's own checks, on a facts folder the test writes: first online (stores), then offline."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.asked: list[str] = []
        write_stations(self.folder, Facts(self.folder))

    def tearDown(self):
        self.tmp.cleanup()

    def grade(self, names: list[str], offline: bool) -> tuple[list[dict], Facts]:
        facts = Facts(self.folder, offline=offline)
        with mock.patch.object(ct, "overpass", fake_overpass(facts.cache, self.asked)), facts.use():
            grader = Gate1Grader(facts, DAY, stamp="2026-12-01")
            return [grader.town(ITEM, name)[0] for name in names], facts

    def test_gate1_checks_decide_every_cell(self):
        cells, _ = self.grade(["Zamkowo", "Daleko", "Pustki", "Nibylandia"], offline=False)
        zamkowo, daleko, pustki, nowhere = cells
        self.assertEqual([zamkowo[k] for k in ("place", "no_car", "train_time", "fit", "region")],
                         ["pass", "pass", "pass", "yes", "n/a"])
        self.assertIn("45 min to Zamkowo", zamkowo["train_time_value"])
        self.assertEqual((daleko["train_time"], daleko["fit"]), ("break", "no"))
        self.assertEqual((pustki["no_car"], pustki["train_time"]), ("break", "break"))
        self.assertEqual(nowhere["place"], "break")
        self.assertEqual(failures(zamkowo), [])
        self.assertEqual(failures(daleko), ["train_time", "unfit"])
        self.assertEqual(failures(pustki), ["no_car", "train_time", "unfit"])
        self.assertEqual(failures(nowhere), ["not_a_place"])
        self.assertEqual(note(zamkowo, ITEM), "keeps every limit, fits")
        self.assertTrue(note(nowhere, ITEM).startswith("broken: not a real place in Poland"))

    def test_same_name_takes_the_place_that_does_best(self):
        (cells,), _ = self.grade(["Bliźniak"], offline=False)
        self.assertEqual((cells["place"], cells["no_car"], cells["fit"]), ("pass", "pass", "yes"))
        self.assertIn("node/5 ", cells["place_value"])
        self.assertIn("2 places named 'Bliźniak'", cells["place_source"])

    def test_online_names_are_searched_in_batches_first(self):
        # As gate 1 searched a question's names in one query: one Overpass call per batch, not per town.
        names = ["Zamkowo", "Daleko", "Pustki", "Nibylandia", "Bliźniak"]
        facts = Facts(self.folder, offline=False)
        with mock.patch.object(ct, "overpass", fake_overpass(facts.cache, self.asked)), facts.use(), \
                mock.patch("evals.harness.graders.facts.PLACES_BATCH", 3):
            self.assertEqual(facts.prefetch_places(names + ["Zamkowo", ""]), 5)
            searches = [q for q in self.asked if q.startswith(PLACES_QUERY_START)]
            self.assertEqual(len(searches), 2)  # 5 names, 3 a batch
            grader = Gate1Grader(facts, DAY, stamp="2026-12-01")
            cells = [grader.town(ITEM, name)[0] for name in names]
            self.assertEqual(facts.prefetch_places(names), 0)  # all stored now
        self.assertEqual([q for q in self.asked if q.startswith(PLACES_QUERY_START)], searches)
        again, _ = self.grade(names, offline=True)  # the batches are read back, offline, as any stored search
        self.assertEqual(again, cells)
        self.assertEqual(Facts(self.folder, offline=True).prefetch_places(["Nowhere"]), 0)

    def test_grade_run_searches_every_listed_name_first(self):
        from evals.harness.graders import grade_run
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["run", "--system", "replay:gate1/maps", "--items", str(FIXTURE_ITEMS),
                                       "--results-dir", tmp]), 0)
            (folder,) = [RunFolder(path) for path in Path(tmp).iterdir()]
            facts = Facts(paths.REPLAY_DIR / "facts", offline=True)
            with mock.patch.object(Facts, "prefetch_places", return_value=0) as prefetch:
                grade_run(folder, {item["id"]: item for item in cli.read_items(FIXTURE_ITEMS)}, facts,
                          tracing_backend="jsonl")
            listed = [town["name"] for answer in folder.rows("answers.jsonl") for town in answer["towns"]]
        prefetch.assert_called_once_with(listed)
        self.assertEqual(len(listed), 18)  # maps answered d01 and d04

    def test_offline_reproduces_online_from_the_stored_facts_alone(self):
        names = ["Zamkowo", "Daleko", "Bliźniak", "Nibylandia"]
        online, _ = self.grade(names, offline=False)
        before = len(self.asked)
        offline, facts = self.grade(names, offline=True)
        self.assertEqual(offline, online)
        self.assertEqual(len(self.asked), before, "offline never calls the network")
        stored = {path.name for path in (self.folder / "overpass").iterdir()}
        self.assertEqual({path.name for path in facts.used if path.parent.name == "overpass"}, stored)
        self.assertIn(facts.station_path("Kraków Główny", DAY, "07:00-10:00"), facts.used)

    def test_stored_place_searches_are_found_by_name(self):
        # gate 1 searches several names in one query: ["name"="…"] and ["name:en"="…"] for each
        self.grade(["Zamkowo", "Daleko"], offline=False)
        facts = Facts(self.folder, offline=True)
        self.assertEqual(set(facts._index()), {"Zamkowo", "Daleko"})
        self.assertEqual([p["id"] for p in facts.find_places("Daleko")], [2])
        with facts.use(), self.assertRaises(FactsMissing):
            facts.find_places("Pustki")

    def test_a_name_with_a_quote_round_trips(self):
        query = (PLACES_QUERY_START + 'node(area.pl)["place"~"^(city|town|village)$"]["name"='
                 + ct.quote('Stary "Gród"') + '];);out body;')
        cache = self.folder / "overpass"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / cache_name(query)).write_text(json.dumps({"query": query, "answer": {"elements": []}}))
        self.assertIn('Stary "Gród"', Facts(self.folder, offline=True)._index())

    def test_missing_facts_offline_leave_the_town_ungraded(self):
        (cells,), _ = self.grade(["Zamkowo"], offline=True)
        self.assertEqual([cells[k] for k in ("place", "no_car", "train_time", "fit")], ["unknown"] * 4)
        self.assertTrue(cells["place_value"].startswith("not graded: offline"))
        self.assertEqual(failures(cells), [])
        self.assertIn("unknown: place, no_car, train_time, fit", note(cells, ITEM))

    def test_network_trouble_leaves_a_town_ungraded_but_a_bug_is_raised(self):
        def failing(error):
            def overpass(query, *args, **kwargs):
                raise error
            return overpass

        trouble = (urllib.error.URLError("no route"), TimeoutError("read timed out"),
                   ConnectionResetError("reset"), http.client.IncompleteRead(b""),
                   json.JSONDecodeError("Expecting value", "<html>busy</html>", 0),  # a reply that is not JSON
                   RuntimeError("Overpass: runtime error: Query timed out in \"query\" at line 1"))
        bugs = (RuntimeError("no OSM node 7"), KeyError("lat"), TypeError("bad"), FileNotFoundError("cache"))
        for error in trouble + bugs:
            with self.subTest(repr(error)):
                facts = Facts(self.folder / repr(error)[:20], offline=False)
                with mock.patch.object(ct, "overpass", failing(error)), facts.use():
                    grader = Gate1Grader(facts, DAY, stamp="2026-12-01")
                    if error in trouble:
                        cells, _ = grader.town(ITEM, "Zamkowo")
                        self.assertTrue(cells["place_value"].startswith("not graded: lookup failed"))
                    else:
                        with self.assertRaises(type(error)):
                            grader.town(ITEM, "Zamkowo")

    def test_a_corrupt_stored_fact_stops_the_grade_naming_the_file(self):
        # A reply cut off on the network is network trouble (the town waits for a later grade); a
        # stored file cut off on disk is not: the grade stops and names the file, online or offline.
        self.grade(["Zamkowo"], offline=False)
        fit_query = next(q for q in self.asked if not q.startswith(PLACES_QUERY_START))
        cut = self.folder / "overpass" / cache_name(fit_query)
        cut.write_text('{"at": "now", "query": "[out:json', encoding="utf-8")
        sparql = self.folder / "overpass" / cache_name("a SPARQL query", "wd-")
        sparql.write_text('{"answer": {"results": ', encoding="utf-8")
        for offline in (True, False):
            with self.subTest(offline=offline):
                facts = Facts(self.folder, offline=offline)
                with facts.use():
                    with self.assertRaisesRegex(FactsCorrupt, cut.name):
                        ct.overpass(fit_query)
                    with self.assertRaisesRegex(FactsCorrupt, sparql.name):
                        ct.fetch_json("https://query.wikidata.org/sparql?q", "a SPARQL query")
                    with self.assertRaisesRegex(FactsCorrupt, cut.name):  # the name index reads every stored file
                        Gate1Grader(facts, DAY, stamp="2026-12-01").town(ITEM, "Zamkowo")

    def test_a_lookup_that_failed_is_not_asked_again_in_the_same_grade(self):
        # A busy service (WDQS answering 429 for 1,000 s) must not be retried for every town that needs it.
        calls = []

        def busy(*args, **kwargs):
            calls.append(args[0])
            raise urllib.error.HTTPError("https://query.wikidata.org/sparql", 429, "Too Many Requests", {}, None)

        facts = Facts(self.folder / "busy", offline=False)
        with mock.patch.object(ct, "overpass", busy), mock.patch.object(ct, "fetch_json", busy), facts.use():
            for _ in range(3):
                with self.assertRaises(urllib.error.HTTPError):
                    ct.fetch_json("https://query.wikidata.org/sparql?q", "the same SPARQL")
                with self.assertRaises(urllib.error.HTTPError):
                    ct.overpass("[out:json];node(1);out;")
        self.assertEqual(len(calls), 2)  # once each, then the stored failure is raised at once
        self.assertEqual(len(facts.failed), 2)

    def test_gate1_globals_are_put_back(self):
        before = (ct.CHECK_DIR, ct.CACHE_DIR, ct.overpass, dict(ct.QUERIES))
        self.grade(["Zamkowo"], offline=False)
        self.assertEqual((ct.CHECK_DIR, ct.CACHE_DIR, ct.overpass, dict(ct.QUERIES)), before)


class SameQueryText(unittest.TestCase):
    """For gate 1's questions the fit query is gate 1's, character for character, so stored facts are reused."""

    def test_every_dev_item_from_gate1_asks_what_gate1_asked(self):
        place = {"id": 7, "lat": 50.5, "lon": 19.5, "tags": {"name": "Próba \"X\"", "place": "town"}}
        items = [item for item in load_split("dev", paths.DATASET_DIR)
                 if sheet.gate1_question(item) in ct.FIT]
        self.assertGreaterEqual(len(items), 12)
        for item in items:
            with self.subTest(item["id"]):
                theirs, ours = [], []
                with mock.patch.object(ct, "whs_near", return_value=None):
                    with mock.patch.object(ct, "overpass", lambda q, *a, **k: theirs.append(q) or {}):
                        ct.fit_objects(sheet.gate1_question(item), place)
                    with mock.patch.object(ct, "overpass", lambda q, *a, **k: ours.append(q) or {}):
                        fit_objects(item, place)
                self.assertEqual(ours, theirs)


class AllOfParts(unittest.TestCase):
    """An item whose fit has `all_of` parts (d16, gate 1's r04: a beach and a coastline, both in range) fits only
    when every part is there, as gate 1 decides r04; the verdict is gate 1's for the same Overpass reply."""

    PLACE = {"id": 9, "lat": 54.5, "lon": 18.5, "tags": {"name": "Plażowo", "place": "town"}}
    BEACH = {"type": "way", "id": 11, "tags": {"natural": "beach"}, "center": {"lat": 54.501, "lon": 18.5}}
    COAST = {"type": "way", "id": 12, "tags": {"natural": "coastline"}, "center": {"lat": 54.51, "lon": 18.5}}
    CASTLE = {"type": "node", "id": 13, "lat": 54.502, "lon": 18.5, "tags": {"historic": "castle"}}

    @classmethod
    def setUpClass(cls):
        cls.items = {item["id"]: item for item in load_split("dev", paths.DATASET_DIR)}

    def grade(self, item: dict, elements: list[dict]) -> tuple[tuple, tuple]:
        """(ours, gate 1's) fit cell for one Overpass reply."""
        def reply(query, *args, **kwargs):
            return {"elements": elements}
        with mock.patch.object(ct, "overpass", reply), mock.patch.object(ct, "whs_near", return_value=None):
            return fit_cell(item, self.PLACE, "2026-11-30"), ct.judge_fit(sheet.gate1_question(item), self.PLACE)

    def test_d16_fits_only_with_a_beach_and_a_coastline(self):
        item = self.items["d16"]
        self.assertEqual(sheet.gate1_question(item), "r04")
        for name, elements, verdict, missing in (("beach only", [self.BEACH], "no", "no natural=coastline way"),
                                                 ("coastline only", [self.COAST], "no", "no natural=beach area"),
                                                 ("both", [self.COAST, self.BEACH], "yes", None),
                                                 ("neither", [], "no", None)):
            with self.subTest(name):
                ours, theirs = self.grade(item, elements)
                self.assertEqual(ours[0], verdict)
                self.assertEqual(ours[0], theirs[0], "gate 1 decides r04 the same way")
                if missing:
                    self.assertIn(missing, ours[1])
                    self.assertIn("found only:", ours[1])
        ours, _ = self.grade(item, [self.COAST, self.BEACH])
        self.assertIn("way/11", ours[1])  # one object of each part is shown, as gate 1 shows them
        self.assertIn("way/12", ours[1])

    def test_d16_objects_name_what_is_missing(self):
        with mock.patch.object(ct, "overpass", lambda q, *a, **k: {"elements": [self.BEACH]}):
            found = fit_objects(self.items["d16"], self.PLACE)
        self.assertEqual(found["objects"], [])
        self.assertEqual(found["missing"], ["natural=coastline way"])
        self.assertEqual([entry["id"] for entry in found["partial"]], [11])

    def test_an_item_without_all_of_is_unaffected(self):
        item = self.items["d01"]
        self.assertNotIn("all_of", item["fit"]["osm"])
        for name, elements, verdict in (("a castle", [self.CASTLE], "yes"), ("none", [], "no")):
            with self.subTest(name):
                ours, theirs = self.grade(item, elements)
                self.assertEqual((ours[0], theirs[0]), (verdict, verdict))
                with mock.patch.object(ct, "overpass", lambda q, *a, **k: {"elements": elements}):
                    self.assertNotIn("missing", fit_objects(item, self.PLACE))


class AnswerRows(unittest.TestCase):
    def answer(self, **changes) -> dict:
        base = {"item_id": "d01", "system": "fake", "repeat": 1, "status": "ok", "nothing_fits": False,
                "towns": [{"name": "Zamkowo"}], "error": None, "trace_id": None}
        return {**base, **changes}

    def test_a_trap_answered_with_towns_is_a_missed_trap(self):
        row = answer_row("r", self.answer(), {**ITEM, "trap": True})
        self.assertEqual((row["failure"], row["failures"]), ("missed_trap", ["missed_trap"]))

    def test_a_trap_answered_nothing_fits_passes(self):
        row = answer_row("r", self.answer(towns=[], nothing_fits=True), {**ITEM, "trap": True})
        self.assertEqual((row["failure"], row["note"]), (None, "said nothing fits"))

    def test_no_usable_list_is_a_parse_failure_and_an_error_is_not_graded_as_one(self):
        self.assertEqual(answer_row("r", self.answer(status="no_answer", towns=[]), ITEM)["failure"], "parse")
        row = answer_row("r", self.answer(status="error", towns=[], error="timeout"), ITEM)
        self.assertEqual((row["failure"], row["note"]), (None, "error: timeout"))


class SheetCheck(unittest.TestCase):
    """The grades of a gate 1 replay are compared with gate 1's decided rows; differences are printed."""

    ITEMS = {"d01": ITEM}

    def sheet_row(self, listed: str, **cells) -> dict:
        row = {"system": "maps", "query": "q01", "listed_as": listed, "counted": "yes", "place": "pass",
               "region": "n/a", "population": "n/a", "no_car": "pass", "direct_train": "n/a",
               "train_time": "pass", "fit": "yes"}
        return {**row, **cells}

    def graded(self, listed: str, **cells) -> dict:
        row = {**self.sheet_row(listed), "kind": "town", "item_id": "d01", "counted": True, "graded": True}
        return {**row, **cells}

    def test_matching_rows_give_no_difference(self):
        reference = {("q01", "zamkowo"): self.sheet_row("Zamkowo")}
        self.assertEqual(sheet.compare([self.graded("Zamkowo")], self.ITEMS, reference), [])

    def test_a_hand_settled_place_that_code_decides_otherwise_is_printed(self):
        # gate 1 settled the name by hand (a district it counted as the place); the harness's code says no place
        reference = {("q01", "nowa huta"): self.sheet_row("Nowa Huta")}
        graded = self.graded("Nowa Huta", place="break", no_car="n/a", train_time="n/a", fit="n/a")
        found = sheet.compare([graded], self.ITEMS, reference)
        self.assertEqual([(m.column, m.sheet, m.graded) for m in found][0], ("place", "pass", "break"))
        self.assertIn("settled a name with no matching place by hand", str(found[0]))

    def test_a_cell_gate1_settled_by_hand_is_printed_apart_and_is_not_a_difference(self):
        # gate 1's code left the population unknown ("settle by hand"); a person settled it in the sheet
        reference = {("q01", "zamkowo"): self.sheet_row(
            "Zamkowo", population="break", population_source="Wikidata P1082 of Q1, settled by hand 2026-11-30")}
        found = sheet.compare([self.graded("Zamkowo", population="unknown")], self.ITEMS, reference)
        self.assertEqual([(m.column, m.sheet, m.graded, m.by_hand) for m in found],
                         [("population", "break", "unknown", True)])
        self.assertIn("settled by hand in gate 1's sheet", str(found[0]))
        self.assertEqual(sheet.differences(found), [])
        # a hand-settled cell the harness decided (not unknown) is a difference
        found = sheet.compare([self.graded("Zamkowo", population="pass")], self.ITEMS, reference)
        self.assertEqual([(m.column, m.by_hand) for m in sheet.differences(found)], [("population", False)])
        # the same cell without gate 1's mark is a difference
        reference[("q01", "zamkowo")]["population_source"] = "Wikidata P1082 of Q1"
        found = sheet.compare([self.graded("Zamkowo", population="unknown")], self.ITEMS, reference)
        self.assertEqual(sheet.differences(found), found)
        self.assertFalse(found[0].by_hand)

    def test_a_place_gate1_settled_by_hand_covers_its_whole_row(self):
        # gate 1 picked another place of that name by hand (check_towns --place): every cell follows the place
        reference = {("q01", "zamkowo"): self.sheet_row(
            "Zamkowo", no_car="break", train_time="break", place_value="node/9 place=town name=Zamkowo 1,2",
            place_source="OpenStreetMap via Overpass, 2026-11-30: settled by hand: node/9 (see note)")}
        other = self.graded("Zamkowo", place_value="node/5 place=village name=Zamkowo 3,4")
        found = sheet.compare([other], self.ITEMS, reference)
        self.assertEqual(sorted((m.column, m.by_hand) for m in found), [("no_car", True), ("train_time", True)])
        self.assertEqual(sheet.differences(found), [])
        # the harness picked the same place: the hand mark exempts nothing, so a flipped cell is a difference
        same = self.graded("Zamkowo", place_value="node/9 place=town name=Zamkowo 1,2", no_car="pass")
        found = sheet.compare([same], self.ITEMS, reference)
        self.assertEqual(sorted((m.column, m.by_hand) for m in found), [("no_car", False), ("train_time", False)])
        self.assertEqual(sheet.differences(found), found)
        # a row this grade could not grade is still a difference, settled by hand or not
        found = sheet.compare([self.graded("Zamkowo", graded=False)], self.ITEMS, reference)
        self.assertEqual([(m.column, m.by_hand) for m in sheet.differences(found)], [("row", False)])

    def test_grade_prints_the_cells_settled_by_hand_apart_and_strict_passes_on_them(self):
        found = [sheet.Mismatch("d01", "Zamkowo", "population", "break", "unknown", by_hand=True)]
        out = io.StringIO()
        with mock.patch.object(sheet, "load_decided", return_value={("q01", "zamkowo"): {}}), \
                mock.patch.object(sheet, "compare", return_value=found), contextlib.redirect_stdout(out):
            differences = cli.check_against_sheet({"system": {"name": "replay:gate1/maps"}}, [], self.ITEMS)
        self.assertEqual(differences, [])
        self.assertIn("1 decided row for maps, 0 differences; 1 cell settled by hand there", out.getvalue())
        self.assertIn("d01 'Zamkowo': population is 'break'", out.getvalue())

    def test_ungraded_and_missing_rows_are_differences_and_undecided_rows_are_not_compared(self):
        reference = {("q01", "zamkowo"): self.sheet_row("Zamkowo"), ("q01", "daleko"): self.sheet_row("Daleko")}
        found = sheet.compare([self.graded("Zamkowo", graded=False), self.graded("Pustki")], self.ITEMS, reference)
        self.assertEqual(sorted((m.listed_as, m.column, m.graded) for m in found),
                         [("Daleko", "row", "missing"), ("Zamkowo", "row", "not graded")])
        self.assertFalse(sheet.decided(self.sheet_row("X", fit="unknown")))

    def test_only_gate1_replays_are_checked(self):
        self.assertEqual(sheet.sheet_system("replay:gate1/app_chatgpt"), "app_chatgpt")
        self.assertIsNone(sheet.sheet_system("nearest"))
        self.assertIsNone(sheet.sheet_system("replay:gate1/maps/../x"))


class OfflineWithoutFacts(unittest.TestCase):
    """Offline, a town with no stored facts is not graded; the grade still finishes and counts it."""

    def test_grade_counts_the_ungraded_towns_and_still_writes_valid_rows(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as empty:
            stored = Path(empty) / "overpass"  # stored facts, none of them about these towns
            stored.mkdir()
            (stored / cache_name("[out:json];node(1);out;")).write_text(
                json.dumps({"query": "[out:json];node(1);out;", "answer": {"elements": []}}), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                cli.main(["run", "--system", "replay:gate1/maps", "--split", "dev", "--results-dir", tmp])
                run_id = next(Path(tmp).iterdir()).name
                code = cli.main(["grade", run_id, "--offline", "--facts", empty, "--results-dir", tmp])
            self.assertEqual(code, 0, err.getvalue())
            self.assertIn(": 18 towns, 0 graded,", out.getvalue())
            self.assertIn("warning: 18 towns not graded (18 with facts not stored (offline))", err.getvalue())
            rows = RunFolder.open(Path(tmp), run_id).rows(GRADES)
            towns = [row for row in rows if row["kind"] == "town"]
            self.assertEqual((len(towns), sum(row["graded"] for row in towns)), (18, 0))
            self.assertTrue(all(row["failures"] == [] and row["place"] == "unknown" for row in towns))
            for row in rows:
                self.assertEqual(result_problems("grade", row), [])


def facts_folder() -> Path | None:
    """The stored facts: the trimmed replay copy in the repo, else the maintainer's WAYMARK_DATA_DIR."""
    for folder in (paths.REPLAY_DIR / "facts", paths.facts_dir()):
        if (folder / "overpass").is_dir():
            return folder
    return None


@unittest.skipUnless(facts_folder(), "no stored facts (evals/replay/facts/ or $WAYMARK_DATA_DIR/gate1/check/)")
class Gate1Sheet(unittest.TestCase):
    """DESIGN.md 6.2 step 11: the graded rows of gate 1's 4 systems match every decided row of its sheet.

    Every decided row matches except these, each explained in the pull request. Any other mismatch, or one
    of these going away, fails the test, so the lists are kept exact."""

    DECIDED = {"maps": 18, "maps_loop": 18, "app_chatgpt": 102, "app_gemini": 86}  # every row of the final sheet
    # q02's World Heritage list was never stored: gate 1 read it by hand from Wikidata entity pages while the
    # query service refused the SPARQL (HTTP 429). One online grade stores it; then these rows are graded.
    Q02 = [("d02", name, "row", "not graded")
           for name in ("Bochnia", "Kalwaria Zebrzydowska", "Oświęcim", "Wieliczka")]
    NOT_GRADED = {"app_chatgpt": Q02, "app_gemini": Q02}
    # Cells a person settled in gate 1's sheet, which code decides otherwise (not differences for --strict).
    BY_HAND = {"app_gemini": [("d05", "Lubań", "population", "unknown"), ("d07", "Kalisz", "no_car", "pass")]}

    def test_offline_replay_grades_match_gate1_check_sheet(self):
        with tempfile.TemporaryDirectory() as tmp:
            for system in ("maps", "maps_loop", "app_chatgpt", "app_gemini"):
                with self.subTest(system):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(cli.main(["run", "--system", f"replay:gate1/{system}", "--split", "dev",
                                                   "--results-dir", tmp]), 0)
                        run_id = next(p.name for p in Path(tmp).iterdir() if f"-replay-gate1-{system}-" in p.name)
                        folder = RunFolder.open(Path(tmp), run_id)
                        code = cli.main(["grade", folder.run_id, "--offline", "--strict", "--results-dir", tmp,
                                         "--facts", str(facts_folder())])
                    reference = sheet.load_decided(system)
                    self.assertEqual(len(reference), self.DECIDED[system])
                    rows = folder.rows(GRADES)
                    found = sheet.compare(rows, cli.run_items(folder.read_json(RUN)), reference)
                    shown = {by_hand: sorted((m.item_id, m.listed_as, m.column, m.graded)
                                             for m in found if m.by_hand == by_hand) for by_hand in (False, True)}
                    self.assertEqual(shown[False], sorted(self.NOT_GRADED.get(system, [])), out.getvalue())
                    self.assertEqual(shown[True], sorted(self.BY_HAND.get(system, [])), out.getvalue())
                    self.assertEqual(code, 1 if self.NOT_GRADED.get(system) else 0, out.getvalue())
                    for row in rows:
                        self.assertEqual(result_problems("grade", row), [], row["listed_as"])


if __name__ == "__main__":
    unittest.main()
