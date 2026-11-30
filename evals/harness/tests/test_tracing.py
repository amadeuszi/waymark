"""Tracing: the same span file from the standard-library back end and from OpenTelemetry.

The OpenTelemetry tests run only where the SDK is installed (CI's tracing job); elsewhere they are
skipped, and the standard-library back end is tested on its own.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.harness import tracing
from evals.harness.tracing import EVALUATION_EVENT, Tracer, read_spans


class BackendContract:
    """Run by every back end: subclasses set `backend`."""

    backend = "jsonl"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "traces.jsonl"
        self.tracer = Tracer(self.path, backend=self.backend)

    def tearDown(self):
        self.tmp.cleanup()

    def spans(self) -> dict[str, dict]:
        self.tracer.close()
        return {span["name"]: span for span in read_spans(self.path)}

    def test_nested_spans_share_the_trace(self):
        with self.tracer.span("eval.run", {"eval.system": "replay"}) as run:
            with self.tracer.span("eval.item", {"eval.item.id": "d01"}) as item:
                with self.tracer.span("chat gemini-4-neon", {"gen_ai.operation.name": "chat"}) as chat:
                    chat.set_attribute("gen_ai.usage.input_tokens", 829)
                    chat.set_attributes({"gen_ai.response.finish_reasons": ["stop"], "skipped": None})
        self.assertEqual(self.tracer.backend, self.backend)
        found = self.spans()
        self.assertEqual(set(found), {"eval.run", "eval.item", "chat gemini-4-neon"})
        self.assertEqual({span["trace_id"] for span in found.values()}, {run.trace_id})
        self.assertRegex(run.trace_id, r"^[0-9a-f]{32}$")
        self.assertIsNone(found["eval.run"]["parent_span_id"])
        self.assertEqual(found["eval.item"]["parent_span_id"], run.span_id)
        self.assertEqual(found["chat gemini-4-neon"]["parent_span_id"], item.span_id)
        self.assertEqual(found["chat gemini-4-neon"]["attributes"],
                         {"gen_ai.operation.name": "chat", "gen_ai.usage.input_tokens": 829,
                          "gen_ai.response.finish_reasons": ["stop"]})
        self.assertGreaterEqual(found["eval.run"]["end_unix_nano"], found["eval.run"]["start_unix_nano"])
        self.assertEqual(found["eval.run"]["resource"], {"service.name": "waymark-eval"})

    def test_two_runs_are_two_traces(self):
        with self.tracer.span("eval.item") as first:
            pass
        with self.tracer.span("eval.item") as second:
            pass
        self.assertNotEqual(first.trace_id, second.trace_id)

    def test_events_go_on_the_current_span(self):
        self.tracer.event("ignored", {"outside": True})  # no span: nothing happens
        with self.tracer.span("eval.grade"):
            self.tracer.event(EVALUATION_EVENT, {"gen_ai.evaluation.name": "train_time",
                                                 "gen_ai.evaluation.score.label": "pass",
                                                 "gen_ai.evaluation.score.value": 1.0})
        events = self.spans()["eval.grade"]["events"]
        self.assertEqual([e["name"] for e in events], [EVALUATION_EVENT])
        self.assertEqual(events[0]["attributes"]["gen_ai.evaluation.score.label"], "pass")

    def test_an_exception_marks_the_span_and_goes_on(self):
        with self.assertRaises(ValueError):
            with self.tracer.span("eval.item"):
                raise ValueError("bad answer")
        span = self.spans()["eval.item"]
        self.assertEqual(span["status"]["code"], "ERROR")
        self.assertIn("bad answer", span["status"]["description"])
        self.assertIn("exception", [e["name"] for e in span["events"]])

    def test_values_are_made_safe(self):
        with self.tracer.span("eval.item", {"eval.item.limits": {"max_minutes": 120}}):
            pass
        self.assertEqual(self.spans()["eval.item"]["attributes"]["eval.item.limits"], '{"max_minutes": 120}')


class JsonlBackend(BackendContract, unittest.TestCase):
    backend = "jsonl"

    def test_no_path_writes_nothing(self):
        tracer = tracing.null_tracer()
        with tracer.span("eval.item") as span:
            pass
        self.assertRegex(span.trace_id, r"^[0-9a-f]{32}$")


@unittest.skipUnless(tracing.otel_available(), "the OpenTelemetry SDK is not installed (CI installs it)")
class OtelBackend(BackendContract, unittest.TestCase):
    backend = "otel"

    def test_auto_picks_opentelemetry(self):
        self.assertEqual(Tracer(None).backend, "otel")


class Settings(unittest.TestCase):
    def test_capture_mode(self):
        with mock.patch.dict(os.environ, {tracing.CAPTURE_ENV: ""}):
            self.assertEqual(tracing.capture_mode(), "NO_CONTENT")
            self.assertEqual(tracing.capture_mode("SPAN_ONLY"), "SPAN_ONLY")
        with mock.patch.dict(os.environ, {tracing.CAPTURE_ENV: "span_and_event"}):
            self.assertEqual(tracing.capture_mode(), "SPAN_AND_EVENT")
        with mock.patch.dict(os.environ, {tracing.CAPTURE_ENV: "everything"}):
            self.assertEqual(tracing.capture_mode(), "NO_CONTENT")

    def test_unknown_backend(self):
        with self.assertRaises(ValueError):
            Tracer(None, backend="zipkin")

    def test_semconv_is_pinned(self):
        self.assertRegex(tracing.SEMCONV["read_on"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertIn("Development", tracing.SEMCONV["version"])

    def test_auto_without_the_sdk_is_jsonl(self):
        with mock.patch.object(tracing, "otel_available", return_value=False):
            self.assertEqual(Tracer(None).backend, "jsonl")


if __name__ == "__main__":
    unittest.main()
