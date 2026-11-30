"""Test helpers: a light shape check of an answer, until items and answers are checked with the
dataset's validator, and items for gate 1's 18 questions."""

from __future__ import annotations

import json

from evals.harness import paths

SCHEMA = json.loads(paths.ANSWER_SCHEMA.read_text(encoding="utf-8"))
TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def shape_problems(answer: dict) -> list[str]:
    """Missing or extra fields, and top-level types, against the answer schema."""
    problems = [f"missing {field}" for field in SCHEMA["required"] if field not in answer]
    problems += [f"extra {field}" for field in answer if field not in SCHEMA["properties"]]
    for field, rule in SCHEMA["properties"].items():
        if field not in answer or "type" not in rule:
            continue
        kinds = rule["type"] if isinstance(rule["type"], list) else [rule["type"]]
        value = answer[field]
        if not any(value is None if kind == "null" else isinstance(value, TYPES[kind]) for kind in kinds):
            problems.append(f"{field}: {value!r} is not {rule['type']}")
    if answer.get("status") not in SCHEMA["properties"]["status"]["enum"]:
        problems.append(f"status {answer.get('status')!r}")
    for town in answer.get("towns", []):
        if set(town) != {"name", "claims"} or not town["name"]:
            problems.append(f"town {town!r}")
    return problems


def gate1_items() -> list[dict]:
    """Minimal items d01 to d18 for gate 1's q01 to q12 and r01 to r06."""
    ids = [f"q{n:02d}" for n in range(1, 13)] + [f"r{n:02d}" for n in range(1, 7)]
    return [{"id": f"d{n:02d}", "origin": f"gate1:{qid}", "question": "Going on {date}."}
            for n, qid in enumerate(ids, 1)]
