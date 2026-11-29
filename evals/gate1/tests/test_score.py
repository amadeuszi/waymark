"""The decision rule and the check sheet (score.py)."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from evals.gate1 import score
from evals.gate1.score import Counts


class FirstRule(unittest.TestCase):
    """Stop: 5% or fewer break a limit and 10% or fewer are unfit. Go: 15% or more break one."""

    def verdict(self, listed: int, broken: int, unfit: int) -> str:
        return score.first_verdict(Counts(listed, broken, unfit))

    def test_stop_at_exactly_5_and_10_percent(self):
        self.assertEqual(self.verdict(20, 1, 2), "stop")
        self.assertEqual(self.verdict(100, 5, 10), "stop")
        self.assertEqual(self.verdict(100, 0, 0), "stop")

    def test_just_over_5_percent_broken_is_between(self):
        self.assertEqual(self.verdict(100, 6, 0), "between")
        self.assertEqual(self.verdict(39, 2, 0), "between")   # 5.13%
        self.assertEqual(self.verdict(1000, 51, 0), "between")

    def test_just_over_10_percent_unfit_is_between_even_with_nothing_broken(self):
        self.assertEqual(self.verdict(100, 0, 11), "between")
        self.assertEqual(self.verdict(100, 5, 11), "between")
        self.assertEqual(self.verdict(29, 0, 3), "between")   # 10.3%
        self.assertEqual(self.verdict(100, 0, 100), "between")  # unfit alone never says go here

    def test_go_at_exactly_15_percent_broken(self):
        self.assertEqual(self.verdict(20, 3, 0), "go")
        self.assertEqual(self.verdict(100, 15, 0), "go")
        self.assertEqual(self.verdict(100, 15, 100), "go")
        self.assertEqual(self.verdict(100, 100, 0), "go")

    def test_just_under_15_percent_broken_is_between(self):
        self.assertEqual(self.verdict(100, 14, 0), "between")
        self.assertEqual(self.verdict(1000, 149, 0), "between")
        self.assertEqual(self.verdict(7, 1, 0), "between")    # 14.3%

    def test_shares_are_exact_not_rounded(self):
        self.assertEqual(self.verdict(3, 0, 0), "stop")
        self.assertEqual(self.verdict(10**6, 50_001, 0), "between")   # 5.0001%
        self.assertEqual(self.verdict(10**6, 149_999, 0), "between")  # 14.9999%
        self.assertEqual(Counts(3, 1, 2).broken_share + Counts(3, 1, 2).unfit_share, 1)

    def test_a_system_that_lists_nothing_has_shares_of_zero(self):
        nothing = Counts(0, 0, 0)
        self.assertEqual((nothing.broken_share, nothing.unfit_share), (0, 0))
        self.assertEqual(score.first_verdict(nothing), "stop")


class PooledRule(unittest.TestCase):
    """After a between: go only if pooled 15% or more broken, or 20% or more unfit; else stop."""

    def verdict(self, listed: int, broken: int, unfit: int) -> str:
        return score.pooled_verdict(Counts(listed, broken, unfit))

    def test_edges(self):
        self.assertEqual(self.verdict(100, 15, 0), "go")
        self.assertEqual(self.verdict(100, 14, 19), "stop")
        self.assertEqual(self.verdict(100, 14, 20), "go")
        self.assertEqual(self.verdict(20, 0, 4), "go")       # exactly 20% unfit
        self.assertEqual(self.verdict(1000, 149, 199), "stop")
        self.assertEqual(self.verdict(100, 6, 11), "stop")   # what was between ends as stop
        self.assertEqual(self.verdict(100, 5, 10), "stop")

    def test_a_clear_first_verdict_needs_no_reserve_round(self):
        self.assertEqual(score.rival_verdict(Counts(100, 5, 10), None),
                         {"first": "stop", "final": "stop", "pooled": None})
        self.assertEqual(score.rival_verdict(Counts(100, 15, 0), None)["final"], "go")
        # reserve rows, if there are any, change nothing then
        self.assertEqual(score.rival_verdict(Counts(100, 5, 10), Counts(50, 50, 50))["final"], "stop")

    def test_between_waits_for_the_reserve_round(self):
        verdict = score.rival_verdict(Counts(100, 10, 0), None)
        self.assertEqual((verdict["first"], verdict["final"], verdict["pooled"]),
                         ("between", None, None))

    def test_between_pools_all_18_queries(self):
        verdict = score.rival_verdict(Counts(100, 10, 0), Counts(50, 13, 0))
        self.assertEqual(verdict["pooled"], Counts(150, 23, 0))   # 15.3%
        self.assertEqual(verdict["final"], "go")
        verdict = score.rival_verdict(Counts(100, 10, 0), Counts(50, 12, 0))  # 14.7%
        self.assertEqual(verdict["final"], "stop")
        verdict = score.rival_verdict(Counts(100, 4, 12), Counts(50, 0, 18))  # unfit 30 of 150
        self.assertEqual(verdict["final"], "go")
        verdict = score.rival_verdict(Counts(100, 4, 12), Counts(50, 0, 17))  # 19.3%
        self.assertEqual(verdict["final"], "stop")

    def test_pooling_adds_towns_it_does_not_average_shares(self):
        # 10% and 30% average to 20%, but 13 of 110 towns is 11.8%
        verdict = score.rival_verdict(Counts(100, 10, 0), Counts(10, 3, 0))
        self.assertEqual(verdict["pooled"], Counts(110, 13, 0))
        self.assertEqual(verdict["final"], "stop")

    def test_an_empty_reserve_round_leaves_the_main_shares(self):
        self.assertEqual(score.rival_verdict(Counts(100, 14, 0), Counts())["final"], "stop")


class Combined(unittest.TestCase):
    def test_decision_table(self):
        table = {("stop", "stop"): "STOP", ("go", "stop"): "STOP",   # (A, B)
                 ("go", "go"): "GO", ("stop", "go"): "THIN"}
        for (a, b), decision in table.items():
            self.assertEqual(score.decide(a, b), decision, (a, b))

    def test_b_stop_decides_whatever_a_says(self):
        self.assertEqual(score.decide(None, "stop"), "STOP")

    def test_pending_while_a_needed_verdict_is_missing(self):
        self.assertEqual(score.decide("go", None), "PENDING")
        self.assertEqual(score.decide("stop", None), "PENDING")
        self.assertEqual(score.decide(None, "go"), "PENDING")

    def test_without_the_app_test_a_alone_decides(self):
        self.assertEqual(score.decide("stop", None, app_test_ran=False), "STOP")
        self.assertEqual(score.decide("go", None, app_test_ran=False), "GO")
        self.assertEqual(score.decide(None, None, app_test_ran=False), "PENDING")

    def test_rival_b_is_the_better_app(self):
        pick = score.better_app
        self.assertEqual(pick({"app_gemini": Counts(100, 8, 0), "app_chatgpt": Counts(100, 6, 50)}),
                         "app_chatgpt")
        self.assertEqual(pick({"app_gemini": Counts(50, 3, 4), "app_chatgpt": Counts(100, 6, 9)}),
                         "app_gemini")    # same share broken, 8% unfit beats 9%
        self.assertEqual(pick({"app_chatgpt": Counts(100, 6, 9), "app_gemini": Counts(50, 3, 4)}),
                         "app_gemini")
        self.assertEqual(pick({"app_gemini": Counts(10, 1, 1), "app_chatgpt": Counts(20, 2, 2)}),
                         "app_gemini")    # a full tie: the first one
        self.assertEqual(pick({"app_chatgpt": Counts(10, 9, 9)}), "app_chatgpt")
        self.assertIsNone(pick({}))


QUERIES = {
    "queries": [
        {"id": "q01", "question": "Castle towns near Kraków?",
         "limits": [{"type": "place"}, {"type": "no_car"}, {"type": "train_time"}]},
        {"id": "q02", "question": "Direct trains from Kraków?",
         "limits": [{"type": "place"}, {"type": "direct_train"}, {"type": "train_time"}]},
    ],
    "reserve": [
        {"id": "r01", "question": "Ski lifts near Kraków?",
         "limits": [{"type": "place"}, {"type": "train_time"}]},
    ],
}


class SheetCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.queries_path = self.dir / "queries.json"
        self.queries_path.write_text(json.dumps(QUERIES), encoding="utf-8")
        self.answers_dir = self.dir / "answers"
        self.sheet = self.dir / "check-sheet.csv"

    def answers(self, system: str, **towns_by_query) -> None:
        self.answers_dir.mkdir(exist_ok=True)
        data = {"system": system, "answers": {
            query: {"query": query, "complete": True, "towns": towns}
            for query, towns in towns_by_query.items()}}
        (self.answers_dir / f"{system}.json").write_text(json.dumps(data), encoding="utf-8")

    def main(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = score.main([*args, "--queries", str(self.queries_path),
                               "--answers-dir", str(self.answers_dir), "--sheet", str(self.sheet)])
        return code, out.getvalue(), err.getvalue()

    def rows(self) -> list[dict]:
        return score.load_sheet(self.sheet)

    def decide_all(self, breaks=(), unfit=(), duplicates=()) -> None:
        """Fill in every row: pass and yes, except the (system, query, town) keys given."""
        rows = self.rows()
        for row in rows:
            key = (row["system"], row["query"], row["listed_as"])
            if key in duplicates:
                row["counted"] = "duplicate"
                continue
            for limit in score.LIMIT_TYPES:
                if row[limit] != "n/a":
                    row[limit], row[f"{limit}_source"] = "pass", "GTFS"
            if key in breaks:
                row["train_time"], row["train_time_value"] = "break", "171 min"
            row["fit"], row["fit_source"] = ("no" if key in unfit else "yes"), "OSM"
        score.save_sheet(self.sheet, rows)


class Sheet(SheetCase):
    def test_init_makes_one_row_per_listed_town(self):
        self.answers("maps_loop", q01=["Tarnów", "Bochnia", "tarnow"], q02=[])
        self.answers("app_gemini", q01=["Tarnów"], q02=["Wieliczka"])
        self.answers("no_tools", q01=["Olkusz"])          # designed, not run: not read
        code, out, _ = self.main("init-sheet")
        self.assertEqual(code, 0)
        self.assertIn("4 rows added, 4 in total", out)
        rows = self.rows()
        self.assertEqual([(r["system"], r["query"], r["listed_as"]) for r in rows],
                         [("maps_loop", "q01", "Tarnów"), ("maps_loop", "q01", "Bochnia"),
                          ("app_gemini", "q01", "Tarnów"), ("app_gemini", "q02", "Wieliczka")])
        first, second = rows[2], rows[3]
        self.assertEqual((first["set"], first["town"], first["counted"]), ("main", "Tarnów", "yes"))
        self.assertEqual((first["place"], first["no_car"], first["train_time"], first["fit"]),
                         ("unknown",) * 4)
        self.assertEqual((first["direct_train"], first["region"], first["population"]),
                         ("n/a",) * 3)
        self.assertEqual((second["direct_train"], second["no_car"]), ("unknown", "n/a"))

    def test_init_again_keeps_the_decisions_and_adds_only_new_rows(self):
        self.answers("maps_loop", q01=["Tarnów"], q02=[])
        self.main("init-sheet")
        self.decide_all()
        self.answers("maps_loop", q01=["Tarnów"], q02=[], r01=["Zakopane"])
        code, out, _ = self.main("init-sheet")
        self.assertIn("1 rows added, 2 in total", out)
        rows = self.rows()
        self.assertEqual((rows[0]["train_time"], rows[0]["fit"]), ("pass", "yes"))
        self.assertEqual((rows[1]["set"], rows[1]["fit"]), ("reserve", "unknown"))

    def test_score_refuses_while_a_row_is_unknown(self):
        self.answers("maps_loop", q01=["Tarnów", "Bochnia"], q02=[])
        self.main("init-sheet")
        code, out, err = self.main("score")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("NOT SCORED", err)
        self.assertIn("undecided rows: maps_loop 2", err)
        self.assertIn("place is unknown", err)

    def test_score_refuses_a_decision_without_a_source(self):
        self.answers("maps_loop", q01=["Tarnów"], q02=[])
        self.main("init-sheet")
        self.decide_all()
        rows = self.rows()
        rows[0]["fit_source"] = ""
        rows[0]["no_car_source"] = ""
        score.save_sheet(self.sheet, rows)
        code, _, err = self.main("score")
        self.assertEqual(code, 2)
        self.assertIn("no_car has no source; fit has no source", err)

    def test_score_refuses_rows_that_do_not_match_the_answers(self):
        self.answers("maps_loop", q01=["Tarnów", "Bochnia"], q02=[])
        self.main("init-sheet")
        self.decide_all()
        rows = self.rows()
        score.save_sheet(self.sheet, rows[:1])            # a row was dropped
        code, _, err = self.main("score")
        self.assertEqual(code, 2)
        self.assertIn("listed but not in the sheet: maps_loop q01 bochnia", err)
        extra = dict(rows[0], listed_as="Olkusz", town="Olkusz")
        score.save_sheet(self.sheet, rows + [extra])      # a row was made up
        code, _, err = self.main("score")
        self.assertIn("in the sheet but not in the answers: maps_loop q01 olkusz", err)

    def test_a_limit_the_query_lacks_must_stay_not_applicable(self):
        self.answers("maps_loop", q01=["Tarnów"], q02=[])
        self.main("init-sheet")
        self.decide_all()
        rows = self.rows()
        rows[0]["population"], rows[0]["population_source"] = "break", "Wikidata"
        score.save_sheet(self.sheet, rows)
        code, _, err = self.main("score")
        self.assertEqual(code, 2)
        self.assertIn("population must be n/a", err)

    def test_a_place_that_does_not_exist_breaks_a_limit_and_needs_nothing_else(self):
        self.answers("maps_loop", q01=["Tarnów", "Zamkowo Dolne"], q02=[])
        self.answers("app_gemini", q01=["Tarnów"], q02=[])
        self.main("init-sheet")
        self.decide_all()
        rows = self.rows()
        ghost = next(r for r in rows if r["listed_as"] == "Zamkowo Dolne")
        ghost.update(place="break", place_source="OSM: no such place", no_car="n/a",
                     train_time="n/a", fit="n/a", no_car_source="", train_time_source="",
                     fit_source="")
        score.save_sheet(self.sheet, rows)
        code, out, err = self.main("score")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("| `maps_loop` | 2 of 2 | 2 | 1 (50.0%) | 0 (0.0%) | go |", out)

    def test_two_names_for_one_town_count_once(self):
        self.answers("maps_loop", q01=["Wieliczka", "Wieliczka Salt Mine", "Bochnia"], q02=[])
        self.answers("app_gemini", q01=["Bochnia"], q02=[])
        self.main("init-sheet")
        self.decide_all()
        rows = self.rows()
        mine = next(r for r in rows if r["listed_as"] == "Wieliczka Salt Mine")
        mine["town"] = "Wieliczka"                        # a sight is mapped to its town
        score.save_sheet(self.sheet, rows)
        code, _, err = self.main("score")
        self.assertEqual(code, 2)
        self.assertIn("a place listed twice counts once", err)
        mine["counted"] = "duplicate"
        score.save_sheet(self.sheet, rows)
        code, out, _ = self.main("score")
        self.assertEqual(code, 0)
        self.assertIn("4 rows, 1 duplicates not counted", out)
        self.assertIn("| `maps_loop` | 2 of 2 | 2 | 0 (0.0%) | 0 (0.0%) | stop |", out)


class EndToEnd(SheetCase):
    def test_go(self):
        self.answers("maps_loop", q01=["A", "B", "C"], q02=["D", "E"])
        self.answers("maps", q01=["A", "B", "C", "X"], q02=["D", "E"])
        self.answers("app_gemini", q01=["A", "B"], q02=["D"])
        self.answers("app_chatgpt", q01=["A", "B"], q02=["D", "E"])
        self.main("init-sheet")
        self.decide_all(breaks={("maps_loop", "q01", "A"), ("maps", "q01", "X"),
                                ("app_gemini", "q01", "A"), ("app_chatgpt", "q01", "A")},
                        unfit={("maps_loop", "q02", "E")})
        code, out, err = self.main("score")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("| `maps_loop` | 2 of 2 | 5 | 1 (20.0%) | 1 (20.0%) | go |", out)
        self.assertIn("| `maps` | 2 of 2 | 6 | 1 (16.7%) | 0 (0.0%) | go |", out)
        self.assertIn("Rival A (API): `maps_loop`: 5 towns, 1 break a limit (20.0%), "
                      "1 unfit (20.0%) -> go", out)
        self.assertIn("Rival B (chat app): `app_chatgpt`: 4 towns, 1 break a limit (25.0%)", out)
        self.assertIn("DECISION: GO", out)
        self.assertNotIn("Deviation", out)

    def test_thin_and_stop(self):
        self.answers("maps_loop", q01=["A", "B"], q02=["D"])
        self.answers("app_gemini", q01=["A", "B"], q02=["D"])
        self.answers("app_chatgpt", q01=["A"], q02=["D"])
        self.main("init-sheet")
        self.decide_all(breaks={("app_gemini", "q01", "A"), ("app_chatgpt", "q01", "A")})
        code, out, _ = self.main("score")
        self.assertIn("Rival B (chat app): `app_gemini`", out)   # 33% beats 50%
        self.assertIn("DECISION: THIN", out)
        self.decide_all()
        code, out, _ = self.main("score")
        self.assertIn("DECISION: STOP", out)

    def test_between_waits_for_the_reserve_round_then_pools(self):
        towns = [f"T{n}" for n in range(10)]
        self.answers("maps_loop", q01=towns, q02=[])
        self.answers("app_gemini", q01=towns, q02=[])
        self.main("init-sheet")
        self.decide_all(breaks={("maps_loop", "q01", "T0"), ("app_gemini", "q01", "T0")})
        code, out, _ = self.main("score")
        self.assertEqual(code, 0)
        self.assertIn("| `app_gemini` | 2 of 2 | 10 | 1 (10.0%) | 0 (0.0%) | between |", out)
        self.assertIn("reserve round needed (0 reserve queries answered so far)", out)
        self.assertIn("DECISION: PENDING", out)
        self.assertIn("Note: `maps_loop` listed no towns for q02.", out)
        # rival A has no reserve questions: its between is settled on its own questions
        self.assertIn("Rival A (API): `maps_loop`: 10 towns, 1 break a limit (10.0%), 0 unfit "
                      "(0.0%) -> between; settled on its own 2 questions -> stop", out)

        self.answers("app_gemini", q01=towns, q02=[], r01=["R1", "R2"])
        self.main("init-sheet")
        self.decide_all(breaks={("maps_loop", "q01", "T0"), ("app_gemini", "q01", "T0"),
                                ("app_gemini", "r01", "R1")})
        code, out, _ = self.main("score")
        self.assertIn("with the reserve round: 12 towns, 2 break a limit (16.7%), 0 unfit "
                      "(0.0%) -> go", out)
        self.assertIn("DECISION: THIN", out)

    def test_rival_a_counts_only_its_own_fixed_questions(self):
        data = dict(QUERIES, api_queries=["q02"])
        self.queries_path.write_text(json.dumps(data), encoding="utf-8")
        self.answers("maps_loop", q02=["A", "B", "C", "D", "E"], r01=["X"])
        self.answers("app_gemini", q01=["A"], q02=["B"])
        self.main("init-sheet")
        self.decide_all(unfit={("maps_loop", "q02", "A")})
        code, out, err = self.main("score")
        self.assertEqual((code, err), (0, ""))
        # 1 of 5 unfit is 20%: between, settled on its own question by the pooled rule: go
        self.assertIn("| `maps_loop` | 1 of 1 | 5 | 0 (0.0%) | 1 (20.0%) | between |", out)
        self.assertIn("settled on its own 1 questions -> go", out)
        self.assertIn("Deviation: maps_loop: answers outside its own questions (r01) are not "
                      "counted", out)
        self.assertIn("DECISION: STOP", out)                      # B says stop

    def test_a_missing_fixed_question_is_a_deviation_and_a_failed_one_too(self):
        data = dict(QUERIES, api_queries=["q01", "q02"])
        self.queries_path.write_text(json.dumps(data), encoding="utf-8")
        self.answers("maps_loop", q01=["A"])                      # the spend stop came first
        self.main("init-sheet")
        self.decide_all()
        code, out, _ = self.main("score")
        self.assertIn("| `maps_loop` | 1 of 2 |", out)
        self.assertIn("Deviation: maps_loop: no answer for q02", out)
        loop = json.loads((self.answers_dir / "maps_loop.json").read_text(encoding="utf-8"))
        loop["answers"]["q02"] = {"query": "q02", "complete": True, "failed": True, "towns": []}
        (self.answers_dir / "maps_loop.json").write_text(json.dumps(loop), encoding="utf-8")
        code, out, _ = self.main("score")
        self.assertIn("Deviation: maps_loop: every try failed for q02", out)
        self.assertNotIn("listed no towns for q02", out)

    def test_without_the_app_test_rival_a_decides_and_it_is_a_deviation(self):
        self.answers("maps_loop", q01=["A", "B"], q02=["D"])
        self.answers("app_chatgpt", q01=["A"])              # blocked after one query
        self.main("init-sheet")
        self.decide_all(breaks={("maps_loop", "q01", "A")})
        code, out, _ = self.main("score")
        self.assertIn("Rival B (chat app): not available.", out)
        self.assertIn("DECISION: GO", out)
        self.assertIn("Deviation: app_gemini: not run on all 2 main queries", out)
        self.assertIn("Deviation: app_chatgpt: no answer for q02", out)
        self.assertIn("Deviation: the chat-app test was not run: rival A alone decides", out)

    def test_nothing_to_score(self):
        code, _, err = self.main("score")
        self.assertEqual(code, 2)
        self.assertIn("no answers and no check sheet yet", err)


class Cost(SheetCase):
    def round_(self, number: int, input_: int, output: int, thinking: int, cost: float,
               tool: str) -> dict:
        return {"round": number, "tools": [tool], "tool_calls": {tool: 2} if number > 1 else {},
                "tokens": {"input": input_, "output": output + thinking,
                           "of_which_thinking": thinking}, "cost_usd": cost}

    def test_tokens_and_dollars_per_question_and_round(self):
        self.answers_dir.mkdir()
        loop = {"system": "maps_loop", "answers": {
            "q02": {"query": "q02", "complete": True, "rounds": [
                self.round_(1, 800, 400, 9000, 0.1400, "google_maps"),
                self.round_(2, 3000, 500, 7000, 0.1215, "google_search")]},
            "q01": {"query": "q01", "complete": True, "rounds": [
                self.round_(1, 900, 300, 5000, 0.0822, "google_maps")]},
            "r01": {"query": "r01", "complete": False, "rounds": [
                self.round_(1, 10, 10, 10, 0.0010, "google_maps")]}}}
        (self.answers_dir / "maps_loop.json").write_text(json.dumps(loop), encoding="utf-8")
        code, out, _ = self.main("cost")
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(lines[0], "| Question | Round | Tools offered | Tool calls | Input tokens "
                                   "| Output tokens | Thinking tokens | US$ |")
        self.assertEqual(lines[2], "| q01 | 1 | google_maps | none | 900 | 300 | 5,000 | 0.0822 |")
        self.assertIn("| q02 | 2 | google_search | google_search 2 | 3,000 | 500 | 7,000 | 0.1215 |",
                      lines)
        self.assertIn("| **q02** | all 2 | | | 3,800 | 900 | 16,000 | **0.2615** |", lines)
        self.assertIn("| **r01** (not finished) | all 1 | | | 10 | 10 | 10 | **0.0010** |", lines)
        self.assertIn("Cost per question (a reported number, not a rule): mean $0.1719, "
                      "lowest $0.0822, highest $0.2615; 2 questions, $0.3437 in all.", out)

    def test_before_the_first_question(self):
        code, out, _ = self.main("cost")
        self.assertEqual(code, 0)
        self.assertIn("the first real question measures it", out)


class AppTemplate(SheetCase):
    def test_template_then_reserve(self):
        code, out, _ = self.main("app-template", "app_gemini")
        self.assertEqual(code, 0)
        path = self.answers_dir / "app_gemini.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((data["app"], data["plan"], data["model_shown"], data["date"]),
                         ("Gemini web app", "", "", ""))
        self.assertEqual(sorted(data["answers"]), ["q01", "q02"])
        first = data["answers"]["q01"]
        self.assertEqual(first["prompt"],
                         "Castle towns near Kraków? List up to 10 towns, only towns that fit.")
        self.assertEqual(first["raw_file"], "data/gate1/raw/apps/gemini/q01.txt")
        self.assertEqual((first["towns"], first["complete"]), ([], False))
        # an unfilled template is not an answer
        self.assertEqual(score.load_answers(self.answers_dir), {"app_gemini": {}})

        data["answers"]["q01"].update(towns=["Tarnów"], complete=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        self.main("app-template", "app_gemini", "--reserve")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(sorted(data["answers"]), ["q01", "q02", "r01"])
        self.assertEqual(data["answers"]["q01"]["towns"], ["Tarnów"])   # kept

    def test_the_app_must_be_named(self):
        code, _, err = self.main("app-template")
        self.assertEqual(code, 2)


class RealQueries(unittest.TestCase):
    """queries.json itself: the set is complete and every decision has a named source."""

    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(score.QUERIES_PATH.read_text(encoding="utf-8"))
        cls.all = cls.data["queries"] + cls.data["reserve"]

    def test_twelve_main_and_six_reserve_with_their_own_ids(self):
        self.assertEqual([q["id"] for q in self.data["queries"]],
                         [f"q{n:02d}" for n in range(1, 13)])
        self.assertEqual([q["id"] for q in self.data["reserve"]],
                         [f"r{n:02d}" for n in range(1, 7)])
        self.assertEqual(len({q["question"] for q in self.all}), 18)

    def test_every_limit_and_fit_fact_names_a_source_that_is_not_a_model(self):
        for query in self.all:
            types = [limit["type"] for limit in query["limits"]]
            self.assertEqual(len(types), len(set(types)), query["id"])
            self.assertTrue(set(types) <= set(score.LIMIT_TYPES), query["id"])
            self.assertIn("place", types)
            self.assertIn("train_time", types)
            for part in query["limits"] + [query["fit"]]:
                source = part.get("source", "")
                self.assertRegex(source, "GTFS|OpenStreetMap|Wikidata", query["id"])
            for field in ("what", "decided_by", "where"):
                self.assertTrue(query["fit"].get(field), query["id"])

    def test_the_fit_check_covers_every_kind_of_place_the_question_names(self):
        for query in self.all:
            fit = query["fit"]
            if "palace" in query["question"]:
                self.assertIn("palace", fit["what"], query["id"])
                for tag in ("castle_type=palace", "historic=palace", "building=palace"):
                    self.assertIn(tag, fit["decided_by"], query["id"])
            if "manor house does not" in fit["what"]:
                self.assertIn("castle_type is not manor", fit["decided_by"], query["id"])

    def test_questions_are_typed_like_a_person_and_end_the_same_way(self):
        closing = self.data["closing_sentence"]
        self.assertIn("Saturday 5 December 2026", closing)
        self.assertEqual(self.data["test_date"], "2026-12-05")
        for query in self.all:
            question = query["question"]
            self.assertTrue(question.endswith(closing), query["id"])
            self.assertTrue(question.startswith(f"I'm in {query['start_city']}"), query["id"])
            self.assertNotRegex(question, r"\bkm\b|kilomet|TOWNS", query["id"])
            types = {limit["type"] for limit in query["limits"]}
            self.assertEqual("direct_train" in types, "direct train" in question, query["id"])
            self.assertEqual("no_car" in types, " car" in question, query["id"])
            self.assertEqual("population" in types, "residents" in question, query["id"])
            self.assertEqual("region" in types, "region" in question, query["id"])

    def test_time_limits_pass_up_to_ten_minutes_over(self):
        for query in self.all:
            limit = next(l for l in query["limits"] if l["type"] == "train_time")
            self.assertIn(limit["max_minutes"], (90, 120, 180), query["id"])
            self.assertEqual(limit["passes_up_to_minutes"], limit["max_minutes"] + 10)
            types = {l["type"] for l in query["limits"]}
            self.assertEqual(limit["direct_only"], "direct_train" in types, query["id"])
            self.assertEqual(limit["station_within_km"], 2.0 if "no_car" in types else 5.0)

    def test_rival_a_has_five_fixed_questions_one_per_start_city(self):
        fixed = self.data["api_queries"]
        self.assertEqual(fixed, ["q01", "q04", "q07", "q09", "q11"])
        by_id = {q["id"]: q for q in self.data["queries"]}
        self.assertEqual([by_id[q]["start_city"] for q in fixed],
                         ["Kraków", "Wrocław", "Poznań", "Gdańsk", "Katowice"])
        self.assertEqual(score.load_queries(score.QUERIES_PATH)["api"], fixed)

    def test_spread_of_start_cities(self):
        stations = {"Kraków": "Kraków Główny", "Wrocław": "Wrocław Główny",
                    "Poznań": "Poznań Główny", "Gdańsk": "Gdańsk Główny", "Katowice": "Katowice"}
        for query in self.all:
            self.assertEqual(query["start_station"], stations[query["start_city"]], query["id"])
        self.assertGreaterEqual(len({q["start_city"] for q in self.data["queries"]}), 4)


if __name__ == "__main__":
    unittest.main()
