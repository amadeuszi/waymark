"""`command`: any program, in any language (DESIGN.md 2.5). This is how Waymark plugs in.

    python3 -m evals.harness run --system command:waymark --command "node agent.js" --split dev

One process per item and repeat. It reads one JSON object on stdin,

    {"item": {...the item, {date} filled in...},
     "run": {"date": "2026-12-12", "repeat": 1, "max_steps": 20, "deadline_seconds": 300}}

and prints one answer (evals/schema/answer.schema.json) on stdout. A timeout, a crash, output that
is not JSON, or JSON that is not an answer to this item becomes an `error` answer, never a crashed
run. The program's stderr is kept only for the error message (its last line).
"""

from __future__ import annotations

import json
import shlex
import subprocess
import time

from evals.harness import paths
from evals.harness.systems import SystemSpecError, answer_problems, error_answer, register


def last_line(text: str, limit: int | None = 300) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return (lines[-1][:limit] if limit else lines[-1]) if lines else ""


def read_answer(stdout: str) -> dict | None:
    """The answer object: the whole output, or else its last non-empty line (after any logging)."""
    for text in (stdout, last_line(stdout, limit=None)):
        try:
            found = json.loads(text)
        except ValueError:
            continue
        if isinstance(found, dict):
            return found
    return None


class CommandSystem:
    prompt_sha256 = None

    def __init__(self, argv: list[str], label: str = ""):
        if not argv:
            raise SystemSpecError("command needs --command, e.g. --command \"python3 my_agent.py\"")
        self.argv = argv
        self.name = f"command:{label}" if label else "command"
        self.models: list[str] = []
        self.config = {"command": shlex.join(argv)}

    def answer(self, item: dict, ctx) -> dict:
        request = {"item": item, "run": {"date": ctx.date.isoformat(), "repeat": ctx.repeat,
                                         "max_steps": ctx.max_steps, "deadline_seconds": ctx.deadline_seconds}}
        failed = lambda reason, seconds: error_answer(item["id"], self.name, ctx.repeat, reason, seconds=seconds)
        started = time.monotonic()
        try:
            done = subprocess.run(self.argv, input=json.dumps(request, ensure_ascii=False), capture_output=True,
                                  text=True, encoding="utf-8", timeout=ctx.deadline_seconds, cwd=paths.REPO)
        except subprocess.TimeoutExpired:
            return failed(f"timeout after {ctx.deadline_seconds:g} s", round(float(ctx.deadline_seconds), 3))
        except OSError as error:
            return failed(f"could not start {self.argv[0]!r}: {error}", None)
        seconds = round(time.monotonic() - started, 3)
        if done.returncode != 0:
            detail = last_line(done.stderr)
            return failed(f"exit code {done.returncode}" + (f": {detail}" if detail else ""), seconds)
        answer = read_answer(done.stdout)
        if answer is None:
            return failed(f"the output is not a JSON object: {last_line(done.stdout)[:120]!r}", seconds)
        if answer.get("item_id") != item["id"] or answer.get("repeat") != ctx.repeat:
            return failed(f"an answer to {answer.get('item_id')!r} repeat {answer.get('repeat')!r}, "
                          f"not {item['id']!r} repeat {ctx.repeat}", seconds)
        answer["system"] = self.name  # the run's name for it, whatever the program calls itself
        if answer.get("seconds") is None:
            answer["seconds"] = seconds
        problems = answer_problems(answer)
        if problems:
            return failed("not a valid answer: " + "; ".join(problems[:3]), seconds)
        return answer


@register("command")
def _make(rest: str, options: dict) -> CommandSystem:
    return CommandSystem(shlex.split(options.get("command") or ""), rest)
