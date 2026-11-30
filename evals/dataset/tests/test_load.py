"""Tests for load.py: load_split, load_snapshot, check_date and data_dir."""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.dataset import convert_gate1, load

DEV = load.DEFAULT_ROOT / "dev.jsonl"


def write_split(folder: Path, name: str, lines: list[str]) -> Path:
    path = folder / f"{name}.jsonl"
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    return path


class DevSplitTest(unittest.TestCase):
    def test_dev_has_18_valid_items_in_file_order(self):
        items = load.load_split("dev")
        self.assertEqual([i["id"] for i in items], [f"d{n:02d}" for n in range(1, 19)])
        self.assertTrue(all(item["split"] == "dev" for item in items))

    def test_dev_is_what_the_converter_writes(self):
        queries = json.loads(convert_gate1.QUERIES_PATH.read_text(encoding="utf-8"))
        self.assertEqual(DEV.read_text(encoding="utf-8"), convert_gate1.to_jsonl(convert_gate1.convert(queries)),
                         "regenerate with: python3 -m evals.dataset.convert_gate1 --out evals/data/v1/dev.jsonl")

    def test_works_from_another_working_directory(self):
        here = os.getcwd()
        with tempfile.TemporaryDirectory() as folder:
            os.chdir(folder)
            try:
                self.assertEqual(len(load.load_split("dev")), 18)
            finally:
                os.chdir(here)


class BrokenSplitTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.good = DEV.read_text(encoding="utf-8").splitlines()

    def tearDown(self):
        self.folder.cleanup()

    def test_a_broken_field_names_file_line_and_field(self):
        item = json.loads(self.good[2])
        item["limits"][2]["max_minutes"] = "two hours"
        path = write_split(self.root, "dev", [self.good[0], self.good[1], json.dumps(item)])
        with self.assertRaises(ValueError) as caught:
            load.load_split("dev", root=self.root)
        self.assertEqual(str(caught.exception), f"{path}:3: limits[2].max_minutes: expected integer, got string")

    def test_bad_json_names_its_line(self):
        path = write_split(self.root, "dev", [self.good[0], "{not json"])
        with self.assertRaisesRegex(ValueError, f"^{path}:2: item: not valid JSON"):
            load.load_split("dev", root=self.root)

    def test_a_missing_field_and_an_item_of_the_wrong_split(self):
        item = json.loads(self.good[0])
        del item["trap"]
        path = write_split(self.root, "heldout", [json.dumps(item)])
        with self.assertRaises(ValueError) as caught:
            load.load_split("heldout", root=self.root)
        problems = str(caught.exception).splitlines()
        self.assertTrue(problems[0].startswith(f"{path}: sha256: "), "not the committed held-out file")
        self.assertEqual(problems[1:],
                         [f"{path}:1: trap: required field is missing", f"{path}:1: split: 'dev' in the heldout file",
                          f"{path}:1: id: 'd01' in the heldout split must start with 'h'",
                          f"{path}:1: origin: 'gate1:q01'; a held-out item must be new (gate 1's questions are public)"])

    def test_blank_lines_are_skipped_and_numbering_kept(self):
        item = json.loads(self.good[0])
        item["id"] = 1
        path = write_split(self.root, "dev", [self.good[0], "", json.dumps(item)])
        with self.assertRaisesRegex(ValueError, f"{path}:3: id: expected string"):
            load.load_split("dev", root=self.root)

    def test_an_empty_or_blank_only_split_is_refused(self):
        for text in ("", "\n  \n\t\n"):
            with self.subTest(text=text):
                path = write_split(self.root, "dev", [text] if text else [])
                with self.assertRaises(ValueError) as caught:
                    load.load_split("dev", root=self.root)
                self.assertEqual(str(caught.exception), f"{path}: item: no items (the file is empty or blank)")

    def test_unknown_split_and_missing_file(self):
        with self.assertRaisesRegex(ValueError, "unknown split 'test'"):
            load.load_split("test")
        with self.assertRaisesRegex(FileNotFoundError, "pass root="):
            load.load_split("heldout", root=self.root)


class SnapshotTest(unittest.TestCase):
    def test_load_snapshot_returns_the_record(self):
        record = load.load_snapshot()
        on_disk = json.loads((load.DEFAULT_ROOT / "snapshot.json").read_text(encoding="utf-8"))
        self.assertEqual(record, on_disk)
        self.assertEqual(record["facts"]["id"], "gate1")

    def test_a_record_without_its_hash_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            record = load.load_snapshot()
            del record["timetable"]["sha256"]
            (Path(folder) / "snapshot.json").write_text(json.dumps(record), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing timetable.sha256"):
                load.load_snapshot(Path(folder))

    def test_check_date(self):
        snapshot = load.load_snapshot()
        load.check_date(snapshot, dt.date(2026, 12, 19))
        with self.assertRaisesRegex(ValueError, "2027-01-09 is outside the timetable snapshot .*2026-12-05"):
            load.check_date(snapshot, dt.date(2027, 1, 9))


class DataDirTest(unittest.TestCase):
    def test_unset_means_data_at_the_repo_root(self):
        with mock.patch.dict(os.environ, {"WAYMARK_DATA_DIR": ""}):
            self.assertEqual(load.data_dir(), load.REPO / "data")

    def test_the_variable_wins(self):
        with mock.patch.dict(os.environ, {"WAYMARK_DATA_DIR": "/srv/waymark-data"}):
            self.assertEqual(load.data_dir(), Path("/srv/waymark-data"))
            snapshot = load.load_snapshot()
            self.assertEqual(load.timetable_path(snapshot), Path("/srv/waymark-data/gtfs/polish_trains.zip"))
            self.assertEqual(load.facts_dir(snapshot), Path("/srv/waymark-data/gate1/check"))


if __name__ == "__main__":
    unittest.main()
