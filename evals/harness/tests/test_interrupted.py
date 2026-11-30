"""An interrupted grade or run is never reported as complete (a killed process, a torn file)."""

from __future__ import annotations

import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.harness import cli, graders, paths
from evals.harness.results import ANSWERS, GRADES, RUN, SUMMARY, RunFolder
from evals.harness.tests.test_cli import FIXTURE, EchoSystem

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


@unittest.skipUnless(FACTS.is_dir(), "evals/replay/ is not built yet")
class IncompleteFoldersAreRefused(Base):
    """`report` (and `grade`, for a run) refuses a folder that is not complete, and writes nothing."""

    def graded(self) -> RunFolder:
        folder = self.replay()
        self.assertEqual(self.grade(folder)[0], 0)
        return folder

    def keep_lines(self, folder: RunFolder, name: str, keep) -> None:
        lines = folder.file(name).read_text(encoding="utf-8").splitlines(keepends=True)
        folder.file(name).write_text("".join(line for n, line in enumerate(lines) if keep(n, line)),
                                     encoding="utf-8")

    def refused(self, *run_ids: str) -> str:
        code, err = call("report", *run_ids, "--results-dir", str(self.root))
        self.assertEqual(code, 2, err)
        self.assertFalse((self.root / "README.md").exists(), "the table was written")
        self.assertFalse(any(folder.joinpath(SUMMARY).exists() for folder in self.root.iterdir()))
        return err

    def test_the_complete_folder_reports(self):
        folder = self.graded()
        self.assertEqual(call("report", "--results-dir", str(self.root))[0], 0)
        self.assertTrue(folder.has(SUMMARY))

    def test_grades_cut_off_after_some_answers_are_refused(self):
        folder = self.graded()
        self.keep_lines(folder, GRADES, lambda n, line: n < 5)  # the first answer's rows only, cut short
        err = self.refused()
        self.assertIn(f"{folder.run_id}: grades.jsonl is incomplete", err)
        self.assertIn(f"grade {folder.run_id}", err)

    def test_one_town_row_missing_is_refused(self):
        folder = self.graded()
        self.keep_lines(folder, GRADES, lambda n, line: n != 3)
        self.assertIn("grades.jsonl is incomplete: 1 of 2 answers", self.refused(folder.run_id))

    def test_an_answer_row_missing_is_refused(self):
        folder = self.graded()
        self.keep_lines(folder, GRADES, lambda n, line: '"kind": "answer"' not in line or n > 0)
        self.assertIn("grades.jsonl is incomplete", self.refused())

    def test_grades_of_an_answer_the_run_does_not_hold_are_refused(self):
        folder = self.graded()
        stray = folder.file(GRADES).read_text(encoding="utf-8").splitlines()[0].replace('"d01"', '"d99"')
        with folder.file(GRADES).open("a", encoding="utf-8") as handle:
            handle.write(stray + "\n")
        self.assertIn("grades.jsonl grades answers that answers.jsonl does not hold (1, first: d99 repeat 1)",
                      self.refused())

    def test_one_incomplete_folder_stops_the_whole_report(self):
        complete = self.graded()
        broken = RunFolder(self.root / "20261201T0000Z-replay-gate1-maps-0000000")
        shutil.copytree(complete.path, broken.path)
        self.keep_lines(broken, GRADES, lambda n, line: n < 5)
        self.assertIn(broken.run_id, self.refused())

    def test_a_run_that_did_not_finish_is_refused_by_grade_and_report(self):
        class Killed(EchoSystem):
            def answer(self, item, ctx):
                if item["id"] == "d04":
                    raise KeyboardInterrupt  # stopped after its first answer
                return super().answer(item, ctx)

        with self.assertRaises(KeyboardInterrupt):
            cli.execute_run(Killed(), cli.read_items(FIXTURE), dataset=cli.dataset_record(FIXTURE), root=self.root,
                            run_id="20261212T0930Z-echo-abcdef0")
        killed = RunFolder.open(self.root, "20261212T0930Z-echo-abcdef0")
        code, err = self.grade(killed)
        self.assertEqual(code, 2)
        self.assertIn("did not finish", err)
        self.assertFalse(killed.has(GRADES))

        folder = self.graded()  # a graded run whose run.json then lost its totals
        record = folder.read_json(RUN)
        folder.write_json(RUN, {**record, "totals": None})
        self.assertIn("did not finish", self.refused(folder.run_id))

    def test_answers_that_do_not_match_the_totals_are_refused(self):
        folder = self.graded()
        self.keep_lines(folder, ANSWERS, lambda n, line: n == 0)
        err = self.refused()
        self.assertIn(f"{folder.run_id}: answers.jsonl does not match run.json's totals (answers 1, not 2;", err)


if __name__ == "__main__":
    unittest.main()
