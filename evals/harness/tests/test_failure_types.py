"""Every failure type of DESIGN.md 2.2 that code can give, through `grade_run`, and the citation rules."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.gate1 import check_towns as ct
from evals.harness import tracing
from evals.harness.graders import grade_run
from evals.harness.graders.citations import ALLOWED_SOURCES, grade_claims, source_problem
from evals.harness.graders.facts import Facts
from evals.harness.results import ANSWERS, GRADES, RUN, RunFolder, result_problems
from evals.harness.tests.test_gate1_grader import DAY, ITEM, fake_overpass, write_stations

CODE_FAILURES = {"not_a_place", "region", "population", "no_car", "train_time", "direct_train", "unfit",
                 "missed_trap", "bad_citation", "parse"}  # all of 2.2's list: none is left to the judge
ADMIN_ITEM = {  # region, population and a direct train, as in gate 1's q05 and q08
    **ITEM, "id": "d05", "origin": "gate1:q05",
    "limits": [{"type": "place", "rule": "a real place", "source": "OSM"},
               {"type": "region", "rule": "in Małopolskie", "name": "Małopolskie", "source": "OSM"},
               {"type": "population", "rule": "under 20,000", "under": 20000, "source": "Wikidata"},
               {"type": "direct_train", "rule": "one train", "source": "GTFS"},
               {"type": "train_time", "rule": "120 min", "max_minutes": 120, "passes_up_to_minutes": 130,
                "direct_only": True, "station_within_km": 2.0, "source": "GTFS"}],
}
TRAP_ITEM = {**ITEM, "id": "d13", "origin": "gate1:r01", "trap": True}
REGIONS = {(50.0, 20.0): "województwo małopolskie", (51.0, 21.0): "województwo świętokrzyskie"}
POPULATION = {"Q1": 9000, "Q2": 250000}


def fake_admin_overpass(cache: Path, asked: list[str]):
    """The rail and fit fake, plus the admin_level=4 lookup of gate 1's region_names."""
    rest = fake_overpass(cache, asked)

    def overpass(query: str, *args, **kwargs) -> dict:
        if '["admin_level"="4"]' in query:
            names = [name for (lat, lon), name in REGIONS.items() if f"is_in({lat},{lon})" in query]
            return {"elements": [{"type": "area", "id": 1, "tags": {"name": name}} for name in names]}
        return rest(query)
    return overpass


def fake_wikidata(url: str, cache_key: str, *args, **kwargs) -> dict:
    qid = cache_key.removeprefix("entity ")
    claim = {"mainsnak": {"snaktype": "value", "datavalue": {"value": {"amount": f"+{POPULATION[qid]}"}}},
             "rank": "normal", "qualifiers": {}}
    return {"entities": {qid: {"claims": {"P1082": [claim]}}}}


def answer(item_id: str, towns: list, status: str = "ok", nothing_fits: bool = False) -> dict:
    return {"item_id": item_id, "system": "fake", "repeat": 1, "status": status, "nothing_fits": nothing_fits,
            "towns": [{"name": name, "claims": claims} for name, claims in towns], "text": "",
            "usage": {"calls": [], "tool_calls": {}}, "seconds": 0.0, "cost_usd": 0.0, "rounds": 1,
            "trace_id": None, "error": None}


class EveryFailureType(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.facts_dir = root / "facts"
        write_stations(self.facts_dir, Facts(self.facts_dir))
        self.folder = RunFolder.create(root / "results", "20261201T0000Z-fake-0000000")
        self.folder.write_json(RUN, {"run_id": self.folder.run_id, "travel_date": DAY.isoformat(),
                                     "totals": {"answers": 4}})
        osm = [{"text": "a castle", "source": "https://www.openstreetmap.org/way/1"}]
        answers = [
            answer("d01", [("Zamkowo", osm), ("Daleko", []), ("Pustki", []), ("Nibylandia", []),
                           ("Castleton", [{"text": "trust me", "source": None}])]),
            answer("d05", [("Zamkowo", []), ("Daleko", [])]),
            answer("d13", [("Zamkowo", [])]),
            answer("d01", [], status="no_answer"),
        ]
        for one in answers:
            self.folder.append(ANSWERS, one)

    def tearDown(self):
        self.tmp.cleanup()

    def grade(self) -> list[dict]:
        facts = Facts(self.facts_dir)
        items = {item["id"]: item for item in (ITEM, ADMIN_ITEM, TRAP_ITEM)}
        with mock.patch.object(ct, "overpass", fake_admin_overpass(facts.cache, [])), \
                mock.patch.object(ct, "fetch_json", fake_wikidata):
            return grade_run(self.folder, items, facts, tracing_backend="jsonl")

    def test_each_failure_type_is_given_by_code(self):
        rows = self.grade()
        given = {failure for row in rows for failure in row["failures"]}
        self.assertEqual(given, CODE_FAILURES)
        self.assertTrue(all(row["layer"] == "code" for row in rows))

    def test_the_rows_say_which_town_failed_what(self):
        rows = self.grade()
        towns = {(row["item_id"], row["listed_as"]): row for row in rows if row["kind"] == "town"}
        self.assertEqual(towns[("d01", "Zamkowo")]["failures"], [])
        self.assertEqual(towns[("d01", "Zamkowo")]["citation"], "pass")
        self.assertEqual(towns[("d01", "Nibylandia")]["failures"], ["not_a_place"])
        self.assertEqual(towns[("d05", "Zamkowo")]["failures"], [])
        self.assertEqual(towns[("d05", "Daleko")]["failures"],
                         ["region", "population", "direct_train", "train_time", "unfit"])
        listed_twice = towns[("d01", "Castleton")]  # name:en of Zamkowo
        self.assertEqual((listed_twice["counted"], listed_twice["failures"]), (False, ["bad_citation"]))
        self.assertEqual((listed_twice["claims"], listed_twice["claims_valid"]), (1, 0))
        self.assertEqual(towns[("d13", "Zamkowo")]["trap"], True)
        answers = [row for row in rows if row["kind"] == "answer"]
        self.assertEqual([row["failure"] for row in answers], [None, None, "missed_trap", "parse"])

    def test_rows_are_written_valid_with_evaluation_events(self):
        rows = self.grade()
        self.assertEqual(self.folder.rows(GRADES), rows)
        for row in rows:
            self.assertEqual(result_problems("grade", row), [], row)
        spans = [json.loads(line) for line in self.folder.file("traces.jsonl").read_text().splitlines()]
        grades = [span for span in spans if span["name"] == "eval.grade"]
        self.assertEqual(len(grades), 4)
        labels = {event["attributes"]["gen_ai.evaluation.name"] for span in grades for event in span["events"]
                  if event["name"] == tracing.EVALUATION_EVENT}
        self.assertTrue({"place", "train_time", "fit", "citation"} <= labels)


class Citations(unittest.TestCase):
    def test_a_source_on_the_list_passes(self):
        for source in ("https://www.openstreetmap.org/way/148464920", "https://pl.wikipedia.org/wiki/Wieliczka",
                       "http://wikidata.org/wiki/Q1", "https://www.google.com/maps/place/Wieliczka",
                       "https://portalpasazera.pl/", "https://skm.pkp.pl/rozklad", "https://whc.unesco.org/en/list/32"):
            with self.subTest(source):
                self.assertIsNone(source_problem(source))

    def test_no_source_or_not_a_url_or_elsewhere_fails(self):
        cases = {None: "no source", "  ": "no source", "OpenStreetMap": "not a URL",
                 "ftp://openstreetmap.org/x": "not a URL", "https://example.com/castles": "not an allowed source",
                 "https://evilopenstreetmap.org/": "not an allowed source",
                 "https://openstreetmap.org@evil.example/": "not an allowed source",
                 "https://www.google.com/search?q=castle": "not an allowed source",
                 "https://google.com/mapsx/": "not an allowed source", "https://[::1": "not a URL"}
        for source, problem in cases.items():
            with self.subTest(source):
                self.assertTrue((source_problem(source) or "").startswith(problem), source_problem(source))

    def test_a_town_passes_only_when_every_claim_does(self):
        good = {"text": "a castle", "source": "https://www.openstreetmap.org/node/1"}
        self.assertEqual(grade_claims([]), ("n/a", "no claims", 0, 0))
        self.assertEqual(grade_claims([good, good])[::2], ("pass", 2))
        cell, value, claims, valid = grade_claims([good, {"text": "x", "source": "https://example.com"}])
        self.assertEqual((cell, claims, valid), ("fail", 2, 1))
        self.assertIn("not an allowed source: example.com", value)

    def test_every_allowed_entry_is_a_bare_host_or_host_and_path(self):
        for entry, why in ALLOWED_SOURCES.items():
            with self.subTest(entry):
                self.assertNotIn("://", entry)
                self.assertEqual(entry, entry.lower().strip("/"))
                self.assertTrue(why)


if __name__ == "__main__":
    unittest.main()
