"""`replay` turns gate 1's recorded answers into answers, and skips what was never recorded."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import tempfile
import unittest
from pathlib import Path

from evals.harness import cli
from evals.harness.results import ANSWERS, RUN, result_problems
from evals.harness.systems import RunContext, SkipItem, SystemSpecError, make_system
from evals.harness.systems.replay import RECORDED_DATE, ReplaySystem, gate1_question
from evals.harness.tests.answers import gate1_items, shape_problems
from evals.harness.tests.test_cli import FIXTURE

SYSTEMS = ("maps", "maps_loop", "app_chatgpt", "app_gemini")
# (answers, skipped) of each recording on gate 1's 18 questions, and the errors among the answers
EXPECTED = {"maps": (2, 16, 0), "maps_loop": (3, 15, 1), "app_chatgpt": (12, 6, 0), "app_gemini": (12, 6, 0)}


class Mapping(unittest.TestCase):
    def test_origin_first_then_id(self):
        self.assertEqual(gate1_question({"id": "d05", "origin": "gate1:q05"}), "q05")
        self.assertEqual(gate1_question({"id": "d13", "origin": "new"}), "r01")
        self.assertEqual(gate1_question({"id": "d18"}), "r06")
        self.assertEqual(gate1_question({"id": "d12"}), "q12")


class Recordings(unittest.TestCase):
    def test_every_recorded_answer_is_valid_and_skips_are_not_failures(self):
        ctx = RunContext(date=RECORDED_DATE)
        for recorded in SYSTEMS:
            with self.subTest(recorded):
                system = make_system(f"replay:gate1/{recorded}")
                answers, skipped = [], 0
                for item in gate1_items():
                    try:
                        answers.append(system.answer(item, ctx))
                    except SkipItem:
                        skipped += 1
                for answer in answers:
                    self.assertEqual(shape_problems(answer), [], answer["item_id"])
                    self.assertIsNone(answer["trace_id"])
                    self.assertEqual(answer["system"], f"replay:gate1/{recorded}")
                errors = sum(answer["status"] == "error" for answer in answers)
                self.assertEqual((len(answers), skipped, errors), EXPECTED[recorded])

    def test_maps_q01_keeps_its_cost_and_tokens(self):
        answer = ReplaySystem("gate1/maps").answer({"id": "d01", "origin": "gate1:q01"},
                                                   RunContext(date=RECORDED_DATE))
        self.assertEqual(answer["status"], "ok")
        self.assertEqual(len(answer["towns"]), 10)
        self.assertEqual(answer["towns"][0], {"name": "Wieliczka", "claims": []})
        self.assertEqual(answer["cost_usd"], 0.260877)
        self.assertEqual(answer["rounds"], 1)
        call = answer["usage"]["calls"][0]
        self.assertEqual((call["input_tokens"], call["output_tokens"], call["reasoning_tokens"]),
                         (829, 17226 - 16169, 16169))
        self.assertEqual(answer["usage"]["tool_calls"], {"google_maps": 18})

    def test_maps_loop_adds_up_its_rounds(self):
        answer = ReplaySystem("gate1/maps_loop").answer({"id": "d01", "origin": "gate1:q01"},
                                                        RunContext(date=RECORDED_DATE))
        self.assertEqual(answer["rounds"], 3)
        self.assertEqual(len(answer["usage"]["calls"]), 3)
        self.assertAlmostEqual(answer["cost_usd"], 1.143102)

    def test_maps_loop_q07_did_not_finish(self):
        answer = ReplaySystem("gate1/maps_loop").answer({"id": "d07", "origin": "gate1:q07"},
                                                        RunContext(date=RECORDED_DATE))
        self.assertEqual((answer["status"], answer["towns"]), ("error", []))
        self.assertIn("did not finish", answer["error"])

    def test_apps_measured_nothing(self):
        answer = ReplaySystem("gate1/app_gemini").answer({"id": "d02", "origin": "gate1:q02"},
                                                         RunContext(date=RECORDED_DATE))
        self.assertEqual((answer["seconds"], answer["cost_usd"], answer["usage"]["calls"]), (None, None, []))
        self.assertTrue(answer["towns"])

    def test_unknown_recording(self):
        for spec in ("replay", "replay:gate1/nope", "replay:other/maps"):
            with self.subTest(spec), self.assertRaises(SystemSpecError):
                make_system(spec)


class Run(unittest.TestCase):
    def test_a_replay_run_writes_answers_and_counts_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            system = make_system("replay:gate1/maps")
            folder = cli.execute_run(system, cli.read_items(FIXTURE), dataset=cli.dataset_record(FIXTURE),
                                     root=Path(tmp), date=cli.travel_date(system, None))
            totals = folder.read_json(RUN)["totals"]
            self.assertEqual((totals["answers"], totals["skipped"], totals["error"]), (2, 1, 0))
            self.assertEqual([a["item_id"] for a in folder.rows(ANSWERS)], ["d01", "d04"])
            self.assertEqual(folder.read_json(RUN)["travel_date"], "2026-12-05")

    def test_dev_split_run_writes_valid_answers_and_run_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stdout(io.StringIO()):
                code = cli.main(["run", "--system", "replay:gate1/maps_loop", "--split", "dev", "--results-dir", tmp])
            self.assertEqual(code, 0)
            (folder,) = [cli.RunFolder(path) for path in Path(tmp).iterdir()]
            record = folder.read_json(RUN)
            self.assertEqual(result_problems("run", record), [])
            self.assertEqual((record["dataset"]["split"], record["timetable_sha256"][:16], record["facts_snapshot"]),
                             ("dev", "04488f41775c2adf", "gate1"))
            answers = folder.rows(ANSWERS)
            self.assertEqual([(a["item_id"], a["status"]) for a in answers],
                             [("d01", "ok"), ("d04", "ok"), ("d07", "error")])
            self.assertTrue(all(shape_problems(a) == [] for a in answers))
            self.assertEqual(record["totals"]["skipped"], 15)

    def test_a_recording_answers_only_for_its_date(self):
        system = make_system("replay:gate1/maps")
        with self.assertRaisesRegex(cli.UsageError, "recorded for 2026-12-05"):
            cli.travel_date(system, dt.date(2026, 12, 12))
        self.assertEqual(cli.travel_date(system, dt.date(2026, 12, 5)), RECORDED_DATE)


if __name__ == "__main__":
    unittest.main()
