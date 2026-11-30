"""Station tables are written whole and read checked: a stopped write never leaves part of a
table where a later grade reads it as complete."""

from __future__ import annotations

import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.harness import results
from evals.harness.graders.facts import STATION_FIELDS, Facts, FactsCorrupt, read_station_table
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
