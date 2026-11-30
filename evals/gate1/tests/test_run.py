"""The parts of run.py that need no network: prompts, parsing, ledger, cap, loop."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.gate1 import run

KEY = "test-key-0123456789-never-shown"
QUESTION = "I'm in Prague. Which towns with a castle can I reach within 1 hour by train?"


def towns_text(*towns: str) -> str:
    lines = [f"- {town}: fits." for town in towns] + ["", "TOWNS:"]
    lines += [f"{number}. {town}" for number, town in enumerate(towns, 1)]
    return "\n".join(lines + ["END"])


def answer(text: str, interaction_id: str = "int-1", status: str = "completed",
           usage: dict | None = None, steps: list | None = None) -> dict:
    """What call_api returns for a good response."""
    if usage is None:
        usage = {"total_input_tokens": 1000, "total_output_tokens": 200,
                 "total_thought_tokens": 800, "total_tokens": 2000}
    output = {"type": "model_output", "content": [{"type": "text", "text": text}]}
    return {"http_status": 200, "error": None, "seconds": 0.1,
            "json": {"id": interaction_id, "status": status, "usage": usage,
                     "steps": (steps or []) + [output]}}


def failure(http_status: int | None, code: str = "api_error") -> dict:
    payload = None if http_status is None else {"error": {"code": code, "message": "no"}}
    return {"http_status": http_status, "json": payload, "seconds": 0.1,
            "error": "network error: URLError" if http_status is None else None}


class FakeApi:
    def __init__(self, *results: dict):
        self.results = list(results)
        self.bodies: list[dict] = []
        self.keys: list[str] = []

    def __call__(self, body: dict, key: str) -> dict:
        self.bodies.append(body)
        self.keys.append(key)
        return self.results.pop(0)


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.lines: list[str] = []
        self.sleeps: list[float] = []

    def runner(self, *results: dict, max_usd: float = 4.5, free_queries: int = 5000):
        self.api = FakeApi(*results)
        self.ledger = run.Ledger(self.dir / "ledger.jsonl")
        return run.Runner(KEY, self.ledger, self.dir / "raw", max_usd, 0.10, free_queries,
                          api=self.api, sleep=self.sleeps.append, out=self.lines.append)


class Prompts(unittest.TestCase):
    def test_app_prompt_is_the_question_and_the_common_request(self):
        self.assertEqual(run.build_app_prompt(f"  {QUESTION} \n"),
                         QUESTION + " List up to 10 towns, only towns that fit.")
        self.assertNotIn("TOWNS", run.build_app_prompt(QUESTION))

    def test_api_prompt_is_the_app_prompt_plus_the_format_request(self):
        prompt = run.build_prompt(QUESTION)
        head, _, tail = prompt.partition("\n\n")
        self.assertEqual(head, run.build_app_prompt(QUESTION))
        self.assertEqual(tail, run.FORMAT_REQUEST)
        self.assertIn("TOWNS:\n1. <name of the town>", prompt)
        self.assertTrue(prompt.rstrip().endswith("a station or a district."))

    def test_follow_up_prompt_is_fixed_and_names_no_query(self):
        self.assertIn("Check every town on your list against each limit in my request, "
                      "using your tools.", run.FOLLOW_UP_PROMPT)
        self.assertIn("at most 10 towns", run.FOLLOW_UP_PROMPT)
        self.assertNotIn("{", run.FOLLOW_UP_PROMPT)


class Bodies(unittest.TestCase):
    def test_only_the_tools_differ(self):
        bodies = {system: run.build_body(system, "hello") for system in run.RUNNABLE}
        self.assertNotIn("tools", bodies["no_tools"])
        self.assertEqual(bodies["search"]["tools"], [{"type": "google_search"}])
        self.assertEqual(bodies["maps_loop"]["tools"], [{"type": "google_maps"}])
        for body in bodies.values():
            self.assertEqual(body["model"], "gemini-4-neon")
            self.assertEqual(body["input"], "hello")
            self.assertEqual(body["generation_config"], {"thinking_level": "high"})
            self.assertNotIn("previous_interaction_id", body)
            self.assertNotIn("store", body)

    def test_a_check_round_points_at_the_round_before(self):
        body = run.build_body("maps_loop", run.FOLLOW_UP_PROMPT, "int-7", round_number=2)
        self.assertEqual(body["previous_interaction_id"], "int-7")
        # Google refuses Maps and Search in one request: the check rounds use Search only
        self.assertEqual(body["tools"], [{"type": "google_search"}])
        self.assertEqual(run.build_body("search", "x", round_number=2)["tools"],
                         [{"type": "google_search"}])

    def test_no_request_offers_maps_and_search_together(self):
        for system in run.RUNNABLE:
            for number in (1, 2, 3):
                types = [tool["type"] for tool in run.tools_for(system, number)]
                self.assertFalse({"google_maps", "google_search"} <= set(types), (system, number))

    def test_tools_are_copies(self):
        run.build_body("search", "x")["tools"][0]["type"] = "changed"
        self.assertEqual(run.TOOLS["search"], [{"type": "google_search"}])


class Parsing(unittest.TestCase):
    def towns(self, text: str) -> list[str]:
        parsed = run.parse_towns(text)
        self.assertEqual(parsed["parse"], "ok")
        return parsed["towns"]

    def test_plain_block(self):
        self.assertEqual(self.towns(towns_text("Kutná Hora", "Karlštejn")),
                         ["Kutná Hora", "Karlštejn"])

    def test_numbering_bullets_and_bold(self):
        text = "Intro\n\n**TOWNS:**\n1) **Kolín**\n- Beroun\n* `Tábor`\n(4) Plzeň\n**END**"
        self.assertEqual(self.towns(text), ["Kolín", "Beroun", "Tábor", "Plzeň"])

    def test_a_place_listed_twice_counts_once(self):
        parsed = run.parse_towns("TOWNS:\n1. Kraków\n2. Krakow\n3. KRAKÓW (Old Town)\n4. Łódź\nEND")
        self.assertEqual(parsed["towns"], ["Kraków", "Łódź"])
        self.assertEqual(len(parsed["listed"]), 4)

    def test_the_last_block_wins_and_text_after_end_is_ignored(self):
        text = "TOWNS:\n1. Draft\nEND\nOn reflection:\nTOWNS:\n1. Final\nEND\nHope this helps!"
        self.assertEqual(self.towns(text), ["Final"])

    def test_a_sentence_about_towns_is_not_a_block(self):
        text = "TOWNS:\n1. Kolín\nEND\n\nTowns further away were left out.\n- Towns: see above"
        self.assertEqual(self.towns(text), ["Kolín"])

    def test_towns_on_one_line(self):
        self.assertEqual(self.towns("TOWNS: Kolín, Beroun\nEND"), ["Kolín", "Beroun"])

    def test_missing_end_still_reads_the_list(self):
        self.assertEqual(self.towns("TOWNS:\n1. Kolín\n2. Beroun"), ["Kolín", "Beroun"])

    def test_empty_list_is_ok_with_no_towns(self):
        for text in ("No town fits.\n\nTOWNS:\nEND", "TOWNS:\n(none)\nEND", "TOWNS: none\nEND"):
            self.assertEqual(self.towns(text), [])

    def test_the_format_example_is_not_a_town(self):
        self.assertEqual(self.towns("TOWNS:\n1. <name of the town>\nEND"), [])

    def test_no_block(self):
        parsed = run.parse_towns("I would go to Kolín or Beroun.")
        self.assertEqual(parsed, {"parse": "no_block", "towns": [], "listed": []})

    def test_more_than_ten_are_all_kept(self):
        self.assertEqual(len(self.towns(towns_text(*[f"Town {n}" for n in range(12)]))), 12)

    def test_fold_name(self):
        self.assertEqual(run.fold_name("Zakopane (Tatra County)"), "zakopane")
        self.assertEqual(run.fold_name("ŁÓDŹ"), "lodz")
        self.assertEqual(run.fold_name("Kudowa-Zdrój"), run.fold_name("kudowa zdroj"))

    def test_same_towns_and_list_change(self):
        self.assertTrue(run.same_towns(["Kraków", "Łódź"], ["lodz", "Krakow"]))
        self.assertFalse(run.same_towns(["Kraków"], ["Kraków", "Łódź"]))
        self.assertEqual(run.list_change(["A", "B"], ["b", "C"]),
                         {"removed": ["A"], "added": ["C"]})


class Reading(unittest.TestCase):
    def test_extract_reads_text_sources_and_tool_queries(self):
        response = {
            "id": "int-9", "status": "completed", "usage": {"total_tokens": 5},
            "steps": [
                {"type": "thought", "summary": "..."},
                {"type": "google_search_call", "arguments": {"queries": ["a", "b"]}},
                {"type": "google_search_result", "result": []},
                {"type": "google_maps_call", "arguments": {"queries": ["castle near x"]}},
                {"type": "model_output", "content": [
                    {"type": "text", "text": "Part one.", "annotations": [
                        {"type": "url_citation", "url": "https://example.org/a", "title": "A"},
                        {"type": "url_citation", "url": "https://example.org/a", "title": "A"},
                        {"type": "place_citation", "place_id": "p1", "name": "Castle",
                         "url": "https://maps.example/p1"}]},
                    {"type": "text", "text": "Part two."}]},
            ],
        }
        found = run.extract(response)
        self.assertEqual(found["text"], "Part one.\nPart two.")
        self.assertEqual(found["web_sources"], [{"title": "A", "url": "https://example.org/a"}])
        self.assertEqual(found["maps_sources"],
                         [{"name": "Castle", "url": "https://maps.example/p1"}])
        self.assertEqual(found["tool_queries"],
                         {"google_search": ["a", "b"], "google_maps": ["castle near x"]})
        self.assertEqual(found["id"], "int-9")

    def test_extract_of_nothing(self):
        found = run.extract(None)
        self.assertEqual((found["text"], found["status"], found["usage"]), ("", None, {}))

    def test_classify(self):
        good = answer("x")
        self.assertEqual(run.classify(good, run.extract(good["json"])), "ok")
        for status in (400, 401, 402, 403, 404, 429):
            bad = failure(status)
            self.assertEqual(run.classify(bad, run.extract(bad["json"])), run.HARD_STOP)
        for status, outcome in ((500, "server_error"), (503, "server_error"),
                                (None, "network_error")):
            bad = failure(status)
            self.assertEqual(run.classify(bad, run.extract(bad["json"])), outcome)
        empty = answer("")
        self.assertEqual(run.classify(empty, run.extract(empty["json"])), "empty_answer")
        partial = answer("x", status="incomplete")
        self.assertEqual(run.classify(partial, run.extract(partial["json"])), "not_completed")


FIXTURE = Path(__file__).parent / "fixtures" / "maps_then_search.json"
MAPS_FIXTURE = Path(__file__).parent / "fixtures" / "maps_only.json"


class LiveShapes(RunnerCase):
    """A sanitized copy of a real two-round conversation: Maps offered, then Search."""

    @classmethod
    def setUpClass(cls):
        cls.live = json.loads(FIXTURE.read_text(encoding="utf-8"))["rounds"]

    def response(self, number: int) -> dict:
        return {"http_status": 200, "error": None, "seconds": 1.0,
                "json": self.live[number - 1]["response"]}

    def test_our_requests_have_the_shape_google_accepted(self):
        first = run.build_body("maps_loop", "q")
        second = run.build_body("maps_loop", run.FOLLOW_UP_PROMPT, "int-probe-1", round_number=2)
        for ours, theirs in ((first, self.live[0]["request"]), (second, self.live[1]["request"])):
            self.assertEqual(set(ours), set(theirs))
            for name in ("model", "tools"):
                self.assertEqual(ours[name], theirs[name])
            self.assertEqual(ours.get("previous_interaction_id"),
                             theirs.get("previous_interaction_id"))
            self.assertEqual(ours["generation_config"], {"thinking_level": "high"})  # probe: low

    def test_a_round_where_maps_was_offered_but_not_called(self):
        found = run.extract(self.live[0]["response"])
        self.assertEqual((found["status"], found["tool_calls"], found["tool_queries"]),
                         ("completed", {}, {}))
        self.assertEqual(found["step_types"], ["thought", "model_output"])
        self.assertEqual(run.count_grounded_queries(found["usage"], {}, {})[0], {})
        self.assertEqual(run.parse_towns(found["text"])["towns"],
                         ["Roztoky", "Říčany", "Dobřichovice", "Karlštejn", "Lysá nad Labem",
                          "Kladno", "Kolín", "Benešov"])

    def test_a_search_round(self):
        found = run.extract(self.live[1]["response"])
        self.assertEqual(found["tool_calls"], {"google_search": 3})
        self.assertEqual(len(found["tool_queries"]["google_search"]), 11)
        self.assertEqual(run.count_grounded_queries(found["usage"], found["tool_queries"],
                                                    found["tool_calls"]),
                         ({"google_search": 11}, "usage.grounding_tool_count"))
        self.assertEqual([s["title"] for s in found["web_sources"]], ["chronotrains.com", "pid.cz"])
        self.assertEqual(found["maps_sources"], [])
        self.assertIn("Neratovice", run.parse_towns(found["text"])["towns"])

    def test_tokens_add_up_to_the_total_google_reports(self):
        for live in self.live:
            usage = live["response"]["usage"]
            tokens = run.count_tokens(usage)
            self.assertEqual(tokens["input"] + tokens["output"], usage["total_tokens"])
        tokens = run.count_tokens(self.live[0]["response"]["usage"])
        self.assertEqual(tokens, {"input": 797, "output": 2778, "of_which_thinking": 2417,
                                  "of_which_tool_use": 0, "cached": 0})
        self.assertAlmostEqual(run.price(tokens, 0, 0)["cost_usd"], 0.044061, places=6)

    def test_the_loop_on_the_live_shapes(self):
        runner = self.runner(self.response(1), self.response(2), self.response(2))
        entry = runner.run_loop("dry-01", QUESTION)
        self.assertEqual((entry["rounds_used"], entry["stop_reason"]),
                         (3, "same list as the round before"))
        self.assertEqual([r["tools"] for r in entry["rounds"]],
                         [["google_maps"], ["google_search"], ["google_search"]])
        self.assertEqual((entry["rounds"][1]["removed"], entry["rounds"][1]["added"]),
                         ([], ["Neratovice"]))
        self.assertEqual([b.get("previous_interaction_id") for b in self.api.bodies],
                         [None, "int-probe-1", "int-probe-2"])
        self.assertEqual(entry["rounds"][1]["grounded_queries"], {"google_search": 11})
        self.assertEqual(entry["rounds"][0]["tool_calls"], {})

    def test_a_live_maps_round(self):
        live = json.loads(MAPS_FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(live["request"]["tools"], [{"type": "google_maps"}])
        found = run.extract(live["response"])
        self.assertEqual(found["step_types"],
                         ["google_maps_call", "google_maps_result"] * 3 + ["thought", "model_output"])
        self.assertEqual(found["tool_calls"], {"google_maps": 3})
        self.assertEqual(len(found["tool_queries"]["google_maps"]), 3)
        self.assertEqual(found["maps_sources"],
                         [{"name": f"Café {i}", "url": f"https://maps.google.com/?cid=CITED{i}"}
                          for i in (1, 2, 3, 4)])
        self.assertEqual(found["web_sources"], [])
        self.assertEqual(run.count_grounded_queries(found["usage"], found["tool_queries"],
                                                    found["tool_calls"]),
                         ({"google_maps": 3}, "usage.grounding_tool_count"))
        usage = live["response"]["usage"]
        tokens = run.count_tokens(usage)
        self.assertEqual(tokens["input"] + tokens["output"], usage["total_tokens"])
        self.assertEqual(tokens, {"input": 693, "output": 1668, "of_which_thinking": 1422,
                                  "of_which_tool_use": 0, "cached": 0})
        self.assertAlmostEqual(run.price(tokens, 3, 0)["cost_usd"], 0.027099, places=6)

    def test_a_maps_call_with_one_query_string_is_counted(self):
        # Live Maps calls list `arguments.queries`; a call is counted whatever its arguments.
        found = run.extract({"steps": [
            {"type": "google_maps_call", "arguments": {"query": "castle in Kolín"}},
            {"type": "google_maps_call", "arguments": {}},
            {"type": "model_output", "content": [{"type": "text", "text": "x", "annotations": [
                {"type": "place_citation", "place_id": "p1", "name": "Kolín Castle",
                 "url": "https://maps.example/p1"}]}]}]})
        self.assertEqual(found["tool_calls"], {"google_maps": 2})
        self.assertEqual(found["tool_queries"], {"google_maps": ["castle in Kolín"]})
        self.assertEqual(run.count_grounded_queries({}, found["tool_queries"], found["tool_calls"]),
                         ({"google_maps": 2}, "queries listed in the steps"))
        self.assertEqual(found["maps_sources"],
                         [{"name": "Kolín Castle", "url": "https://maps.example/p1"}])


class Money(unittest.TestCase):
    def test_tokens_as_billed(self):
        tokens = run.count_tokens({"total_input_tokens": 1000, "total_output_tokens": 200,
                                   "total_thought_tokens": 800, "total_tool_use_tokens": 50,
                                   "total_cached_tokens": 10, "total_tokens": 2050})
        self.assertEqual(tokens, {"input": 1050, "output": 1000, "of_which_thinking": 800,
                                  "of_which_tool_use": 50, "cached": 10})
        self.assertEqual(run.count_tokens({})["input"], 0)

    def test_list_price(self):
        cost = run.price({"input": 1_000_000, "output": 1_000_000}, 0, 0)
        self.assertEqual(cost["cost_usd"], 18.0)
        cost = run.price({"input": 1050, "output": 1000}, 0, 0)
        self.assertAlmostEqual(cost["cost_usd"], 0.00315 + 0.015, places=6)

    def test_grounded_queries_are_free_up_to_the_allowance(self):
        tokens = {"input": 0, "output": 0}
        self.assertEqual(run.price(tokens, 3, 0)["cost_usd"], 0)
        self.assertEqual(run.price(tokens, 3, 0)["cost_without_free_queries_usd"], 0.042)
        self.assertEqual(run.price(tokens, 3, 4999)["cost_usd"], 0.028)  # 2 are over
        self.assertEqual(run.price(tokens, 3, 6000)["cost_usd"], 0.042)
        self.assertEqual(run.price(tokens, 3, 0, free_queries=0)["cost_usd"], 0.042)

    def test_grounded_query_count(self):
        usage = {"grounding_tool_count": [{"type": "google_search", "count": 2},
                                          {"type": "google_maps", "count": 1}]}
        counted, basis = run.count_grounded_queries(usage, {"google_search": ["a", "b", "c"]})
        self.assertEqual(counted, {"google_search": 3, "google_maps": 1})  # the larger number
        self.assertEqual(basis, "usage.grounding_tool_count")
        counted, basis = run.count_grounded_queries({}, {"google_search": ["a"]})
        self.assertEqual((counted, basis), ({"google_search": 1}, "queries listed in the steps"))


class LedgerAndCap(RunnerCase):
    def test_the_ledger_adds_up_and_survives_a_restart(self):
        runner = self.runner(answer(towns_text("Kolín")), answer(towns_text("Beroun")))
        runner.run_single("no_tools", "dry-01", QUESTION)
        runner.run_single("no_tools", "dry-02", QUESTION)
        each = (1000 * 3 + 1000 * 15) / 1_000_000
        self.assertAlmostEqual(self.ledger.total(), 2 * each, places=6)
        again = run.Ledger(self.dir / "ledger.jsonl")
        self.assertEqual(len(again.entries), 2)
        self.assertEqual(again.total(), self.ledger.total())
        self.assertTrue(any("spent so far: $0.0360 of $4.50" in line for line in self.lines))

    def test_no_call_starts_once_the_cap_is_reached(self):
        runner = self.runner(answer("x"), max_usd=1.0)
        self.ledger.append({"system": "no_tools", "query": "old", "round": 1, "cost_usd": 1.0})
        with self.assertRaisesRegex(run.Stop, "spend cap reached"):
            runner.run_single("no_tools", "dry-01", QUESTION)
        self.assertEqual(self.api.bodies, [])

    def test_no_call_starts_when_the_next_one_could_pass_the_cap(self):
        runner = self.runner(answer("x"), max_usd=1.0)
        self.ledger.append({"system": "no_tools", "query": "old", "round": 1, "cost_usd": 0.95})
        with self.assertRaisesRegex(run.Stop, "too close to the spend cap"):
            runner.run_single("no_tools", "dry-01", QUESTION)
        self.assertEqual(self.api.bodies, [])

    def test_the_margin_is_the_largest_call_so_far(self):
        runner = self.runner(answer("x"), max_usd=1.0)
        self.ledger.append({"system": "no_tools", "query": "old", "round": 1, "cost_usd": 0.6})
        with self.assertRaisesRegex(run.Stop, r"may cost up to \$0\.6000"):
            runner.run_single("no_tools", "dry-01", QUESTION)
        self.assertEqual(self.api.bodies, [])

    def test_the_cap_is_checked_before_every_round_of_the_loop(self):
        costly = {"total_input_tokens": 0, "total_output_tokens": 40_000}  # $0.60
        runner = self.runner(answer(towns_text("A"), "int-1", usage=costly),
                             answer(towns_text("B"), "int-2", usage=costly), max_usd=1.0)
        with self.assertRaisesRegex(run.Stop, "too close to the spend cap"):
            runner.run_loop("dry-01", QUESTION)
        self.assertEqual(len(self.api.bodies), 1)

    def test_free_grounded_queries_run_out_across_calls(self):
        steps = [{"type": "google_search_call", "arguments": {"queries": ["a", "b"]}}]
        nothing = {"total_input_tokens": 0, "total_output_tokens": 0}
        runner = self.runner(answer(towns_text("A"), usage=nothing, steps=steps),
                             answer(towns_text("B"), usage=nothing, steps=steps),
                             free_queries=3)
        runner.run_single("search", "dry-01", QUESTION)
        runner.run_single("search", "dry-02", QUESTION)
        self.assertEqual(self.ledger.total(), 0.014)  # 4 queries, 3 free
        self.assertEqual(self.ledger.total_without_free_queries(), 0.056)


class Failures(RunnerCase):
    def test_quota_error_is_a_hard_stop_with_no_retry(self):
        runner = self.runner(failure(429, "quota_exceeded"), answer("never used"))
        with self.assertRaisesRegex(run.Stop, "http 429, code quota_exceeded.*no retry"):
            runner.run_single("search", "dry-01", QUESTION)
        self.assertEqual(len(self.api.bodies), 1)
        self.assertEqual(self.sleeps, [])
        self.assertEqual(self.ledger.entries[0]["outcome"], run.HARD_STOP)
        self.assertEqual(self.ledger.total(), 0)

    def test_a_server_error_is_retried_and_booked_at_an_assumed_cost(self):
        runner = self.runner(failure(503), answer(towns_text("Kolín")))
        entry = runner.run_single("no_tools", "dry-01", QUESTION)
        self.assertEqual((entry["attempts"], entry["towns"]), (2, ["Kolín"]))
        self.assertEqual(len(self.sleeps), 1)
        first = self.ledger.entries[0]
        self.assertEqual((first["outcome"], first["cost_usd"]), ("server_error", 0.10))
        self.assertEqual(first["cost_basis"], "assumed: no usage came back")
        self.assertTrue((self.dir / "raw/no_tools/dry-01.round1.attempt1.json").exists())
        self.assertTrue((self.dir / "raw/no_tools/dry-01.round1.attempt2.json").exists())

    def test_an_empty_answer_is_retried(self):
        runner = self.runner(answer(""), answer("", status="incomplete"), answer("TOWNS:\nEND"))
        entry = runner.run_single("no_tools", "dry-01", QUESTION)
        self.assertEqual((entry["attempts"], entry["towns"], entry["parse"]), (3, [], "ok"))

    def test_three_failures_and_no_more(self):
        runner = self.runner(failure(None), failure(500), failure(503), answer("never used"))
        with self.assertRaisesRegex(run.RetriesUsedUp, "Not trying again"):
            runner.run_single("no_tools", "dry-01", QUESTION)
        self.assertEqual(len(self.api.bodies), 3)
        # A second start of the script does not try a fourth time either.
        with self.assertRaises(run.RetriesUsedUp):
            runner.run_single("no_tools", "dry-01", QUESTION)
        self.assertEqual(len(self.api.bodies), 3)

    def test_an_answer_without_a_block_is_kept_not_retried(self):
        runner = self.runner(answer("I would go to Kolín."), answer("never used"))
        entry = runner.run_single("no_tools", "dry-01", QUESTION)
        self.assertEqual((entry["parse"], entry["attempts"]), ("no_block", 1))


class Loop(RunnerCase):
    def test_stops_when_the_list_is_the_same_as_the_round_before(self):
        runner = self.runner(answer(towns_text("Kolín", "Beroun"), "int-1"),
                             answer(towns_text("Beroun", "KOLIN"), "int-2"),
                             answer("never used", "int-3"))
        saved: list[int] = []
        entry = runner.run_loop("dry-01", QUESTION, save=lambda e: saved.append(len(e["rounds"])))
        self.assertEqual(entry["rounds_used"], 2)
        self.assertEqual(entry["stop_reason"], "same list as the round before")
        self.assertEqual(entry["towns"], ["Beroun", "KOLIN"])
        self.assertTrue(entry["complete"])
        self.assertEqual(saved, [1])
        first, second = self.api.bodies
        self.assertEqual(first["input"], run.build_prompt(QUESTION))
        self.assertNotIn("previous_interaction_id", first)
        self.assertEqual(second["input"], run.FOLLOW_UP_PROMPT)
        self.assertEqual(second["previous_interaction_id"], "int-1")
        self.assertEqual(first["tools"], [{"type": "google_maps"}])
        self.assertEqual(second["tools"], [{"type": "google_search"}])
        self.assertEqual([r["tools"] for r in entry["rounds"]], [["google_maps"], ["google_search"]])
        self.assertEqual(entry["rounds"][1]["removed"], [])
        self.assertEqual(entry["rounds"][1]["added"], [])

    def test_stops_after_three_rounds(self):
        runner = self.runner(answer(towns_text("A", "B"), "int-1"),
                             answer(towns_text("A", "C"), "int-2"),
                             answer(towns_text("A", "D"), "int-3"),
                             answer("never used", "int-4"))
        entry = runner.run_loop("dry-01", QUESTION)
        self.assertEqual(entry["rounds_used"], 3)
        self.assertEqual(entry["stop_reason"], "3 rounds reached")
        self.assertEqual(entry["towns"], ["A", "D"])  # the final list is the one scored
        self.assertEqual(len(self.api.bodies), 3)
        self.assertEqual(self.api.bodies[2]["previous_interaction_id"], "int-2")
        self.assertEqual((entry["rounds"][1]["removed"], entry["rounds"][1]["added"]),
                         (["B"], ["C"]))
        self.assertEqual((entry["rounds"][2]["removed"], entry["rounds"][2]["added"]),
                         (["C"], ["D"]))
        self.assertAlmostEqual(entry["cost_usd"], 3 * 0.018, places=6)
        self.assertEqual(entry["tokens"]["input"], 3000)

    def test_a_round_that_cannot_be_read_counts_as_a_different_list(self):
        runner = self.runner(answer(towns_text("A"), "int-1"),
                             answer("All good, nothing to change.", "int-2"),
                             answer(towns_text("A"), "int-3"))
        entry = runner.run_loop("dry-01", QUESTION)
        self.assertEqual(entry["rounds_used"], 3)
        self.assertEqual(entry["towns"], ["A"])

    def test_two_empty_lists_in_a_row_are_the_same_list(self):
        runner = self.runner(answer("TOWNS:\nEND", "int-1"), answer("TOWNS:\nEND", "int-2"))
        entry = runner.run_loop("dry-01", QUESTION)
        self.assertEqual((entry["rounds_used"], entry["towns"]), (2, []))

    def test_a_check_round_that_keeps_failing_leaves_the_last_list(self):
        runner = self.runner(answer(towns_text("A", "B"), "int-1"),
                             failure(503), failure(503), failure(503))
        entry = runner.run_loop("dry-01", QUESTION)
        self.assertEqual(entry["stop_reason"], "round 2 failed")
        self.assertEqual((entry["rounds_used"], entry["towns"]), (1, ["A", "B"]))
        self.assertTrue(entry["complete"])

    def test_a_first_round_that_keeps_failing_stops_the_run(self):
        runner = self.runner(failure(503), failure(503), failure(503))
        with self.assertRaises(run.RetriesUsedUp):
            runner.run_loop("dry-01", QUESTION)

    def test_a_hard_stop_in_a_check_round_stops_the_run(self):
        runner = self.runner(answer(towns_text("A"), "int-1"), failure(429, "quota_exceeded"))
        with self.assertRaisesRegex(run.Stop, "Hard stop"):
            runner.run_loop("dry-01", QUESTION)

    def test_an_interrupted_conversation_goes_on_from_its_last_round(self):
        runner = self.runner(answer(towns_text("A"), "int-1"), failure(429, "quota_exceeded"))
        kept: dict = {}
        with self.assertRaises(run.Stop):
            runner.run_loop("dry-01", QUESTION, save=kept.update)
        self.assertEqual(len(kept["rounds"]), 1)
        self.api.results = [answer(towns_text("A"), "int-2")]
        entry = runner.run_loop("dry-01", QUESTION, kept)
        self.assertEqual(entry["rounds_used"], 2)
        self.assertEqual(self.api.bodies[-1]["previous_interaction_id"], "int-1")

    def test_maps_is_round_one_of_the_same_conversation(self):
        runner = self.runner(answer(towns_text("A", "B"), "int-1"),
                             answer(towns_text("A"), "int-2"),
                             answer(towns_text("A"), "int-3"))
        loop = runner.run_loop("dry-01", QUESTION)
        maps = run.maps_entry(loop)
        self.assertEqual(maps["towns"], ["A", "B"])
        self.assertEqual(loop["towns"], ["A"])
        self.assertEqual(maps["interaction_id"], "int-1")
        self.assertEqual((maps["query"], maps["complete"]), ("dry-01", True))
        self.assertEqual(len(self.api.bodies), 3)  # no extra call for `maps`


class Secrets(RunnerCase):
    def test_the_key_is_in_no_output_and_no_file(self):
        runner = self.runner(failure(503), answer(towns_text("A"), "int-1"),
                             answer(towns_text("A"), "int-2"))
        entry = runner.run_loop("dry-01", QUESTION)
        self.assertEqual(self.api.keys, [KEY] * 3)
        written = "".join(path.read_text(encoding="utf-8")
                          for path in self.dir.rglob("*") if path.is_file())
        self.assertTrue(written)
        for text in (written, "\n".join(self.lines), json.dumps(entry)):
            self.assertNotIn(KEY, text)

    def test_the_key_travels_in_a_header_only(self):
        seen = {}

        class Response:
            status = 200

            def read(self):
                return b'{"id": "int-1", "status": "completed"}'

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_urlopen(request, timeout=None):
            seen["url"] = request.full_url
            seen["headers"] = {name.lower(): value for name, value in request.header_items()}
            seen["body"] = request.data.decode("utf-8")
            return Response()

        with mock.patch.object(run.urllib.request, "urlopen", fake_urlopen):
            result = run.call_api(run.build_body("no_tools", "hello"), KEY)
        self.assertEqual(result["http_status"], 200)
        self.assertEqual(seen["url"], run.API_URL)
        self.assertNotIn(KEY, seen["url"])
        self.assertNotIn(KEY, seen["body"])
        self.assertEqual(seen["headers"]["x-goog-api-key"], KEY)
        self.assertEqual(seen["headers"]["api-revision"], run.API_REVISION)
        self.assertEqual(seen["headers"]["user-agent"], "python-urllib")
        self.assertFalse({"referer", "http-referer", "x-title"} & set(seen["headers"]))

    def test_read_key(self):
        env = self.dir / ".env"
        env.write_text(f"OTHER=1\nexport GEMINI_API_KEY='{KEY}'\n", encoding="utf-8")
        self.assertEqual(run.read_key(env), KEY)
        env.write_text("GEMINI_API_KEY=\n", encoding="utf-8")
        with self.assertRaisesRegex(run.Stop, "GEMINI_API_KEY is not set"):
            run.read_key(env)
        with self.assertRaisesRegex(run.Stop, "not found"):
            run.read_key(self.dir / "missing.env")


class CommandLine(RunnerCase):
    def run_main(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def patched(self, api):
        env = self.dir / ".env"
        env.write_text(f"GEMINI_API_KEY={KEY}\n", encoding="utf-8")
        queries = self.dir / "queries.json"
        queries.write_text(json.dumps({
            "api_queries": ["q02", "q01"],
            "queries": [{"id": "q01", "question": "Main question?"},
                        {"id": "q02", "question": "Second question?"}],
            "reserve": [{"id": "r01", "question": "Reserve question?"}]}), encoding="utf-8")
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        for name, value in (("DATA_DIR", self.dir / "data"), ("ANSWERS_DIR", self.dir / "answers"),
                            ("ENV_PATH", env), ("QUERIES_PATH", queries), ("call_api", api)):
            stack.enter_context(mock.patch.object(run, name, value))
        stack.enter_context(mock.patch.object(run.time, "sleep", lambda seconds: None))

    def test_dry_run_writes_under_data_only(self):
        api = FakeApi(answer(towns_text("A", "B"), "int-1"), answer(towns_text("A"), "int-2"),
                      answer(towns_text("A"), "int-3"))
        self.patched(api)
        code, out, err = self.run_main("--system", "maps_loop", "--dry-run", QUESTION)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("3 rounds (same list as the round before), 1 towns: A", out)
        self.assertFalse((self.dir / "answers").exists())
        loop = json.loads((self.dir / "data/dryrun/maps_loop.json").read_text(encoding="utf-8"))
        maps = json.loads((self.dir / "data/dryrun/maps.json").read_text(encoding="utf-8"))
        self.assertEqual(loop["answers"]["dry-01"]["towns"], ["A"])
        self.assertEqual(maps["answers"]["dry-01"]["towns"], ["A", "B"])
        self.assertNotIn(KEY, out)
        code, out, _ = self.run_main("--system", "maps_loop", "--dry-run", QUESTION)
        self.assertIn("already answered: one run per query, skipped", out)
        self.assertEqual(len(api.bodies), 3)
        code, out, _ = self.run_main("--report")
        self.assertIn("maps_loop", out)

    def test_real_queries_need_the_confirmation_flag(self):
        api = FakeApi()
        self.patched(api)
        code, _, err = self.run_main("--all")
        self.assertEqual(code, 3)
        self.assertIn("--confirm-preregistered", err)
        code, _, err = self.run_main("--query", "q99", "--confirm-preregistered")
        self.assertEqual(code, 3)
        self.assertIn("unknown or missing query ids", err)
        code, _, err = self.run_main("--system", "maps", "--all")
        self.assertIn("round 1 of `maps_loop`", err)
        self.assertEqual(api.bodies, [])

    def test_real_queries_need_a_pushed_unchanged_commit(self):
        api = FakeApi()
        self.patched(api)
        with mock.patch.object(run, "git", lambda *args: " M evals/gate1/queries.json"
                               if args[0] == "status" else ""):
            code, _, err = self.run_main("--all", "--confirm-preregistered")
        self.assertEqual(code, 3)
        self.assertIn("uncommitted changes", err)
        with mock.patch.object(run, "git", lambda *args: "abc123"
                               if args[0] == "rev-parse" else ""):
            code, _, err = self.run_main("--all", "--confirm-preregistered")
        self.assertEqual(code, 3)
        self.assertIn("not on the remote yet", err)
        self.assertEqual(api.bodies, [])

    def test_only_maps_loop_answers_real_questions_and_only_its_fixed_ones(self):
        api = FakeApi()
        self.patched(api)
        for system in ("no_tools", "search"):
            code, _, err = self.run_main("--system", system, "--all", "--confirm-preregistered")
            self.assertEqual(code, 3)
            self.assertIn(f"`{system}` is not run in gate 1 (budget)", err)
        code, _, err = self.run_main("--reserve", "--confirm-preregistered")
        self.assertIn("no API reserve questions", err)
        code, _, err = self.run_main("--query", "r01", "--confirm-preregistered")
        self.assertIn("rival A answers only q02, q01, in that order; not r01", err)
        self.assertEqual(api.bodies, [])

    def test_the_fixed_questions_run_in_their_order(self):
        api = FakeApi(answer(towns_text("A"), "int-1"), answer(towns_text("A"), "int-2"),
                      answer(towns_text("B"), "int-3"), answer(towns_text("B"), "int-4"))
        self.patched(api)
        with mock.patch.object(run, "check_preregistered", lambda: "abc123"):
            code, _, err = self.run_main("--query", "q01", "--confirm-preregistered")
            self.assertEqual(code, 3)
            self.assertIn("fixed order (q02, q01): q02 comes before q01", err)
            self.assertEqual(api.bodies, [])
            code, out, err = self.run_main("--all", "--confirm-preregistered")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(api.bodies[0]["input"].startswith("Second question?"))
        self.assertTrue(api.bodies[2]["input"].startswith("Main question?"))
        loop = json.loads((self.dir / "answers/maps_loop.json").read_text(encoding="utf-8"))
        self.assertEqual(list(loop["answers"]), ["q02", "q01"])
        self.assertEqual(loop["preregistration_commit"], "abc123")
        self.assertEqual(loop["tools"], {"round 1": [{"type": "google_maps"}],
                                         "check rounds": [{"type": "google_search"}]})
        maps = json.loads((self.dir / "answers/maps.json").read_text(encoding="utf-8"))
        self.assertEqual(maps["answers"]["q01"]["towns"], ["B"])
        self.assertEqual(maps["tools"], {"round 1": [{"type": "google_maps"}]})

    def test_a_question_that_fails_every_try_is_recorded_and_the_next_one_runs(self):
        api = FakeApi(failure(503), failure(503), failure(503),
                      answer(towns_text("B"), "int-1"), answer(towns_text("B"), "int-2"))
        self.patched(api)
        with mock.patch.object(run, "check_preregistered", lambda: "abc123"):
            code, out, err = self.run_main("--all", "--confirm-preregistered")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Recorded as failed (a deviation)", out)
        loop = json.loads((self.dir / "answers/maps_loop.json").read_text(encoding="utf-8"))
        failed = loop["answers"]["q02"]
        self.assertEqual((failed["complete"], failed["failed"], failed["towns"]), (True, True, []))
        self.assertEqual(loop["answers"]["q01"]["towns"], ["B"])
        maps = json.loads((self.dir / "answers/maps.json").read_text(encoding="utf-8"))
        self.assertTrue(maps["answers"]["q02"]["failed"])

    def test_print_app_prompts(self):
        self.patched(FakeApi())
        code, out, _ = self.run_main("--print-app-prompts")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(),
                         ["q01\tMain question? List up to 10 towns, only towns that fit.",
                          "q02\tSecond question? List up to 10 towns, only towns that fit."])
        code, out, _ = self.run_main("--print-app-prompts", "--reserve")
        self.assertTrue(out.startswith("r01\tReserve question? "))


if __name__ == "__main__":
    unittest.main()
