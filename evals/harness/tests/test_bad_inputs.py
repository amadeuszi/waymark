"""Bad inputs stop a command with exit 2 and a clear message, before anything is written."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from evals.harness.results import GRADES
from evals.harness.tests.test_interrupted import FACTS, Base, call


def no_network(*args, **kwargs):
    raise AssertionError("the network was used")


@unittest.skipUnless(FACTS.is_dir(), "evals/replay/ is not built yet")
class FactsFolder(Base):
    def setUp(self):
        super().setUp()
        self.folder = self.replay()
        self.scratch = tempfile.TemporaryDirectory()
        self.other = Path(self.scratch.name)

    def tearDown(self):
        self.scratch.cleanup()
        super().tearDown()

    def grade_with(self, *options: str) -> tuple[int, str]:
        with mock.patch.object(urllib.request, "urlopen", no_network):
            code, err = call("grade", self.folder.run_id, *options, "--results-dir", str(self.root))
        self.assertFalse(self.folder.has(GRADES), "grades were written")
        return code, err

    def test_a_corrupt_stored_fact_exits_2_naming_the_file(self):
        # Even a file no town of this run needs: the stored facts are read as one folder.
        copy = self.other / "facts"
        shutil.copytree(FACTS, copy)
        cut = sorted((copy / "overpass").glob("*.json"))[0]
        cut.write_text(cut.read_text(encoding="utf-8")[:100], encoding="utf-8")
        code, err = self.grade_with("--offline", "--facts", str(copy))
        self.assertEqual(code, 2, err)
        self.assertIn(f"a stored fact cannot be read: {cut}", err)

    def test_a_facts_folder_that_does_not_exist_exits_2(self):
        for options in (("--offline",), ()):
            with self.subTest(options=options):
                code, err = self.grade_with(*options, "--facts", str(self.other / "no-such-folder"))
                self.assertEqual(code, 2, err)
                self.assertIn("no facts folder at", err)
                self.assertIn("no-such-folder (--facts)", err)

    def test_offline_without_stored_facts_exits_2(self):
        with mock.patch.dict(os.environ, {"WAYMARK_DATA_DIR": str(self.other)}):
            code, err = self.grade_with("--offline")
        self.assertEqual(code, 2, err)
        self.assertIn("WAYMARK_DATA_DIR", err)
        (self.other / "facts").mkdir()
        code, err = self.grade_with("--offline", "--facts", str(self.other / "facts"))
        self.assertEqual(code, 2, err)
        self.assertIn("--offline needs stored facts", err)


class NearestWithoutTimetable(unittest.TestCase):
    def test_run_exits_2_before_any_answer(self):
        # A setup error is not 18 error answers scored 0% (they would read as the system's result).
        with tempfile.TemporaryDirectory() as data, tempfile.TemporaryDirectory() as results, \
                mock.patch.dict(os.environ, {"WAYMARK_DATA_DIR": data}):
            code, err = call("run", "--system", "nearest", "--split", "dev", "--results-dir", results)
            self.assertEqual(list(Path(results).iterdir()), [])  # no run folder
        self.assertEqual(code, 2, err)
        self.assertIn("nearest needs the timetable", err)
        self.assertIn("WAYMARK_DATA_DIR", err)


if __name__ == "__main__":
    unittest.main()
