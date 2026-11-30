"""Grading: every answer of a run, into grades.jsonl (DESIGN.md 2.2).

Layer 1 (code) only for now: gate 1's checks through one adapter (gate1.py), and the answer-level
checks (a trap answered with towns, an answer with no usable list), and the citations of each
town's claims (citations.py). The trace checks (layer 2)
come with the agent (E5) and the calibrated judge (layer 3) at E7.

One row per town (`kind: "town"`) and one per answer (`kind: "answer"`), each with the deciding
layer and its failure types. A town listed twice under two names that are the same place counts
once (`counted: false` on the second), as in gate 1. A town whose facts could not be had is
`graded: false` (gate1.py): left out of the shares, and counted.
"""

from __future__ import annotations

import datetime as dt
import sys

from evals.harness import tracing
from evals.harness.graders.citations import grade_claims
from evals.harness.graders.facts import Facts
from evals.harness.graders.gate1 import CELLS, Gate1Grader, blank_cells, failures, is_graded, is_network_trouble, note
from evals.harness.results import ANSWERS, GRADES, RUN, SUMMARY, TRACES, RunFolder, check_finished

LAYER = "code"


class GradeError(Exception):
    """A run that cannot be graded against these items. Safe to print."""

NO_CLAIMS = {"citation": "n/a", "citation_value": "no claims", "claims": 0, "claims_valid": 0}


def base_row(run_id: str, answer: dict, item: dict) -> dict:
    return {"run_id": run_id, "system": answer["system"], "item_id": answer["item_id"], "repeat": answer["repeat"],
            "status": answer["status"], "trap": bool(item.get("trap"))}


def answer_row(run_id: str, answer: dict, item: dict) -> dict:
    """The answer-level row: a trap answered with towns, or an answer with nothing usable."""
    failure, text = None, f"{len(answer['towns'])} towns"
    if answer["status"] == "ok" and item.get("trap") and answer["towns"]:
        failure, text = "missed_trap", f"a trap (nothing fits), answered with {len(answer['towns'])} towns"
    elif answer["status"] == "ok" and not answer["towns"]:
        text = "said nothing fits" if answer["nothing_fits"] else "listed no town"
    elif answer["status"] == "no_answer":
        failure, text = "parse", "no usable list in the answer"
    elif answer["status"] == "error":
        text = f"error: {answer['error']}"
    return {**base_row(run_id, answer, item), "kind": "answer", "listed_as": None, "town": None, "counted": False,
            "graded": True, **blank_cells(item, "n/a"), **NO_CLAIMS, "note": text, "layer": LAYER,
            "failure": failure, "failures": [failure] if failure else []}


def town_rows(run_id: str, answer: dict, item: dict, grader: Gate1Grader, tracer) -> list[dict]:
    rows, seen = [], {}
    for town in answer["towns"] if answer["status"] == "ok" else []:
        cells, place = grader.town(item, town["name"])
        citation, citation_value, claims, valid = grade_claims(town["claims"])
        found = failures(cells) + (["bad_citation"] if citation == "fail" else [])
        text = note(cells, item) + (f"; citations: {citation_value}" if citation == "fail" else "")
        row = {**base_row(run_id, answer, item), "kind": "town", "listed_as": town["name"],
               "town": place["tags"].get("name", town["name"]) if place else town["name"], "counted": True,
               "graded": is_graded(cells), **cells, "citation": citation, "citation_value": citation_value,
               "claims": claims, "claims_valid": valid, "note": text, "layer": LAYER,
               "failure": found[0] if found else None, "failures": found}
        if place is not None and place["id"] in seen:
            row["counted"] = False
            row["note"] = f"the same place as {seen[place['id']]!r}: a place listed twice counts once"
        elif place is not None:
            seen[place["id"]] = town["name"]
        for kind in CELLS + ("citation",):
            if row[kind] != "n/a":
                tracer.event(tracing.EVALUATION_EVENT, {
                    "gen_ai.evaluation.name": kind, "gen_ai.evaluation.score.label": row[kind],
                    "gen_ai.evaluation.score.value": 1.0 if row[kind] in ("pass", "yes") else 0.0,
                    "gen_ai.evaluation.explanation": row[f"{kind}_value"][:200], "eval.town": town["name"]})
        rows.append(row)
    return rows


def grade_run(folder: RunFolder, items: dict[str, dict], facts: Facts, tracing_backend: str = "auto") -> list[dict]:
    """Grade every answer of a run; write grades.jsonl (again from scratch) and eval.grade spans.

    grades.jsonl is replaced only once every answer is graded (RunFolder.replacing): a grade that
    is stopped keeps the previous grades, or leaves none. The summary of the replaced grades is
    removed with them; `report` writes it again."""
    record = folder.read_json(RUN)
    date = dt.date.fromisoformat(record["travel_date"])
    answers = folder.rows(ANSWERS)
    check_finished(record, answers, folder.run_id)  # a run that was stopped is run again, not graded
    missing = sorted({a["item_id"] for a in answers} - set(items))
    if missing:
        raise GradeError(f"answers to items not in the dataset: {', '.join(missing)} (is --data-root the "
                         "folder the run was made from?)")
    tracer = tracing.Tracer(folder.file(TRACES), backend=tracing_backend)
    grader = Gate1Grader(facts, date)
    out = []
    try:
        with facts.use(), folder.replacing(GRADES) as write:
            try:  # online: every listed name searched in a few batched queries, before the towns one by one
                facts.prefetch_places([town["name"] for answer in answers if answer["status"] == "ok"
                                       for town in answer["towns"]])
            except Exception as error:  # noqa: BLE001 - network trouble only: each town is looked up again
                if not is_network_trouble(error):
                    raise
                print(f"warning: the batched place search failed ({type(error).__name__}); "
                      "looking the names up one by one", file=sys.stderr)
            for answer in answers:
                item = items[answer["item_id"]]
                with tracer.span("eval.grade", {"eval.run.id": record["run_id"], "eval.item.id": item["id"],
                                                "eval.repeat": answer["repeat"], "eval.system": answer["system"],
                                                "eval.answer.trace_id": answer["trace_id"]}) as span:
                    rows = [answer_row(record["run_id"], answer, item)]
                    rows += town_rows(record["run_id"], answer, item, grader, tracer)
                    span.set_attributes({"eval.grade.towns": len(rows) - 1,
                                         "eval.grade.failures": sum(bool(r["failures"]) for r in rows)})
                for row in rows:
                    write(row)
                out += rows
    finally:
        tracer.close()
    folder.clear(SUMMARY)
    return out
