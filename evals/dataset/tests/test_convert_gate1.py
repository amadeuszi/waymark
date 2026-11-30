"""Tests for convert_gate1: gate 1's query file becomes 18 valid, date-free dev items."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path

from evals.dataset import convert_gate1
from evals.dataset.jsonschema_lite import validate

REPO = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((REPO / "evals" / "schema" / "item.schema.json").read_text(encoding="utf-8"))
QUERIES = json.loads(convert_gate1.QUERIES_PATH.read_text(encoding="utf-8"))


class ConvertTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = convert_gate1.convert(QUERIES)

    def test_18_items_in_gate1_order(self):
        self.assertEqual([i["id"] for i in self.items], [f"d{n:02d}" for n in range(1, 19)])
        self.assertEqual([i["origin"] for i in self.items],
                         [f"gate1:q{n:02d}" for n in range(1, 13)] + [f"gate1:r{n:02d}" for n in range(1, 7)])

    def test_every_item_passes_the_schema(self):
        for item in self.items:
            with self.subTest(item=item["id"]):
                self.assertEqual(validate(item, SCHEMA), [])

    def test_the_date_becomes_a_slot(self):
        for item in self.items:
            with self.subTest(item=item["id"]):
                self.assertEqual(item["question"].count("{date}"), 1)
                self.assertNotIn("December", item["question"])
                self.assertNotIn("2026", item["question"])

    def test_the_rest_of_the_question_is_unchanged(self):
        originals = QUERIES["queries"] + QUERIES["reserve"]
        for item, query in zip(self.items, originals):
            with self.subTest(item=item["id"]):
                filled = item["question"].replace("{date}", "Saturday 5 December 2026")
                self.assertEqual(filled, query["question"])

    def test_provenance_start_and_window(self):
        for item in self.items:
            self.assertEqual(item["written"], {"on": "2026-11-29", "by": "gate 1", "blind": True})
            self.assertEqual(item["split"], "dev")
            self.assertEqual(item["depart_window"], "07:00-10:00")
            self.assertFalse(item["trap"])
        self.assertEqual(self.items[0]["start"], {"city": "Kraków", "station": "Kraków Główny"})
        self.assertEqual(self.items[10]["start"], {"city": "Katowice", "station": "Katowice"})

    def test_lookups_where_gate1_uses_code(self):
        by_id = {i["origin"]: i["fit"] for i in self.items}
        self.assertEqual(by_id["gate1:q02"]["lookup"], "world_heritage")
        self.assertIn("osm", by_id["gate1:q02"], "q02: either Wikidata or the OSM tag is enough")
        self.assertEqual(by_id["gate1:q04"]["lookup"], "national_park")
        self.assertNotIn("osm", by_id["gate1:q04"])
        self.assertEqual(by_id["gate1:q04"]["within_km"], 5.0)

    def test_the_beach_item_asks_for_a_beach_and_a_coastline(self):
        osm = self.items[15]["fit"]["osm"]
        self.assertEqual([part["match"] for part in osm["all_of"]], [{"natural": "beach"}, {"natural": "coastline"}])
        self.assertIn("all_of", self.items[15]["notes"])
        self.assertEqual(sum("notes" in item for item in self.items), 1)
        self.assertEqual(sum("all_of" in item["fit"].get("osm", {}) for item in self.items), 1)

    def test_items_do_not_share_rule_objects(self):
        self.items[0]["fit"]["osm"]["match"]["extra"] = "x"
        try:
            self.assertNotIn("extra", convert_gate1.convert(QUERIES)[9]["fit"]["osm"]["match"])
        finally:
            del self.items[0]["fit"]["osm"]["match"]["extra"]


class GuardTest(unittest.TestCase):
    def test_spoken_date(self):
        self.assertEqual(convert_gate1.spoken_date(dt.date(2026, 12, 5)), "Saturday 5 December 2026")
        self.assertEqual(convert_gate1.spoken_date(dt.date(2026, 12, 12)), "Saturday 12 December 2026")

    def test_a_question_without_the_date_is_refused(self):
        with self.assertRaisesRegex(ValueError, "expected 'Saturday 5 December 2026' once"):
            convert_gate1.date_free("Which towns?", dt.date(2026, 12, 5))

    def test_a_question_without_a_fit_rule_is_refused(self):
        queries = json.loads(json.dumps(QUERIES))
        queries["reserve"].append(dict(queries["reserve"][0], id="r07"))
        with self.assertRaisesRegex(ValueError, "r07"):
            convert_gate1.convert(queries)


class CommandTest(unittest.TestCase):
    def run_main(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = convert_gate1.main(list(argv))
        return code, out.getvalue()

    def test_prints_18_items(self):
        code, text = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(len(text.splitlines()), 18)
        self.assertEqual(json.loads(text.splitlines()[0])["id"], "d01")

    def test_out_then_check(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dev.jsonl"
            self.assertEqual(self.run_main("--out", str(path))[0], 0)
            self.assertEqual(self.run_main("--check", str(path))[0], 0)
            path.write_text(path.read_text(encoding="utf-8").replace("Kraków", "Krakow", 1), encoding="utf-8")
            code, text = self.run_main("--check", str(path))
            self.assertEqual(code, 1)
            self.assertIn("differs", text)


if __name__ == "__main__":
    unittest.main()
