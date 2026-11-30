"""Providers and the `plain` system, with recorded-shape fake responses. No test calls a paid API:
every test here runs with the network switched off."""

from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from evals.gate1 import run as gate1
from evals.harness import cli, providers, tracing
from evals.harness.cost import Budget, BudgetExceeded, Prices
from evals.harness.providers import Completion, GoogleInteractions, HttpResult, OpenAIChat, ProviderError
from evals.harness.results import ANSWERS, RUN, TRACES
from evals.harness.systems import RunContext, SystemSpecError, make_system
from evals.harness.systems.plain import PlainSystem, town_claims
from evals.harness.tests.answers import shape_problems
from evals.harness.tests.test_cli import FIXTURE
from evals.harness.tracing import Tracer, read_spans

MODEL = "gemini-4-neon"
ANSWER_TEXT = """Here are towns with a castle within 2 hours:
- Wieliczka: the Salt Castle (Zamek Żupny), https://www.openstreetmap.org/way/148464920
- Niepołomice: a royal castle in the town centre.

TOWNS:
1. Wieliczka
2. Niepołomice
END"""


def interaction(text: str = ANSWER_TEXT, status: str = "completed") -> dict:
    """A Gemini Interactions response in the shape gate 1 saw live (2026-11-29)."""
    return {"id": "v1_fake", "status": status,
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": text}]}],
            "usage": {"total_input_tokens": 829, "total_output_tokens": 157, "total_thought_tokens": 900,
                      "total_cached_tokens": 0, "total_tool_use_tokens": 0}}


class FakeTransport:
    """Answers with the given results in turn and records every request."""

    def __init__(self, *results: HttpResult):
        self.results = list(results)
        self.requests: list[tuple[str, dict, dict]] = []

    def __call__(self, url, headers, body, timeout):
        self.requests.append((url, headers, body))
        return self.results.pop(0)


def ok(payload: dict) -> HttpResult:
    return HttpResult(200, payload, None, 1.5)


class NoNetwork(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(urllib.request, "urlopen", side_effect=AssertionError("network used in a test"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.prices = Prices.load()

    def budget(self, max_usd: float = 5.0) -> Budget:
        return Budget(max_usd, self.dir / "ledger.jsonl")


class Adapters(NoNetwork):
    def test_google_request_and_reading(self):
        transport = FakeTransport(ok(interaction()))
        found = GoogleInteractions("test-key", transport).send(MODEL, "hello", 1000, 60)
        url, headers, body = transport.requests[0]
        self.assertEqual(url, gate1.API_URL)
        self.assertEqual((headers["x-goog-api-key"], headers["Api-Revision"]), ("test-key", gate1.API_REVISION))
        self.assertEqual((body["model"], body["input"]), (MODEL, "hello"))
        self.assertEqual((found.input_tokens, found.output_tokens, found.reasoning_tokens), (829, 157, 900))
        self.assertTrue(found.text.startswith("Here are towns"))
        self.assertEqual(found.response_id, "v1_fake")

    def test_google_not_completed_is_retryable(self):
        with self.assertRaises(ProviderError) as caught:
            GoogleInteractions("k", FakeTransport(ok(interaction(status="in_progress")))).send(MODEL, "x", 10, 60)
        self.assertTrue(caught.exception.retryable)

    def test_openai_compatible(self):
        payload = {"id": "chatcmpl-1", "model": "small-2026",
                   "choices": [{"message": {"content": "TOWNS:\nEND"}, "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 100, "completion_tokens": 50,
                             "completion_tokens_details": {"reasoning_tokens": 20},
                             "prompt_tokens_details": {"cached_tokens": 30}}}
        transport = FakeTransport(ok(payload))
        found = OpenAIChat("test-key", transport, "https://example.com/v1/").send("small", "hi", 99, 60)
        url, headers, body = transport.requests[0]
        self.assertEqual(url, "https://example.com/v1/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer test-key")
        self.assertEqual(body["max_completion_tokens"], 99)
        self.assertEqual((found.input_tokens, found.output_tokens, found.reasoning_tokens, found.cached_tokens),
                         (100, 30, 20, 30))
        self.assertEqual(found.finish_reasons, ["stop"])

    def test_http_errors(self):
        for status, retryable in ((429, True), (503, True), (400, False), (403, False)):
            with self.subTest(status), self.assertRaises(ProviderError) as caught:
                providers.check_http(HttpResult(status, {"error": "x"}, None, 0.1))
            self.assertEqual(caught.exception.retryable, retryable)
        with self.assertRaises(ProviderError) as caught:
            providers.check_http(HttpResult(None, None, "network error: URLError", 0.1))
        self.assertTrue(caught.exception.retryable)

    def test_keys_come_from_the_environment_or_env_file(self):
        env = self.dir / ".env"
        env.write_text("OTHER=1\nGEMINI_API_KEY='from-file'\n", encoding="utf-8")
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": ""}):
            self.assertEqual(providers.read_key("GEMINI_API_KEY", env), "from-file")
            with self.assertRaisesRegex(ProviderError, "no OPENAI_API_KEY"):
                providers.read_key("OPENAI_API_KEY", env)


class Complete(NoNetwork):
    def call(self, transport, budget=None, backend="jsonl", capture="SPAN_ONLY"):
        tracer = Tracer(self.dir / "traces.jsonl", backend=backend)
        try:
            with tracer.span("eval.item"):
                return providers.complete(GoogleInteractions("k", transport), MODEL, "Castles near Kraków?",
                                          max_output_tokens=2000, budget=budget or self.budget(), prices=self.prices,
                                          tracer=tracer, capture=capture, sleep=lambda s: None, item_id="d01")
        finally:
            tracer.close()

    def test_cost_ledger_and_usage_call(self):
        budget = self.budget()
        completion, call, trace_id = self.call(FakeTransport(ok(interaction())), budget)
        expected = (829 * 3 + 157 * 15 + 900 * 15) / 1e6
        self.assertAlmostEqual(call["cost_usd"], expected)
        self.assertEqual((call["provider"], call["model"], call["seconds"]), ("google", MODEL, 1.5))
        self.assertAlmostEqual(budget.spent, expected)
        self.assertRegex(trace_id, r"^[0-9a-f]{32}$")

    def test_retries_then_succeeds(self):
        transport = FakeTransport(HttpResult(503, None, None, 0.1), ok(interaction()))
        self.call(transport)
        self.assertEqual(len(transport.requests), 2)
        chats = [s for s in read_spans(self.dir / "traces.jsonl") if s["name"].startswith("chat")]
        self.assertEqual([s["status"]["code"] for s in chats], ["ERROR", "UNSET"])

    def test_a_4xx_stops_at_once(self):
        transport = FakeTransport(HttpResult(400, {"error": {"message": "bad key"}}, None, 0.1))
        with self.assertRaisesRegex(ProviderError, "HTTP 400"):
            self.call(transport)
        self.assertEqual(len(transport.requests), 1)

    def test_a_call_that_could_pass_the_cap_is_never_sent(self):
        transport = FakeTransport(ok(interaction()))
        with self.assertRaises(BudgetExceeded):
            self.call(transport, budget=self.budget(max_usd=0.001))  # 2,000 output tokens could cost $0.03
        self.assertEqual(transport.requests, [])

    def test_no_budget_no_call(self):
        transport = FakeTransport(ok(interaction()))
        with self.assertRaisesRegex(BudgetExceeded, "--max-usd"):
            providers.complete(GoogleInteractions("k", transport), MODEL, "x", max_output_tokens=10, budget=None,
                               prices=self.prices, tracer=tracing.null_tracer())
        self.assertEqual(transport.requests, [])

    def test_message_text_only_when_allowed(self):
        self.call(FakeTransport(ok(interaction())), capture="NO_CONTENT")
        chat = next(s for s in read_spans(self.dir / "traces.jsonl") if s["name"] == f"chat {MODEL}")
        self.assertNotIn("gen_ai.input.messages", chat["attributes"])


class ChatSpanContract:
    """The `chat` span of a fake provider call, on each tracing back end (CI's tracing job runs the
    OpenTelemetry one)."""

    backend = "jsonl"

    def test_chat_span_has_the_gen_ai_attributes(self):
        Complete.call(self, FakeTransport(ok(interaction())), backend=self.backend)
        spans = {s["name"]: s for s in read_spans(self.dir / "traces.jsonl")}
        chat = spans[f"chat {MODEL}"]
        self.assertEqual(chat["parent_span_id"], spans["eval.item"]["span_id"])
        attributes = chat["attributes"]
        self.assertEqual(attributes["gen_ai.operation.name"], "chat")
        self.assertEqual(attributes["gen_ai.provider.name"], "gcp.gemini")
        self.assertEqual(attributes["gen_ai.request.model"], MODEL)
        self.assertEqual(attributes["gen_ai.usage.input_tokens"], 829)
        self.assertEqual(attributes["gen_ai.usage.output_tokens"], 157 + 900)
        self.assertEqual(attributes["gen_ai.response.finish_reasons"], ["completed"])
        self.assertEqual(attributes["gen_ai.response.id"], "v1_fake")
        self.assertEqual(json.loads(attributes["gen_ai.input.messages"])[0]["parts"][0]["content"],
                         "Castles near Kraków?")


class ChatSpanJsonl(ChatSpanContract, NoNetwork):
    backend = "jsonl"


@unittest.skipUnless(tracing.otel_available(), "the OpenTelemetry SDK is not installed (CI installs it)")
class ChatSpanOtel(ChatSpanContract, NoNetwork):
    backend = "otel"


class Plain(NoNetwork):
    def system(self, *payloads) -> tuple[PlainSystem, FakeTransport]:
        transport = FakeTransport(*(ok(p) for p in payloads))
        return PlainSystem(GoogleInteractions("k", transport), MODEL, 2000), transport

    def test_answer(self):
        system, transport = self.system(interaction())
        item = cli.fill_date(cli.read_items(FIXTURE)[0], dt.date(2026, 12, 12))
        answer = system.answer(item, RunContext(date=dt.date(2026, 12, 12), budget=self.budget(),
                                                tracer=tracing.null_tracer()))
        self.assertEqual(shape_problems(answer), [])
        self.assertEqual([t["name"] for t in answer["towns"]], ["Wieliczka", "Niepołomice"])
        self.assertEqual(answer["towns"][0]["claims"][0]["source"], "https://www.openstreetmap.org/way/148464920")
        self.assertIsNone(answer["towns"][1]["claims"][0]["source"])
        self.assertEqual((answer["status"], answer["rounds"], len(answer["usage"]["calls"])), ("ok", 1, 1))
        self.assertIn("I'm going on Saturday 12 December 2026", transport.requests[0][2]["input"])
        self.assertIn("TOWNS:", transport.requests[0][2]["input"])  # gate 1's format request
        self.assertRegex(answer["trace_id"], r"^[0-9a-f]{32}$")

    def test_no_list_is_no_answer_and_an_empty_list_says_nothing_fits(self):
        system, _ = self.system(interaction("I cannot help with that."), interaction("None fit.\nTOWNS:\nEND"))
        ctx = RunContext(date=dt.date(2026, 12, 12), budget=self.budget())
        item = {"id": "d01", "question": "q"}
        self.assertEqual(system.answer(item, ctx)["status"], "no_answer")
        second = system.answer(item, ctx)
        self.assertEqual((second["status"], second["nothing_fits"], second["towns"]), ("ok", True, []))

    def test_run_with_max_usd_refuses_before_any_call(self):
        system, transport = self.system(interaction(), interaction(), interaction())
        with mock.patch("evals.harness.paths.data_dir", return_value=self.dir):
            folder = cli.execute_run(system, cli.read_items(FIXTURE), dataset=cli.dataset_record(FIXTURE),
                                     root=self.dir / "results", max_usd=0.001, tracing_backend="jsonl")
        answers = folder.rows(ANSWERS)
        self.assertEqual([a["status"] for a in answers], ["error"] * 3)
        self.assertTrue(all(a["error"].startswith("BudgetExceeded") for a in answers))
        self.assertEqual(transport.requests, [])
        self.assertEqual(folder.read_json(RUN)["max_usd"], 0.001)
        self.assertNotIn("chat", " ".join(s["name"] for s in read_spans(folder.file(TRACES))))

    def test_run_under_budget_writes_chat_spans(self):
        system, transport = self.system(interaction(), interaction(), interaction())
        with mock.patch("evals.harness.paths.data_dir", return_value=self.dir):
            folder = cli.execute_run(system, cli.read_items(FIXTURE), dataset=cli.dataset_record(FIXTURE),
                                     root=self.dir / "results", max_usd=1.0, tracing_backend="jsonl")
        self.assertEqual(len(transport.requests), 3)
        record = folder.read_json(RUN)
        self.assertEqual((record["models"], record["totals"]["ok"]), ([MODEL], 3))
        self.assertRegex(record["prompt_sha256"], r"^[0-9a-f]{64}$")
        names = [s["name"] for s in read_spans(folder.file(TRACES))]
        self.assertEqual(names.count(f"chat {MODEL}"), 3)
        self.assertTrue((self.dir / "harness" / "ledgers" / f"{folder.run_id}.jsonl").is_file())

    def test_spec_errors(self):
        with self.assertRaisesRegex(SystemSpecError, "--model"):
            make_system("plain", {})
        adapter = GoogleInteractions("k", FakeTransport())
        with self.assertRaisesRegex(SystemSpecError, "no price for google/unknown-model"):
            make_system("plain", {"model": "unknown-model", "adapter": adapter})

    def test_town_claims_read_only_the_body(self):
        self.assertEqual(town_claims("TOWNS:\n1. Wieliczka\nEND", "Wieliczka"), [])


if __name__ == "__main__":
    unittest.main()
