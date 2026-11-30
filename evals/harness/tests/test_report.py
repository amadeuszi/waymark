"""report.py: summary.json with an interval and its questions (n_questions) on every metric, and the table."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from evals.harness import cli, report, stats
from evals.harness.results import ANSWERS, GRADES, RUN, SUMMARY, ResultsError, RunFolder, result_problems

RUN_ID = "20261201T0000Z-fake-0000000"
RECORD = {"run_id": RUN_ID, "system": {"name": "fake", "config": {}}, "dataset": {"split": "dev"},
          "k": 1, "seed": 1, "totals": {"items": 18}}
CODE_GRADED = ("limits_broken", "unfit", "fitting_towns", "pass_k", "nothing_fits_said", "citations_valid")
CELLS = ("place", "region", "population", "no_car", "direct_train", "train_time", "fit")


def town(item: str, repeat: int = 1, broken: bool = False, fit: str = "yes", counted: bool = True,
         graded: bool = True, unknown: str | None = None, claims: tuple[int, int] = (0, 0)) -> dict:
    row = {"kind": "town", "item_id": item, "repeat": repeat, "counted": counted, "graded": graded, "trap": False,
           **{cell: "n/a" for cell in CELLS}, "place": "pass", "no_car": "pass", "train_time": "pass", "fit": fit,
           "claims": claims[1], "claims_valid": claims[0]}
    if broken:
        row["train_time"] = "break"
    if unknown:
        row[unknown] = "unknown"
    if not graded:
        row.update({cell: "unknown" for cell in ("place", "no_car", "train_time", "fit")})
    return row


def answer_grade(item: str, repeat: int = 1, trap: bool = False) -> dict:
    return {"kind": "answer", "item_id": item, "repeat": repeat, "trap": trap}


def answer(item: str, repeat: int = 1, status: str = "ok", towns: int = 1, nothing_fits: bool = False,
           cost: float | None = None, seconds: float | None = None, rounds: int = 1, tools: int = 0) -> dict:
    return {"item_id": item, "repeat": repeat, "status": status, "nothing_fits": nothing_fits,
            "towns": [{"name": f"T{n}", "claims": []} for n in range(towns)], "cost_usd": cost, "seconds": seconds,
            "rounds": rounds, "usage": {"calls": [], "tool_calls": {"search": tools} if tools else {}}}


class Summary(unittest.TestCase):
    def test_a_break_next_to_an_unknown_cell_follows_gate1s_rule(self):
        # Gate 1's score.py scores a row only when every cell is decided, except that a `place`
        # break makes the other cells n/a. So a break beside an unknown cell is left out of the
        # town shares (and counted as unknown), yet it still fails its answer for pass^k.
        no_place = town("d01", fit="n/a")
        no_place.update(place="break", no_car="n/a", train_time="n/a")
        grades = [answer_grade("d01"), answer_grade("d02"), no_place,
                  town("d02", broken=True, unknown="region")]
        summary = report.summarize(RECORD, [answer("d01"), answer("d02")], grades, resamples=200)
        m = summary["metrics"]
        self.assertEqual((m["limits_broken"]["numerator"], m["limits_broken"]["denominator"]), (1, 1))
        self.assertEqual(summary["towns"]["unknown"], 1)
        self.assertEqual((m["pass_k"]["numerator"], m["pass_k"]["denominator"]), (0, 2))

    def test_town_shares_count_only_listed_graded_decided_towns(self):
        answers = [answer("d01", towns=6), answer("d02", towns=2)]
        grades = [answer_grade("d01"), answer_grade("d02"),
                  town("d01", broken=True), town("d01", fit="no"), town("d01"),
                  town("d01", counted=False, broken=True),  # listed twice: counts once
                  town("d01", graded=False),  # facts missing: left out, counted as not graded
                  town("d01", unknown="no_car"),  # a cell left unknown: left out
                  town("d02"), town("d02", broken=True, fit="no")]
        summary = report.summarize(RECORD, answers, grades, resamples=200)
        m = summary["metrics"]
        self.assertEqual((m["limits_broken"]["numerator"], m["limits_broken"]["denominator"]), (2, 5))
        self.assertEqual((m["unfit"]["numerator"], m["unfit"]["denominator"]), (2, 5))
        self.assertEqual(m["limits_broken"]["n_questions"], 2)
        self.assertEqual(summary["towns"], {"listed": 8, "counted": 7, "decided": 5, "unknown": 1, "ungraded": 1})
        self.assertEqual((summary["n_items"], summary["n_answered"], summary["n_skipped"]), (18, 2, 16))
        self.assertEqual(result_problems("summary", summary), [])

    def test_every_code_graded_metric_has_an_interval_and_n_questions(self):
        answers = [answer(f"d{n:02d}", towns=3) for n in range(1, 6)] + [answer("d13", towns=0, nothing_fits=True)]
        grades = [answer_grade(f"d{n:02d}") for n in range(1, 6)] + [answer_grade("d13", trap=True)]
        grades += [town(f"d{n:02d}", broken=n == 2, fit="no" if n == 3 else "yes", claims=(1, 2))
                   for n in range(1, 6) for _ in range(3)]
        m = report.summarize(RECORD, answers, grades, resamples=500)["metrics"]
        for name in CODE_GRADED:
            with self.subTest(name):
                self.assertIsNotNone(m[name]["value"])
                self.assertLessEqual(m[name]["low"], m[name]["value"])
                self.assertGreaterEqual(m[name]["high"], m[name]["value"])
                self.assertGreater(m[name]["n_questions"], 0)
        self.assertEqual(m["nothing_fits_said"]["value"], 1.0)
        self.assertEqual(m["citations_valid"]["value"], 0.5)
        self.assertEqual(m["pass_k"]["numerator"], 5)  # d02 broke a limit; the trap listed nothing

    def test_pass_k_needs_every_repeat_and_leaves_undecided_questions_out(self):
        record = {**RECORD, "k": 3}
        answers = [answer(q, r) for q in ("d01", "d02", "d03", "d04") for r in (1, 2, 3)]
        grades = [town(q, r) for q in ("d01", "d02", "d03", "d04") for r in (1, 2, 3)]
        grades[3] = town("d02", 1, broken=True)  # d02: one repeat of three broke a limit
        grades[6] = town("d03", 1, unknown="region")  # d03: undecided, nothing broken
        grades[9] = town("d04", 1, unknown="region")  # d04: undecided and ...
        grades[10] = town("d04", 2, broken=True)  # ... a broken repeat: fails
        m = report.summarize(record, answers, grades, resamples=100)["metrics"]["pass_k"]
        self.assertEqual((m["numerator"], m["denominator"], m["method"]), (1, 3, "wilson"))

    def test_an_error_answer_fails_pass_k_and_a_trap_with_towns_is_not_nothing_fits(self):
        answers = [answer("d01", status="error", towns=0), answer("d13", towns=1)]
        grades = [answer_grade("d01"), answer_grade("d13", trap=True), town("d13")]
        m = report.summarize(RECORD, answers, grades, resamples=100)["metrics"]
        self.assertEqual((m["pass_k"]["numerator"], m["pass_k"]["denominator"]), (1, 2))
        self.assertEqual((m["nothing_fits_said"]["value"], m["nothing_fits_said"]["denominator"]), (0.0, 1))

    def test_errors_and_no_answers_are_counted_apart_and_named_in_answered(self):
        # DESIGN.md 2.5: errors are their own share, never hidden among the answers.
        answers = [answer("d01"), answer("d02", status="error", towns=0), answer("d03", status="no_answer", towns=0)]
        summary = report.summarize(RECORD, answers, [town("d01")], resamples=100)
        self.assertEqual(summary["answers"], {"ok": 1, "no_answer": 1, "error": 1})
        self.assertEqual(result_problems("summary", {**summary, "run_id": RUN_ID}), [])
        self.assertEqual(report.table_row(summary)[2], "3 of 18, 1 error, 1 no answer (dev, k=1)")
        self.assertTrue(report.headline(summary).startswith("3 of 18 answered, 1 error, 1 no answer; "))
        self.assertFalse(report.all_errors(summary))
        m = summary["metrics"]
        self.assertEqual((m["pass_k"]["numerator"], m["pass_k"]["denominator"]), (1, 3))  # both fail pass^k
        self.assertEqual((m["fitting_towns"]["numerator"], m["fitting_towns"]["denominator"]), (1, 3))  # and find 0

    def test_with_repeats_the_errors_are_counted_in_answers(self):
        answers = [answer(q, r, status="error" if (q, r) == ("d02", 3) else "ok") for q in ("d01", "d02")
                   for r in (1, 2, 3)]
        summary = report.summarize({**RECORD, "k": 3}, answers, [], resamples=100)
        self.assertEqual(report.table_row(summary)[2], "2 of 18, 1 error of 6 answers (dev, k=3)")

    def test_only_ok_answers_say_nothing_more(self):
        summary = report.summarize(RECORD, [answer("d01")], [town("d01")], resamples=100)
        self.assertEqual(report.table_row(summary)[2], "1 of 18 (dev, k=1)")

    def test_fitting_towns_count_at_most_ten_per_answer(self):
        grades = [town("d01") for _ in range(12)] + [town("d02") for _ in range(4)] + [town("d02", fit="no")]
        m = report.summarize(RECORD, [answer("d01", towns=12), answer("d02", towns=5)], grades,
                             resamples=100)["metrics"]["fitting_towns"]
        self.assertEqual((m["value"], m["numerator"], m["denominator"]), (7.0, 14, 2))

    def test_fitting_towns_leave_out_an_answer_whose_count_is_not_known(self):
        # A town not graded, or with a cell unknown, might still fit: its answer's count would only be
        # a lower bound, so the answer is left out (as pass^k leaves out an undecided question).
        answers = [answer("d01", towns=3), answer("d02", towns=4), answer("d03", towns=3),
                   answer("d04", towns=0, nothing_fits=True), answer("d05", status="error", towns=0),
                   answer("d06", towns=3), answer("d07", towns=11)]
        grades = [town("d01"), town("d01"), town("d01", fit="no"),  # 2, known
                  *[town("d02", graded=False) for _ in range(4)],  # nothing graded: left out
                  town("d03"), town("d03", graded=False), town("d03", unknown="region"),  # 1 or more: left out
                  town("d06"), town("d06", broken=True, unknown="region"),  # broken or unfit whatever the
                  town("d06", fit="no", unknown="region"),  # unknown cell says: 1, known
                  *[town("d07") for _ in range(10)], town("d07", graded=False)]  # 10 already: the cap, known
        m = report.summarize(RECORD, answers, grades, resamples=100)["metrics"]["fitting_towns"]
        self.assertEqual((m["numerator"], m["denominator"], m["n_questions"]), (13, 5, 5))  # d01 d04 d05 d06 d07
        self.assertEqual(m["value"], 2.6)

    def test_cost_time_and_rounds(self):
        answers = [answer("d01", cost=1.0, seconds=10, rounds=3, tools=4), answer("d02", cost=3.0, seconds=30),
                   answer("d03", cost=None, seconds=None)]
        grades = [town("d01"), town("d02", broken=True), town("d03")]
        m = report.summarize(RECORD, answers, grades, resamples=100)["metrics"]
        self.assertEqual((m["cost_per_answer"]["value"], m["cost_per_answer"]["n_questions"]), (2.0, 2))
        self.assertEqual(m["cost_per_answer_keeping_limits"]["value"], 4.0)  # $4 spent, 1 answer kept every limit
        self.assertEqual((m["seconds_median"]["value"], m["seconds_median"]["method"]), (20.0, "none"))
        self.assertEqual((m["rounds_per_answer"]["value"], m["tool_calls_per_answer"]["value"]),
                         (round(5 / 3, 6), round(4 / 3, 6)))

    def test_nothing_measured_is_null_not_zero(self):
        m = report.summarize(RECORD, [answer("d01")], [town("d01")], resamples=100)["metrics"]
        for name in ("nothing_fits_said", "citations_valid", "cost_per_answer", "seconds_median"):
            with self.subTest(name):
                self.assertEqual((m[name]["value"], m[name]["low"], m[name]["method"]), (None, None, "none"))

    def test_the_worked_example_of_design_2_3(self):
        broken = [0, 0, 1, 0, 3, 0, 1, 5, 0, 2, 0, 0, 4, 1, 7]  # 24 of 120 towns, 8 per question
        answers = [answer(f"d{n:02d}", towns=8) for n in range(1, 16)]
        grades = [town(f"d{n:02d}", broken=i < count) for n, count in enumerate(broken, 1) for i in range(8)]
        m = report.summarize(RECORD, answers, grades)["metrics"]["limits_broken"]
        self.assertEqual((m["value"], m["method"]), (0.2, "cluster_bootstrap"))
        self.assertAlmostEqual(100 * m["low"], 7.5, delta=1.0)
        self.assertAlmostEqual(100 * m["high"], 34.2, delta=1.0)

    def test_the_same_grades_give_the_same_summary(self):
        answers, grades = [answer("d01", towns=2), answer("d02")], [town("d01"), town("d01", broken=True), town("d02")]
        self.assertEqual(report.summarize(RECORD, answers, grades), report.summarize(RECORD, answers, grades))


def broken_per_question(broken: list[int], towns: int | list[int] = 8, **answer_fields) -> dict:
    """A summary of one answer per question, `broken[i]` of its towns breaking a limit."""
    sizes = towns if isinstance(towns, list) else [towns] * len(broken)
    items = [f"d{n:02d}" for n in range(1, len(broken) + 1)]
    answers = [answer(q, towns=size, **answer_fields) for q, size in zip(items, sizes)]
    grades = [answer_grade(q) for q in items]
    grades += [town(q, broken=i < count) for q, count, size in zip(items, broken, sizes) for i in range(size)]
    return report.summarize(RECORD, answers, grades, resamples=500)


def rounded(interval) -> tuple[float, float]:
    return tuple(round(value, report.DIGITS) for value in interval)


class NoZeroWidthInterval(unittest.TestCase):
    """DESIGN.md 2.3: "0 of 15 does not prove 0%". When every question gives the same value, every
    resample does too, so a share takes Wilson over its q questions and a mean says no variation."""

    def test_no_event(self):
        m = broken_per_question([0, 0])["metrics"]["limits_broken"]
        self.assertEqual((m["value"], m["numerator"], m["denominator"], m["n_questions"], m["method"]),
                         (0.0, 0, 16, 2, "wilson_questions"))
        self.assertEqual((m["low"], m["high"]), rounded(stats.wilson(0, 2)))  # 0 of 2 questions
        self.assertAlmostEqual(100 * m["high"], 65.8, delta=0.1)

    def test_all_events(self):
        m = broken_per_question([8, 8, 8])["metrics"]["limits_broken"]
        self.assertEqual((m["value"], m["method"]), (1.0, "wilson_questions"))
        self.assertEqual((m["low"], m["high"]), rounded(stats.wilson(3, 3)))
        self.assertLess(m["low"], 0.5)

    def test_one_question(self):
        m = broken_per_question([3])["metrics"]["limits_broken"]  # 3 of 8 towns
        self.assertEqual((m["value"], m["n_questions"], m["method"]), (0.375, 1, "wilson_questions"))
        self.assertEqual((m["low"], m["high"]), rounded(stats.wilson_share(0.375, 1)))

    def test_every_resample_identical_with_a_share_in_between(self):
        m = broken_per_question([1, 2], towns=[2, 4])["metrics"]["limits_broken"]  # 1 of 2 and 2 of 4
        self.assertEqual((m["value"], m["method"]), (0.5, "wilson_questions"))
        self.assertEqual((m["low"], m["high"]), rounded(stats.wilson_share(0.5, 2)))

    def test_a_mean_with_no_variation_has_no_interval(self):
        m = broken_per_question([0, 0], cost=0.25)["metrics"]
        for name, value in [("fitting_towns", 8.0), ("cost_per_answer", 0.25), ("rounds_per_answer", 1.0),
                            ("tool_calls_per_answer", 0.0)]:
            with self.subTest(name):
                self.assertEqual((m[name]["value"], m[name]["low"], m[name]["high"], m[name]["method"]),
                                 (value, None, None, "no_variation"))

    def test_the_normal_case_is_unchanged(self):
        broken = [0, 0, 1, 0, 3, 0, 1, 5, 0, 2, 0, 0, 4, 1, 7]  # DESIGN.md 2.3's worked example
        m = broken_per_question(broken)["metrics"]["limits_broken"]
        self.assertEqual(m["method"], "cluster_bootstrap")
        self.assertEqual((m["low"], m["high"]),
                         rounded(stats.cluster_bootstrap([(c, 8) for c in broken], resamples=500, seed=1)))
        self.assertEqual(broken_per_question([1, 0, 2], cost=0.25)["metrics"]["fitting_towns"]["method"],
                         "cluster_bootstrap")

    def test_the_table_marks_wilson_and_no_variation_and_says_why(self):
        summary = broken_per_question([0, 0], cost=0.25)
        self.assertEqual(result_problems("summary", summary), [])
        row = report.table_row(summary)
        self.assertEqual(row[3], "0.0% [0.0–65.8]† (0/16 towns, 2 q)")
        self.assertEqual(row[5], "8.0 [no variation] (2 q)")
        self.assertEqual(row[6], "100.0% [34.2–100.0] (2/2 q)")  # one value per question: Wilson, no mark
        self.assertEqual(row[9], "$0.250 [no variation] (2 q)")
        table = report.results_table([summary])
        self.assertNotIn("–0.0]", table.replace("[0.0–65.8]", ""))
        self.assertIn("**† and [no variation]:** every question gave the same value (none or all of its towns "
                      "broken, or one question), so resampling cannot vary it: a share's interval is then Wilson "
                      "with the q questions as the tries, and a mean says [no variation] instead of an interval.",
                      table)


class Command(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def make_run(self, run_id: str, graded: bool = True) -> RunFolder:
        folder = RunFolder.create(self.root, run_id)
        folder.write_json(RUN, {**RECORD, "run_id": run_id})
        folder.append(ANSWERS, answer("d01", towns=2))
        if graded:
            for row in (answer_grade("d01"), town("d01"), town("d01", broken=True)):
                folder.append(GRADES, row)
        return folder

    def call(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["report", *argv, "--results-dir", str(self.root)])
        return code, out.getvalue(), err.getvalue()

    def test_writes_summaries_and_the_table_newest_first(self):
        older, newer = self.make_run("20261201T0000Z-fake-0000000"), self.make_run("20261202T0000Z-fake-0000000")
        self.make_run("20261203T0000Z-fake-0000000", graded=False)
        code, out, _ = self.call()
        self.assertEqual(code, 0)
        self.assertIn("limits broken 50.0%", out)
        self.assertTrue(older.has(SUMMARY) and newer.has(SUMMARY))
        table = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertLess(table.index("20261202T0000Z"), table.index("20261201T0000Z"))
        self.assertNotIn("20261203T0000Z", table)
        self.assertIn("50.0% [", table)
        self.assertIn("(1/2 towns, 1 q)", table)

    def test_the_table_says_what_q_is_and_summary_json_names_it_n_questions(self):
        # Without it, Gemini's fitting towns over 5 q read as comparable with ChatGPT's over 11 q.
        folder = self.make_run("20261201T0000Z-fake-0000000")
        self.assertEqual(self.call()[0], 0)
        table = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("**q = the questions behind that share.** Town shares count the questions with a town "
                      "decided; fitting towns and pass^k leave out a question with a town not yet decided. "
                      "Compare systems only on the questions they share.", table)
        self.assertNotIn("n answered", table)
        summary = folder.read_json(SUMMARY)
        self.assertEqual(result_problems("summary", summary), [])
        for name, m in summary["metrics"].items():
            with self.subTest(name):
                self.assertIn("n_questions", m)
                self.assertNotIn("n_answered", m)  # answered stays the top-level count of questions answered
        self.assertEqual(summary["n_answered"], 1)

    def test_a_run_whose_every_answer_is_an_error_is_shown_so_and_exits_1(self):
        folder = RunFolder.create(self.root, "20261201T0000Z-fake-0000000")
        folder.write_json(RUN, {**RECORD, "run_id": folder.run_id})
        for item in ("d01", "d02"):
            folder.append(ANSWERS, {**answer(item, status="error", towns=0, cost=0.01, seconds=300.0),
                                    "error": "timeout after 300 s"})
            folder.append(GRADES, answer_grade(item))
        code, out, err = self.call()
        self.assertEqual(code, 1)
        self.assertIn("warning: 20261201T0000Z-fake-0000000: every answer is an error (2), so the system did not "
                      "run and its shares measure nothing of it; the first: timeout after 300 s", err)
        self.assertIn("2 of 18 answered, 2 errors;", out)
        # Each quality cell is n/a (its 0.0 fitting towns and 0.0% pass^k measure nothing), but the errors were
        # paid for and waited on: cost per answer and the median time stay.
        table = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("| 2 of 18, 2 errors (dev, k=1) | n/a | n/a | n/a | n/a | n/a | n/a | $0.010 [no variation] "
                      "(2 q) | 300.0 s | 0 unknown, 0 not graded |", table)
        self.assertEqual(folder.read_json(SUMMARY)["metrics"]["pass_k"]["numerator"], 0)  # summary.json keeps it

    def test_an_ungraded_run_named_is_refused(self):
        self.make_run("20261201T0000Z-fake-0000000", graded=False)
        code, _, err = self.call("20261201T0000Z-fake-0000000")
        self.assertEqual(code, 2)
        self.assertIn("not graded yet", err)

    def test_nothing_graded_is_a_usage_error(self):
        code, _, err = self.call()
        self.assertEqual(code, 2)
        self.assertIn("no graded run", err)

    def test_report_run_raises_without_grades(self):
        with self.assertRaises(ResultsError):
            report.report_run(self.make_run("20261201T0000Z-fake-0000000", graded=False))


if __name__ == "__main__":
    unittest.main()
