"""The command line: three commands, items read line by line, `{date}` filled in, skips counted."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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


class AnswerAll(unittest.TestCase):
    def test_every_item_and_repeat_and_skips(self):
        system = EchoSystem()
        self.assertIsInstance(system, System)
        got = list(cli.answer_all(system, cli.read_items(FIXTURE), dt.date(2026, 12, 12), k=2))
        self.assertEqual([(item["id"], repeat, answer is None) for item, repeat, answer in got],
                         [("d01", 1, False), ("d01", 2, False), ("d04", 1, False), ("d04", 2, False),
                          ("d07", 1, True), ("d07", 2, True)])
        self.assertTrue(all("{date}" not in question for _, question, _ in system.seen))

    def test_unknown_system_exits_2(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = cli.main(["run", "--system", "nope", "--items", str(FIXTURE)])
        self.assertEqual(code, 2)
        self.assertIn("unknown system 'nope'", err.getvalue())


if __name__ == "__main__":
    unittest.main()
