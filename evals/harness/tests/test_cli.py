"""The command line: three commands, items read line by line, `{date}` filled in, skips counted."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from evals.harness import cli, paths
from evals.harness.systems import RunContext, SkipItem, System, make_answer

FIXTURE = Path(__file__).parent / "fixtures" / "items3.jsonl"


class EchoSystem:
    """Answers every item but d07 with one town; records what it was given."""

    name = "echo"

    def __init__(self):
        self.seen: list[tuple[str, str, int]] = []

    def answer(self, item: dict, ctx: RunContext) -> dict:
        self.seen.append((item["id"], item["question"], ctx.repeat))
        if item["id"] == "d07":
            raise SkipItem
        return make_answer(item["id"], self.name, ctx.repeat,
                           towns=[{"name": "Wieliczka", "claims": []}])


class Help(unittest.TestCase):
    def test_help_lists_the_three_commands(self):
        out = subprocess.run([sys.executable, "-m", "evals.harness", "--help"], cwd=paths.REPO,
                             capture_output=True, text=True, check=True).stdout
        for command in ("run", "grade", "report"):
            self.assertIn(command, out)


class Items(unittest.TestCase):
    def test_fixture_holds_three_items_in_order(self):
        self.assertEqual([item["id"] for item in cli.read_items(FIXTURE)], ["d01", "d04", "d07"])

    def test_bad_line_names_file_and_line(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "items.jsonl"
            path.write_text('{"id": "d01"}\n\n{not json\n', encoding="utf-8")
            with self.assertRaisesRegex(cli.UsageError, r"items.jsonl:3: not JSON"):
                cli.read_items(path)

    def test_spoken_date_is_english(self):
        self.assertEqual(cli.spoken_date(dt.date(2026, 12, 12)), "Saturday 12 December 2026")
        self.assertEqual(cli.spoken_date(dt.date(2026, 12, 5)), "Saturday 5 December 2026")

    def test_fill_date_keeps_the_item(self):
        item = cli.read_items(FIXTURE)[0]
        filled = cli.fill_date(item, dt.date(2026, 12, 12))
        self.assertIn("going on Saturday 12 December 2026 and", filled["question"])
        self.assertIn("{date}", item["question"])  # the original is not changed

    def test_question_without_date_is_refused(self):
        with self.assertRaises(cli.UsageError):
            cli.fill_date({"id": "d01", "question": "no date here"}, dt.date(2026, 12, 12))


class Split(unittest.TestCase):
    def test_dev_split_loads_with_the_dataset_loader(self):
        args = cli.build_parser().parse_args(["run", "--system", "nearest", "--split", "dev"])
        items, dataset = cli.load_items(args)
        self.assertEqual([item["id"] for item in items], [f"d{n:02d}" for n in range(1, 19)])
        self.assertEqual((dataset["version"], dataset["split"], dataset["file"]),
                         ("v1", "dev", "evals/data/v1/dev.jsonl"))

    def test_split_or_items_not_both(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            cli.build_parser().parse_args(["run", "--system", "nearest", "--split", "dev", "--items", "x"])

    def test_a_date_outside_the_snapshot_is_refused(self):
        with self.assertRaisesRegex(cli.UsageError, "outside the timetable snapshot"):
            cli.snapshot_record(dt.date(2027, 1, 9))
        self.assertEqual(cli.snapshot_record(dt.date(2026, 12, 12))["facts_snapshot"], "gate1")


class AnswerAll(unittest.TestCase):
    def test_every_item_and_repeat_and_skips(self):
        system = EchoSystem()
        self.assertIsInstance(system, System)
        got = list(cli.answer_all(system, cli.read_items(FIXTURE), dt.date(2026, 12, 12), k=2))
        self.assertEqual([(item["id"], repeat, answer is None) for item, repeat, answer in got],
                         [("d01", 1, False), ("d01", 2, False), ("d04", 1, False), ("d04", 2, False),
                          ("d07", 1, True), ("d07", 2, True)])
        self.assertTrue(all("{date}" not in question for _, question, _ in system.seen))

    def test_an_invalid_answer_becomes_an_error_answer(self):
        class Sloppy(EchoSystem):
            def answer(self, item, ctx):
                answer = super().answer(item, ctx)
                if item["id"] == "d01":
                    answer["towns"] = [{"name": ""}]  # no claims, empty name
                if item["id"] == "d04":
                    answer["item_id"] = "d05"
                return answer

        got = list(cli.answer_all(Sloppy(), cli.read_items(FIXTURE)[:2], dt.date(2026, 12, 12)))
        first, second = got[0][2], got[1][2]
        self.assertEqual((first["status"], second["status"]), ("error", "error"))
        self.assertIn("invalid answer: $.towns[0]", first["error"])
        self.assertIn("answers d05 repeat 1, not d04", second["error"])

    def run_main(self, argv: list[str]) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(argv)
        return code, err.getvalue()

    def test_a_paid_system_without_max_usd_is_refused_up_front(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}), \
                mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("network used")):
            code, err = self.run_main(["run", "--system", "plain", "--model", "gemini-4-neon",
                                       "--items", str(FIXTURE), "--results-dir", tmp])
            self.assertEqual(list(Path(tmp).iterdir()), [])  # no run folder, no answer
        self.assertEqual(code, 2)
        self.assertIn("--max-usd", err)

    def test_a_recording_is_not_repeated(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, err = self.run_main(["run", "--system", "replay:gate1/maps", "--items", str(FIXTURE),
                                       "--k", "3", "--results-dir", tmp])
            self.assertEqual(list(Path(tmp).iterdir()), [])
        self.assertEqual(code, 2)
        self.assertIn("--k 1", err)

    def test_answers_to_items_not_in_the_dataset_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _ = self.run_main(["run", "--system", "replay:gate1/maps", "--items", str(FIXTURE),
                                     "--results-dir", tmp])
            self.assertEqual(code, 0)
            fewer = Path(tmp) / "fewer"
            fewer.mkdir()
            (fewer / FIXTURE.name).write_text(FIXTURE.read_text(encoding="utf-8").splitlines()[0] + "\n",
                                              encoding="utf-8")
            (run,) = [p for p in Path(tmp).iterdir() if p.name != "fewer"]
            code, err = self.run_main(["grade", str(run), "--offline", "--facts", str(paths.REPLAY_DIR / "facts"),
                                       "--data-root", str(fewer), "--results-dir", tmp])
        self.assertEqual(code, 2)
        self.assertIn("answers to items not in the dataset: d04", err)

    def test_items_from_outside_the_repo_are_found_with_data_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "items"
            outside.mkdir()
            (outside / "mine.jsonl").write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
            results = str(Path(tmp) / "results")
            code, _ = self.run_main(["run", "--system", "replay:gate1/maps", "--items", str(outside / "mine.jsonl"),
                                     "--results-dir", results])
            self.assertEqual(code, 0)
            (run,) = [p.name for p in Path(results).iterdir()]
            grade = ["grade", run, "--offline", "--facts", str(paths.REPLAY_DIR / "facts"), "--results-dir", results]
            code, err = self.run_main(grade)
            self.assertEqual(code, 2)
            self.assertIn("--data-root <the folder holding mine.jsonl>", err)
            code, _ = self.run_main(grade + ["--data-root", str(outside)])
            self.assertEqual(code, 0)

    def test_unknown_system_exits_2(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = cli.main(["run", "--system", "nope", "--items", str(FIXTURE)])
        self.assertEqual(code, 2)
        self.assertIn("unknown system 'nope'", err.getvalue())


if __name__ == "__main__":
    unittest.main()
