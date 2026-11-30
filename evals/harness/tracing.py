"""Traces: one small API, two back ends (DESIGN.md 3.2).

    tracer = Tracer(run_folder / "traces.jsonl")
    with tracer.span("eval.item", {"eval.item.id": "d01"}) as span:
        with tracer.span("chat gemini-4-neon", {"gen_ai.operation.name": "chat"}) as chat:
            chat.set_attribute("gen_ai.usage.input_tokens", 829)
        span.add_event("gen_ai.evaluation.result", {"gen_ai.evaluation.name": "train_time"})
    tracer.close()

| OpenTelemetry SDK installed? | spans go to |
|---|---|
| no  | traces.jsonl, written by the standard-library back end below |
| yes | traces.jsonl through a small file exporter and, when OTEL_EXPORTER_OTLP_ENDPOINT is set, OTLP over HTTP to a viewer (Arize Phoenix) |

Both back ends write the same JSON shape, one span per line, so graders read only traces.jsonl
and no check ever depends on an optional package.

Span names follow the OpenTelemetry GenAI semantic conventions (`chat {model}`,
`invoke_agent {name}`, `execute_tool {name}`, the `gen_ai.evaluation.result` event). Their status
is Development: every `gen_ai.*` name may still change, so the version read is pinned here and
run.json records it. `eval.run`, `eval.item` and `eval.grade` are our own names. Grades are span
events here; the conventions also allow them as log-based events, which a later version may use.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Iterator

from evals.harness.paths import public

SEMCONV = {"name": "OpenTelemetry GenAI semantic conventions (open-telemetry/semantic-conventions-genai)",
           "version": "after semconv v1.42.0, status Development", "read_on": "2026-11-30"}
CAPTURE_ENV = "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"
CAPTURE_MODES = ("NO_CONTENT", "SPAN_ONLY", "EVENT_ONLY", "SPAN_AND_EVENT")
EVALUATION_EVENT = "gen_ai.evaluation.result"
SERVICE_NAME = "waymark-eval"
INSTRUMENTATION = "waymark.eval.harness"


def otel_available() -> bool:
    try:
        import opentelemetry.sdk.trace  # noqa: F401
    except ImportError:
        return False
    return True


def capture_mode(default: str = "NO_CONTENT") -> str:
    """Whether message text goes into spans: the convention's variable, NO_CONTENT by default.

    Eval runs pass default="SPAN_ONLY": their questions are made up. Production keeps NO_CONTENT,
    since a trip request says where someone goes and when.
    """
    value = os.environ.get(CAPTURE_ENV, "").strip().upper()
    return value if value in CAPTURE_MODES else default


def clean(value: Any) -> Any:
    """An attribute value OpenTelemetry accepts: str, bool, int, float, or a list of one of them."""
    if isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, (list, tuple)) and all(isinstance(v, (str, bool, int, float)) for v in value):
        return list(value)
    return json.dumps(value, ensure_ascii=False, default=str)


def clean_all(attributes: dict | None) -> dict:
    return {key: clean(value) for key, value in (attributes or {}).items() if value is not None}


def span_record(name: str, trace_id: str, span_id: str, parent: str | None, start_ns: int, end_ns: int,
                attributes: dict, events: list[dict], status: str, description: str | None) -> dict:
    """One line of traces.jsonl, the same from both back ends."""
    return {"name": name, "trace_id": trace_id, "span_id": span_id, "parent_span_id": parent,
            "start_unix_nano": start_ns, "end_unix_nano": end_ns,
            "duration_ms": round((end_ns - start_ns) / 1e6, 3), "attributes": attributes,
            "events": events, "status": {"code": status, "description": description},
            "resource": {"service.name": SERVICE_NAME}}


class _JsonlFile:
    """Append-only, one span per line, safe across threads."""

    def __init__(self, path: Path | None):
        self.path = Path(path) if path else None
        self.lock = threading.Lock()

    def write(self, record: dict) -> None:
        if self.path is None:
            return
        line = json.dumps(public(record), ensure_ascii=False) + "\n"  # no local path (a stack trace has many)
        with self.lock, self.path.open("a", encoding="utf-8") as handle:
            handle.write(line)


# ---- the standard-library back end ------------------------------------------------------

class JsonlSpan:
    def __init__(self, name: str, trace_id: str, parent: str | None, attributes: dict | None):
        self.name = name
        self.trace_id = trace_id
        self.span_id = secrets.token_hex(8)
        self.parent_span_id = parent
        self.attributes = clean_all(attributes)
        self.events: list[dict] = []
        self.status, self.description = "UNSET", None
        self.start_ns = time.time_ns()

    def set_attribute(self, key: str, value: Any) -> None:
        if value is not None:
            self.attributes[key] = clean(value)

    def set_attributes(self, attributes: dict) -> None:
        self.attributes.update(clean_all(attributes))

    def add_event(self, name: str, attributes: dict | None = None) -> None:
        self.events.append({"name": name, "time_unix_nano": time.time_ns(),
                            "attributes": clean_all(attributes)})

    def set_error(self, description: str) -> None:
        self.status, self.description = "ERROR", description

    def record(self) -> dict:
        return span_record(self.name, self.trace_id, self.span_id, self.parent_span_id, self.start_ns,
                           time.time_ns(), self.attributes, self.events, self.status, self.description)


class _JsonlBackend:
    name = "jsonl"

    def __init__(self, path: Path | None):
        self.file = _JsonlFile(path)
        self.current: contextvars.ContextVar[JsonlSpan | None] = contextvars.ContextVar(
            f"span-{id(self)}", default=None)

    @contextlib.contextmanager
    def span(self, name: str, attributes: dict | None) -> Iterator[JsonlSpan]:
        parent = self.current.get()
        span = JsonlSpan(name, parent.trace_id if parent else secrets.token_hex(16),
                         parent.span_id if parent else None, attributes)
        token = self.current.set(span)
        try:
            yield span
        except BaseException as error:
            span.add_event("exception", {"exception.type": type(error).__name__,
                                         "exception.message": str(error)})
            span.set_error(f"{type(error).__name__}: {error}")
            raise
        finally:
            self.current.reset(token)
            self.file.write(span.record())

    def current_span(self) -> JsonlSpan | None:
        return self.current.get()

    def close(self) -> None:
        pass


# ---- the OpenTelemetry back end ---------------------------------------------------------

class OtelSpan:
    """The same five methods over an OpenTelemetry span."""

    def __init__(self, span):
        self.span = span
        context = span.get_span_context()
        self.trace_id = format(context.trace_id, "032x")
        self.span_id = format(context.span_id, "016x")

    def set_attribute(self, key: str, value: Any) -> None:
        if value is not None:
            self.span.set_attribute(key, clean(value))

    def set_attributes(self, attributes: dict) -> None:
        self.span.set_attributes(clean_all(attributes))

    def add_event(self, name: str, attributes: dict | None = None) -> None:
        self.span.add_event(name, clean_all(attributes))

    def set_error(self, description: str) -> None:
        from opentelemetry.trace import Status, StatusCode
        self.span.set_status(Status(StatusCode.ERROR, description))


class _OtelBackend:
    name = "otel"

    def __init__(self, path: Path | None):
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import (BatchSpanProcessor, SimpleSpanProcessor, SpanExporter,
                                                    SpanExportResult)

        file = _JsonlFile(path)

        class JsonlExporter(SpanExporter):
            """Writes finished spans to traces.jsonl in the shape of the standard-library back end."""

            def export(self, spans):
                for span in spans:
                    context = span.get_span_context()
                    events = [{"name": e.name, "time_unix_nano": e.timestamp,
                               "attributes": dict(e.attributes or {})} for e in span.events]
                    attributes = {k: (list(v) if isinstance(v, tuple) else v)
                                  for k, v in (span.attributes or {}).items()}
                    for event in events:
                        event["attributes"] = {k: (list(v) if isinstance(v, tuple) else v)
                                               for k, v in event["attributes"].items()}
                    file.write(span_record(
                        span.name, format(context.trace_id, "032x"), format(context.span_id, "016x"),
                        format(span.parent.span_id, "016x") if span.parent else None,
                        span.start_time, span.end_time, attributes, events, span.status.status_code.name,
                        span.status.description))
                return SpanExportResult.SUCCESS

            def shutdown(self):
                pass

        self.provider = TracerProvider(resource=Resource.create({"service.name": SERVICE_NAME}))
        self.provider.add_span_processor(SimpleSpanProcessor(JsonlExporter()))
        if os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") or os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            self.provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        self.tracer = self.provider.get_tracer(INSTRUMENTATION)  # not set globally: one provider per run

    @contextlib.contextmanager
    def span(self, name: str, attributes: dict | None) -> Iterator[OtelSpan]:
        with self.tracer.start_as_current_span(name, attributes=clean_all(attributes), record_exception=True,
                                               set_status_on_exception=True) as span:
            yield OtelSpan(span)

    def current_span(self) -> OtelSpan | None:
        from opentelemetry import trace
        span = trace.get_current_span()
        return OtelSpan(span) if span.get_span_context().is_valid else None

    def close(self) -> None:
        self.provider.shutdown()


# ---- the API ----------------------------------------------------------------------------

class Tracer:
    """Spans as context managers, events on the current span. `backend`: auto, jsonl or otel."""

    def __init__(self, path: Path | None = None, backend: str = "auto"):
        if backend == "auto":
            backend = "otel" if otel_available() else "jsonl"
        if backend not in ("jsonl", "otel"):
            raise ValueError(f"unknown tracing back end {backend!r}")
        self._backend = _OtelBackend(path) if backend == "otel" else _JsonlBackend(path)

    @property
    def backend(self) -> str:
        return self._backend.name

    def span(self, name: str, attributes: dict | None = None):
        """A context manager yielding a span: set_attribute, set_attributes, add_event, set_error,
        trace_id, span_id. An exception inside marks the span as an error and goes on up."""
        return self._backend.span(name, attributes)

    def event(self, name: str, attributes: dict | None = None) -> None:
        """An event on the current span (ignored outside any span)."""
        span = self._backend.current_span()
        if span is not None:
            span.add_event(name, attributes)

    def close(self) -> None:
        """Flush every exporter. Call once, after the last span."""
        self._backend.close()


def null_tracer() -> Tracer:
    """Spans with ids, written nowhere: for a system used outside a run."""
    return Tracer(None, backend="jsonl")


def read_spans(path: Path) -> list[dict]:
    """Every span of a traces.jsonl file."""
    path = Path(path)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
