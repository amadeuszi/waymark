"""Stored facts are written whole and read checked: a stopped write never leaves part of a file
where a later grade reads it as complete (station tables, and the answers gate 1 fetches)."""

from __future__ import annotations

import csv
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.gate1 import check_towns as ct
from evals.harness import results
from evals.harness.graders.facts import (INCOMING, STATION_FIELDS, Facts, FactsCorrupt, cache_name,
                                         read_station_table, read_stored)
from evals.harness.replay_facts import copy_facts
from evals.harness.tests.test_gate1_grader import STATIONS
from evals.harness.tests.test_nearest import write_feed

DAY = dt.date(2026, 12, 12)  # not gate 1's day: the table is computed from the feed and stored
START, WINDOW = "Kraków Główny", "07:00-10:00"


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class StationTables(Folder):
    def setUp(self):
        super().setUp()
        self.feed = Path(write_feed(self.folder / "feed.zip"))
        self.facts = Facts(self.folder / "facts", gtfs=self.feed)

    def test_a_computed_table_has_gate_1s_columns_and_reads_back_checked(self):
        rows = self.facts.stations(START, DAY, WINDOW)
        self.assertEqual(tuple(rows[0]), STATION_FIELDS)  # gate 1's columns: the check reads these
        path = self.facts.station_path(START, DAY, WINDOW)
        self.assertEqual(read_station_table(path), rows)
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), [path.name])  # no .tmp left

    def test_a_table_stopped_mid_write_is_not_kept_and_is_computed_again(self):
        def stop_after_one_row(writer, rows):
            writer.writerow(rows[0])
            raise KeyboardInterrupt  # Ctrl-C, or the machine going down

        with mock.patch.object(csv.DictWriter, "writerows", stop_after_one_row), \
                self.assertRaises(KeyboardInterrupt):
            self.facts.stations(START, DAY, WINDOW)
        path = self.facts.station_path(START, DAY, WINDOW)
        self.assertFalse(path.exists(), "a cut table was left where the next grade reads it")
        rows = Facts(self.folder / "facts", gtfs=self.feed).stations(START, DAY, WINDOW)
        self.assertGreater(len(rows), 1)
        self.assertEqual(read_station_table(path), rows)

    def test_a_table_stopped_before_its_rename_leaves_the_old_one_whole(self):
        self.facts.stations(START, DAY, WINDOW)
        path = self.facts.station_path(START, DAY, WINDOW)
        before = path.read_bytes()
        with mock.patch.object(results.os, "replace", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            results.write_whole(path, "station_id\r\n")
        self.assertEqual(path.read_bytes(), before)

    def test_the_replay_copy_keeps_a_station_when_none_is_near(self):
        # An empty table reads as cut; a station far from every place changes no verdict.
        source = self.folder / "full"
        source.mkdir()
        with (source / "stations-q01.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=STATION_FIELDS)
            writer.writeheader()
            writer.writerows(STATIONS)
        facts = Facts(source, offline=True)
        facts.used.add(source / "stations-q01.csv")
        counts = copy_facts(facts, self.folder / "copy")
        self.assertEqual(counts["stations"], 1)
        self.assertEqual(read_station_table(self.folder / "copy" / "stations-q01.csv"), STATIONS[:1])


class FetchedAnswers(Folder):
    """Gate 1's overpass writes its answer in place; the harness has it write into .incoming/."""

    def gate1_overpass(self, stop: bool):
        def overpass(query: str, *args, **kwargs) -> dict:
            path = ct.CACHE_DIR / cache_name(query)
            if path.exists():  # as gate 1: a stored answer is read, not fetched
                return json.loads(path.read_text(encoding="utf-8"))["answer"]
            ct.CACHE_DIR.mkdir(parents=True, exist_ok=True)
            text = json.dumps({"at": "now", "query": query, "answer": {"elements": [{"id": 1}]}})
            if stop:
                path.write_text(text[:30], encoding="utf-8")
                raise KeyboardInterrupt
            path.write_text(text, encoding="utf-8")
            return {"elements": [{"id": 1}]}
        return overpass

    def ask(self, facts: Facts, stop: bool) -> dict:
        with mock.patch.object(ct, "overpass", self.gate1_overpass(stop)), facts.use():
            return ct.overpass("[out:json]; node(1);")

    def test_a_fetch_stopped_mid_write_leaves_nothing_in_the_cache(self):
        facts = Facts(self.folder)
        with self.assertRaises(KeyboardInterrupt):
            self.ask(facts, stop=True)
        stored = self.folder / "overpass" / cache_name("[out:json]; node(1);")
        self.assertFalse(stored.exists(), "a cut answer was left where the next grade reads it")
        self.assertEqual(self.ask(Facts(self.folder), stop=False), {"elements": [{"id": 1}]})  # fetched again
        self.assertEqual(read_stored(stored)["answer"], {"elements": [{"id": 1}]})
        self.assertFalse((self.folder / "overpass" / INCOMING).exists())
        self.assertEqual(self.ask(Facts(self.folder, offline=True), stop=True), {"elements": [{"id": 1}]})

    def test_gate_1s_cache_folder_is_put_back_after_a_fetch(self):
        facts = Facts(self.folder)
        with mock.patch.object(ct, "overpass", self.gate1_overpass(False)), facts.use():
            before = ct.CACHE_DIR
            ct.overpass("[out:json]; node(2);")
            self.assertEqual(ct.CACHE_DIR, before)


class ReadChecked(Folder):
    def test_a_good_table_reads_as_gate_1_reads_it(self):
        path = self.folder / "stations.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=STATION_FIELDS)
            writer.writeheader()
            writer.writerows(STATIONS)
        self.assertEqual(read_station_table(path), STATIONS)

    def test_a_row_with_more_fields_than_the_header_is_corrupt(self):
        path = self.folder / "stations.csv"
        path.write_text(",".join(STATION_FIELDS) + "\r\n" + ",".join(STATIONS[0].values()) + ",extra\r\n",
                        encoding="utf-8")
        with self.assertRaisesRegex(FactsCorrupt, "line 2 has more fields than the header"):
            read_station_table(path)

    def test_a_header_without_gate_1s_columns_is_corrupt(self):
        path = self.folder / "stations.csv"
        path.write_text("station_id,station\r\n1,A\r\n", encoding="utf-8")
        with self.assertRaisesRegex(FactsCorrupt, "its header lacks lat, lon, calls_that_day"):
            read_station_table(path)


if __name__ == "__main__":
    unittest.main()
