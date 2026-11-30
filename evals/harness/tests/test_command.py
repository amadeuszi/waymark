"""`command`: a good answer, bad JSON, a timeout and a crash; the last three become error answers."""

from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

from evals.harness.systems import RunContext, SystemSpecError, make_system
from evals.harness.tests.answers import shape_problems
from evals.harness.tests.test_interrupted import FACTS, call

AGENT = Path(__file__).parent / "fixtures" / "command_agent.py"
ITEM = {"id": "d01", "question": "Castles near Kraków on Saturday 12 December 2026?"}
DATE = dt.date(2026, 12, 12)


def run(mode: str, deadline: float = 20.0, repeat: int = 1) -> dict:
    system = make_system("command:tiny", {"command": f"{sys.executable} {AGENT} {mode}"})
    return system.answer(ITEM, RunContext(date=DATE, repeat=repeat, deadline_seconds=deadline))


class Command(unittest.TestCase):
    def test_good_answer(self):
        answer = run("good", repeat=2)
        self.assertEqual(shape_problems(answer), [])
        self.assertEqual((answer["status"], answer["system"], answer["repeat"]), ("ok", "command:tiny", 2))
        self.assertEqual(answer["text"], f"{ITEM['question']} | 2026-12-12")  # stdin carried item and run
        self.assertIsInstance(answer["seconds"], float)  # filled in: the program measured nothing

    def test_bad_json(self):
        answer = run("bad-json")
        self.assertEqual(answer["status"], "error")
        self.assertIn("not a JSON object", answer["error"])

    def test_not_an_answer(self):
        answer = run("not-an-answer")
        self.assertEqual(answer["status"], "error")
        self.assertIn("not a valid answer", answer["error"])

    def test_timeout(self):
        answer = run("sleep", deadline=0.5)
        self.assertEqual(shape_problems(answer), [])
        self.assertEqual((answer["status"], answer["error"], answer["seconds"]), ("error", "timeout after 0.5 s", 0.5))
        self.assertEqual((answer["towns"], answer["cost_usd"], answer["trace_id"]), ([], None, None))

    def test_crash(self):
        answer = run("crash")
        self.assertEqual(answer["status"], "error")
        self.assertEqual(answer["error"], "exit code 3: Traceback: something broke")

    def test_program_that_does_not_exist(self):
        system = make_system("command", {"command": "/no/such/program"})
        answer = system.answer(ITEM, RunContext(date=DATE))
        self.assertEqual(answer["status"], "error")
        self.assertIn("could not start", answer["error"])

    def test_needs_a_command(self):
        with self.assertRaises(SystemSpecError):
            make_system("command", {})


if __name__ == "__main__":
    unittest.main()


class AgentThatCannotStart(unittest.TestCase):
    """The behavior verifier's repro: a program that is not there answers every item with an error.
    `run` warns; `report` shows "18 of 18, 18 errors" and exits 1, so it never reads as a score."""

    def test_every_answer_an_error_is_shown_and_report_exits_1(self):
        missing = "python3 evals/harness/tests/fixtures/no_such_agent.py"
        with tempfile.TemporaryDirectory() as root:
            code, err = call("run", "--system", "command:agent", "--command", missing, "--split", "dev",
                             "--results-dir", root)
            self.assertEqual(code, 0, err)
            self.assertIn("warning: every answer is an error, so the system did not run; the first: ", err)
            self.assertIn("no_such_agent.py", err)
            (folder,) = Path(root).iterdir()
            code, err = call("grade", folder.name, "--offline", "--facts", str(FACTS), "--results-dir", root)
            self.assertEqual(code, 0, err)
            code, err = call("report", "--results-dir", root)
            self.assertEqual(code, 1, err)
            self.assertIn(f"warning: {folder.name}: every answer is an error (18), so the system did not run", err)
            summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["answers"], {"ok": 0, "no_answer": 0, "error": 18})
            table = (Path(root) / "README.md").read_text(encoding="utf-8")
            self.assertIn("| `command:agent` | 18 of 18, 18 errors (dev, k=1) |", table)
