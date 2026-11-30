"""An interrupted grade or run is never reported as complete (a killed process, a torn file)."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.harness import cli, graders, paths
from evals.harness.results import GRADES, SUMMARY, RunFolder
from evals.harness.tests.test_cli import FIXTURE

FACTS = paths.REPLAY_DIR / "facts"


def call(*argv: str) -> tuple[int, str]:
    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def replay(self) -> RunFolder:
        """gate 1's maps replayed on d01, d04, d07: two answers, 18 towns, one item skipped."""
        before = {path.name for path in self.root.iterdir()}
        code, err = call("run", "--system", "replay:gate1/maps", "--items", str(FIXTURE),
                         "--results-dir", str(self.root))
        self.assertEqual(code, 0, err)
        (name,) = {path.name for path in self.root.iterdir()} - before
        return RunFolder(self.root / name)

    def grade(self, folder: RunFolder) -> tuple[int, str]:
        return call("grade", folder.run_id, "--offline", "--facts", str(FACTS), "--results-dir", str(self.root))


@unittest.skipUnless(FACTS.is_dir(), "evals/replay/ is not built yet")
class InterruptedGrade(Base):
    def stopped_grade(self, folder: RunFolder) -> None:
        """A grade stopped after its first answer (Ctrl-C, or the machine going down)."""
        real, done = graders.town_rows, []

        def stop_on_second_answer(*args, **kwargs):
            done.append(1)
            if len(done) == 2:
                raise KeyboardInterrupt
            return real(*args, **kwargs)

        with mock.patch.object(graders, "town_rows", stop_on_second_answer), self.assertRaises(KeyboardInterrupt):
            self.grade(folder)

    def test_a_first_grade_stopped_midway_leaves_no_grades(self):
        folder = self.replay()
        self.stopped_grade(folder)
        self.assertFalse(folder.has(GRADES))
        self.assertFalse(folder.has(GRADES + ".partial"))
        code, err = call("report", "--results-dir", str(self.root))
        self.assertEqual(code, 2)
        self.assertIn("no graded run", err)

    def test_a_grade_again_stopped_midway_keeps_the_previous_grades_whole(self):
        folder = self.replay()
        self.assertEqual(self.grade(folder)[0], 0)
        self.assertEqual(call("report", "--results-dir", str(self.root))[0], 0)
        grades, summary = folder.file(GRADES).read_bytes(), folder.file(SUMMARY).read_bytes()
        self.stopped_grade(folder)
        self.assertEqual(folder.file(GRADES).read_bytes(), grades)
        self.assertEqual(folder.file(SUMMARY).read_bytes(), summary)

    def test_a_finished_grade_drops_the_summary_of_the_grades_it_replaces(self):
        folder = self.replay()
        self.grade(folder)
        call("report", "--results-dir", str(self.root))
        self.assertTrue(folder.has(SUMMARY))
        self.assertEqual(self.grade(folder)[0], 0)
        self.assertFalse(folder.has(SUMMARY))  # it described the old grades: `report` writes it again


if __name__ == "__main__":
    unittest.main()
