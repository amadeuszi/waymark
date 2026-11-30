"""Test helpers: the answer check, and minimal items for gate 1's 18 questions."""

from __future__ import annotations

from evals.harness.systems import answer_problems

def shape_problems(answer: dict) -> list[str]:
    """Every way the answer breaks evals/schema/answer.schema.json (empty when valid)."""
    return answer_problems(answer)


def gate1_items() -> list[dict]:
    """Minimal items d01 to d18 for gate 1's q01 to q12 and r01 to r06."""
    ids = [f"q{n:02d}" for n in range(1, 13)] + [f"r{n:02d}" for n in range(1, 7)]
    return [{"id": f"d{n:02d}", "origin": f"gate1:{qid}", "question": "Going on {date}."}
            for n, qid in enumerate(ids, 1)]
