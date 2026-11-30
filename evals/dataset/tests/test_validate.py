"""Tests for validate.py: the command, and every check a schema cannot make."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.dataset import validate
from evals.dataset.load import DEFAULT_ROOT

DEV = DEFAULT_ROOT / "dev.jsonl"
DEV_LINES = DEV.read_text(encoding="utf-8").splitlines()


def item(number: int = 1) -> dict:
    """A fresh copy of dev item d<number>."""
    return json.loads(DEV_LINES[number - 1])


def heldout_item(number: int = 1, **changes) -> dict:
    new = item(number)
    new.update({"id": f"h{number:02d}", "split": "heldout", "origin": "new",
                "written": {"on": "2026-11-30", "by": "an agent", "blind": True}, **changes})
    return new


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def run_main(self, *argv) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = validate.main([str(a) for a in argv])
        return code, out.getvalue(), err.getvalue()

    def test_dev_passes(self):
        code, out, _ = self.run_main(DEV)
        self.assertEqual(code, 0)
        self.assertIn("dev.jsonl: 18 items valid (0 trap(s))", out)

    def test_a_copy_with_one_broken_field_fails_naming_file_line_and_field(self):
        copy = self.root / "dev.jsonl"
        shutil.copy(DEV, copy)
        lines = copy.read_text(encoding="utf-8").splitlines()
        broken = json.loads(lines[4])
        broken["fit"]["within_km"] = -3
        lines[4] = json.dumps(broken, ensure_ascii=False)
        copy.write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, out, err = self.run_main(copy)
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), [f"{copy}:5: fit.within_km: -3 must be greater than 0"])
        self.assertIn("1 problem(s) in 18 item(s)", err)

    def test_an_empty_or_blank_only_file_fails(self):
        for text in ("", "\n \n"):
            with self.subTest(text=text):
                path = self.root / "dev.jsonl"
                path.write_text(text, encoding="utf-8")
                code, out, err = self.run_main(path)
                self.assertEqual(code, 1)
                self.assertEqual(out.splitlines(), [f"{path}: item: no items (the file is empty or blank)"])
                self.assertIn("1 problem(s) in 0 item(s)", err)

    def commit_hash_of(self, path: Path) -> None:
        committed = self.root / "heldout.sha256"
        committed.write_text(hashlib.sha256(path.read_bytes()).hexdigest() + "  heldout.jsonl\n", encoding="utf-8")
        patch = mock.patch.object(validate, "HELDOUT_HASH_PATH", committed)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_file_of_heldout_items_is_hash_checked_whatever_its_name(self):
        path = self.root / "copy.jsonl"
        path.write_text(json.dumps(heldout_item(1)) + "\n", encoding="utf-8")
        self.commit_hash_of(path)
        self.assertEqual(self.run_main(path)[0], 0, "the committed file passes")
        path.write_text(json.dumps(heldout_item(1)) + "\n" + json.dumps(heldout_item(2)) + "\n", encoding="utf-8")
        code, out, _ = self.run_main(path)
        self.assertEqual(code, 1)
        self.assertIn(f"{path}: sha256: the file hashes to", out)
        mixed = self.root / "mixed.jsonl"  # items of both splits: not a held-out file
        mixed.write_text(json.dumps(item(1)) + "\n" + json.dumps(heldout_item(2)) + "\n", encoding="utf-8")
        self.assertNotIn("sha256", self.run_main(mixed)[1])

    def test_an_unreadable_file_exits_2(self):
        code, _, err = self.run_main(self.root / "missing.jsonl")
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)

    def test_several_files_and_a_forced_split(self):
        path = self.root / "items.jsonl"
        path.write_text(json.dumps(heldout_item(1)) + "\n", encoding="utf-8")
        self.commit_hash_of(path)
        self.assertEqual(self.run_main(DEV, path)[0], 0, "a file named otherwise uses each item's split")
        code, out, _ = self.run_main("--split", "dev", path)
        self.assertEqual(code, 1)
        self.assertIn("split: 'heldout' in the dev file", out)


class CheckTest(unittest.TestCase):
    """check_items on single items; each problem is reported as `file:line: field: problem`."""

    def problems(self, *items: dict, split: str | None = "dev") -> list[str]:
        lines = [(n, value) for n, value in enumerate(items, start=1)]
        return [p.removeprefix("f.jsonl:") for p in validate.check_items(Path("f.jsonl"), lines, split)]

    def test_a_good_item_has_none(self):
        self.assertEqual(self.problems(item(1), item(2)), [])
        self.assertEqual(self.problems(heldout_item(1), heldout_item(2), split="heldout"), [])

    def test_duplicate_ids(self):
        self.assertEqual(self.problems(item(1), item(1)), ["2: id: 'd01' again (first on line 1)"])

    def test_id_letter_matches_the_split(self):
        self.assertIn("1: id: 'h01' in the dev split must start with 'd'",
                      self.problems(dict(item(1), id="h01")))
        self.assertIn("1: id: 'd01' in the heldout split must start with 'h'",
                      self.problems(heldout_item(1, id="d01"), split="heldout"))

    def test_without_a_file_split_the_items_own_split_is_used(self):
        self.assertIn("1: id: 'd01' in the heldout split must start with 'h'",
                      self.problems(heldout_item(1, id="d01"), split=None))

    def test_heldout_items_must_be_new(self):
        self.assertIn("1: origin: 'gate1:q01'; a held-out item must be new (gate 1's questions are public)",
                      self.problems(heldout_item(1, origin="gate1:q01"), split="heldout"))

    def test_date_slot_exactly_once(self):
        twice = item(1)
        twice["question"] += " Back on {date}."
        self.assertEqual(self.problems(twice), ["1: question: {date} appears 2 times, once is allowed"])
        none = item(1)
        none["question"] = none["question"].replace("{date}", "Saturday")
        self.assertEqual(len(self.problems(none)), 1, "the schema reports a missing slot")

    def test_written_on_is_a_real_day(self):
        bad = item(1)
        bad["written"]["on"] = "2026-02-30"
        self.assertEqual(self.problems(bad), ["1: written.on: '2026-02-30' is not a real date"])

    def test_departure_window(self):
        self.assertEqual(self.problems(dict(item(1), depart_window="10:00-07:00")),
                         ["1: depart_window: '10:00-07:00' must start before it ends"])
        self.assertEqual(self.problems(dict(item(1), depart_window="07:00-25:00")),
                         ["1: depart_window: '07:00-25:00' has an hour past 23"])

    def test_each_limit_type_needs_its_fields(self):
        needs = {"train_time": "max_minutes", "population": "under", "region": "name", "no_car": "station_within_km"}
        sources = {"train_time": 1, "population": 5, "region": 5, "no_car": 1}
        for kind, field in needs.items():
            with self.subTest(kind=kind):
                bad = item(sources[kind])
                index = next(i for i, limit in enumerate(bad["limits"]) if limit["type"] == kind)
                del bad["limits"][index][field]
                self.assertEqual(self.problems(bad), [f"1: limits[{index}].{field}: a {kind} limit needs it"])

    def test_a_field_of_another_limit_type_is_refused(self):
        bad = item(1)
        bad["limits"][0]["under"] = 20000
        self.assertEqual(self.problems(bad), ["1: limits[0].under: not used by a place limit"])

    def test_place_and_train_time_are_required_and_appear_once(self):
        bad = item(1)
        bad["limits"] = [limit for limit in bad["limits"] if limit["type"] != "place"]
        self.assertEqual(self.problems(bad), ["1: limits: no 'place' limit; every item needs one"])
        twice = item(1)
        twice["limits"].append(dict(twice["limits"][1]))
        self.assertEqual(self.problems(twice), ["1: limits: 'no_car' appears 2 times, once is allowed"])

    def test_pass_margin_and_direct_trains_agree(self):
        bad = item(1)
        bad["limits"][2]["passes_up_to_minutes"] = 100
        self.assertEqual(self.problems(bad), ["1: limits[2].passes_up_to_minutes: below max_minutes"])
        direct = item(2)
        direct["limits"][2]["direct_only"] = False
        self.assertEqual(self.problems(direct),
                         ["1: limits[2].direct_only: false, but the item has a direct_train limit"])

    def test_where_slot_once_per_filter(self):
        bad = item(1)
        bad["fit"]["osm"]["filters"] = ['nwr{where}{where}["historic"="castle"]']
        self.assertEqual(self.problems(bad), ["1: fit.osm.filters[0]: {where} appears 2 times, once is allowed"])

    def test_an_all_of_part_must_be_fetched_and_kept(self):
        for natural in ("sand", "glacier"):
            with self.subTest(natural=natural):
                bad = item(16)
                bad["fit"]["osm"]["all_of"][1]["match"] = {"natural": natural}
                problems = self.problems(bad)
                self.assertEqual(len(problems), 2, problems)
                self.assertTrue(all(p.startswith("1: fit.osm.all_of[1]: ") for p in problems))
                self.assertIn("no filter fetches", problems[0])
                self.assertIn("match never keeps", problems[1])
        broad = item(16)  # a part the filters fetch but the match drops
        broad["fit"]["osm"]["match"] = {"natural": "beach"}
        self.assertEqual(self.problems(broad), [
            "1: fit.osm.all_of[1]: the item's match never keeps objects of 'natural=coastline way' "
            "({'natural': 'coastline'})"])
        self.assertEqual(self.problems(item(16)), [])

    def test_within_km_must_match_the_where_text_and_gate1s_radius(self):
        bad = item(1)
        bad["fit"]["within_km"] = 10.0
        self.assertEqual(self.problems(bad), [
            "1: fit.within_km: 10.0, but fit.where says 3 km",
            "1: fit.within_km: 10.0, but gate 1's check looks 3 km around a town for this kind of rule"])
        text = item(1)
        text["fit"]["where"] = "inside the town's own boundary or within 10.0 km of its centre"
        self.assertEqual(self.problems(text), ["1: fit.within_km: 3.0, but fit.where says 10 km"])
        both = item(1)
        both["fit"]["within_km"] = 10.0
        both["fit"]["where"] = text["fit"]["where"]
        self.assertEqual(self.problems(both), [
            "1: fit.within_km: 10.0, but gate 1's check looks 3 km around a town for this kind of rule"])
        park = next(i for i in map(item, range(1, 19)) if i["fit"].get("lookup") == "national_park")
        self.assertEqual(self.problems(park), [])

    def test_schema_problems_come_first_and_name_the_field(self):
        bad = item(1)
        bad["trap"] = "no"
        self.assertEqual(self.problems(bad), ["1: trap: expected boolean, got string"])

    def test_a_line_that_is_not_an_object(self):
        self.assertEqual(self.problems([1, 2]), ["1: item: expected object, got array"])


if __name__ == "__main__":
    unittest.main()
