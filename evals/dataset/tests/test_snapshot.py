"""Tests for snapshot.json: what it records, and which days it covers."""

from __future__ import annotations

import datetime as dt
import json
import re
import unittest
from pathlib import Path

from evals.dataset.load import snapshot_covers

REPO = Path(__file__).resolve().parents[3]
SNAPSHOT = json.loads((REPO / "evals" / "data" / "v1" / "snapshot.json").read_text(encoding="utf-8"))
METHOD = (REPO / "evals" / "gate1" / "METHOD.md").read_text(encoding="utf-8")


class CoversTest(unittest.TestCase):
    def test_a_day_inside_passes(self):
        self.assertTrue(snapshot_covers(SNAPSHOT, dt.date(2026, 12, 12)))

    def test_a_day_outside_fails(self):
        self.assertFalse(snapshot_covers(SNAPSHOT, dt.date(2027, 1, 2)))
        self.assertFalse(snapshot_covers(SNAPSHOT, dt.date(2026, 11, 28)))

    def test_both_ends_are_covered(self):
        self.assertTrue(snapshot_covers(SNAPSHOT, dt.date(2026, 11, 29)))
        self.assertTrue(snapshot_covers(SNAPSHOT, dt.date(2026, 12, 29)))
        self.assertFalse(snapshot_covers(SNAPSHOT, dt.date(2026, 12, 30)))

    def test_the_listed_saturdays_are_covered_saturdays(self):
        for text in SNAPSHOT["timetable"]["saturdays"]:
            day = dt.date.fromisoformat(text)
            self.assertEqual(day.weekday(), 5, text)
            self.assertTrue(snapshot_covers(SNAPSHOT, day), text)
        self.assertIn("2026-12-05", SNAPSHOT["timetable"]["saturdays"], "gate 1's test day")


class RecordTest(unittest.TestCase):
    """The record agrees with gate 1's METHOD.md, where the feed was first described."""

    def test_the_hash_matches_the_method(self):
        prefix = re.search(r"sha256 starts `([0-9a-f]+)`", METHOD).group(1)
        self.assertTrue(SNAPSHOT["timetable"]["sha256"].startswith(prefix))
        self.assertRegex(SNAPSHOT["timetable"]["sha256"], r"^[0-9a-f]{64}$")

    def test_version_size_url_and_range_match_the_method(self):
        timetable = SNAPSHOT["timetable"]
        self.assertIn(f"`{timetable['version']}`", METHOD)
        self.assertIn(f"{timetable['bytes']:,} bytes", METHOD)
        self.assertIn(f"<{timetable['url']}>", METHOD)
        self.assertIn("feed_start_date` " + timetable["first_day"].replace("-", ""), METHOD)
        self.assertIn("feed_end_date` " + timetable["last_day"].replace("-", ""), METHOD)

    def test_facts_name_their_id_and_folder(self):
        self.assertEqual(SNAPSHOT["facts"]["id"], "gate1")
        self.assertEqual(SNAPSHOT["facts"]["folder"], "gate1/check")
        self.assertFalse(Path(SNAPSHOT["timetable"]["file"]).is_absolute(), "relative to WAYMARK_DATA_DIR")


if __name__ == "__main__":
    unittest.main()
