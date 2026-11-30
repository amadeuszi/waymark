"""Gate 1's check sheet as a reference: the harness's grades of gate 1's answers must match it.

Gate 1 decided each town by hand-checked code and settled the odd cases by hand. When the harness
grades a replay of one of gate 1's systems, it compares its rows with the sheet's decided rows, on
the verdict columns, and prints every difference instead of differing in silence. Gate 1 writes
the day of the check into its source text, so values and sources are not compared.

A row is decided when none of its verdict cells is `unknown` (gate 1's `score.py` refuses to score
while any row is not). Rows are matched on (system, gate 1 question, the folded listed name).

Where gate 1's code could not decide, a person did, and gate 1 marks that cell's source "settled by
hand" (a population with no Wikidata link, a place picked with `check_towns --place`). The harness
decides by code alone, so such a cell can differ by design: it is printed apart, marked `by_hand`,
and is not a difference for `grade --strict`. Only where they really differ: a hand-settled cell only when the
harness says `unknown` for it, a hand-settled place (which covers its whole row, since every other check is
about the place picked) only when the harness picked another place (`place_value` names another node). A row this grade could not grade, or did not write,
is always a difference.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from evals.gate1.run import fold_name
from evals.gate1.score import COUNTED, LIMIT_TYPES, SHEET_PATH, UNKNOWN

VERDICTS = LIMIT_TYPES + ("fit",)
COMPARED = ("counted",) + VERDICTS
BY_HAND = "settled by hand"  # what gate 1 writes into a cell's source when a person decided it
SYSTEM = re.compile(r"replay:gate1/([a-z_]+)")


@dataclass(frozen=True)
class Mismatch:
    item_id: str
    listed_as: str
    column: str
    sheet: str
    graded: str
    by_hand: bool = False  # gate 1 settled this cell (or the row's place) by hand

    def __str__(self) -> str:
        hint = ""
        if self.by_hand:
            hint = " (settled by hand in gate 1's sheet; the harness decides by code alone)"
        elif self.column == "place":
            hint = " (gate 1 settled a name with no matching place by hand; the harness decides it by code)"
        elif self.column == "row" and self.graded == "not graded":
            hint = " (its facts are not stored: grade online once, or merge the newer facts)"
        return (f"{self.item_id} {self.listed_as!r}: {self.column} is {self.sheet!r} in gate 1's sheet, "
                f"{self.graded!r} here{hint}")


def sheet_system(run_system: str) -> str | None:
    """`maps` for a replay of gate 1's `maps`; None for any other system."""
    found = SYSTEM.fullmatch(run_system)
    return found.group(1) if found else None


def gate1_question(item: dict) -> str | None:
    found = re.fullmatch(r"gate1:([qr]\d{2})", item.get("origin", ""))
    return found.group(1) if found else None


def decided(row: dict) -> bool:
    return all(row[column] != UNKNOWN for column in VERDICTS)


def place_node(row: dict) -> str | None:
    """The OSM object a row's `place_value` names (`node/123 place=town ...`), or None."""
    found = re.match(r"(node|way|relation)/\d+", row.get("place_value") or "")
    return found.group(0) if found else None


def settled_by_hand(sheet_row: dict, graded: dict) -> set[str]:
    """The columns of a sheet row a person decided and the harness decided otherwise by design: a cell whose
    source says so and which the harness left `unknown`, or every cell when a person picked the place and the
    harness picked another one. Anything else is compared normally."""
    marked = {column for column in VERDICTS if BY_HAND in (sheet_row.get(f"{column}_source") or "")}
    if "place" in marked and place_node(graded) != place_node(sheet_row):
        return set(COMPARED)
    return {column for column in marked if graded[column] == UNKNOWN}


def differences(found: list[Mismatch]) -> list[Mismatch]:
    """The mismatches `grade --strict` fails on: all but the cells gate 1 settled by hand."""
    return [mismatch for mismatch in found if not mismatch.by_hand]


def load_decided(system: str, path: Path = SHEET_PATH) -> dict[tuple[str, str], dict]:
    """(gate 1 question, folded listed name) -> the sheet's decided row, for one system."""
    with Path(path).open(encoding="utf-8", newline="") as handle:
        rows = [row for row in csv.DictReader(handle) if row["system"] == system]
    return {(row["query"], fold_name(row["listed_as"])): row for row in rows if decided(row)}


def compare(rows: list[dict], items: dict[str, dict], reference: dict[tuple[str, str], dict]) -> list[Mismatch]:
    """Every mismatch between the graded town rows and the sheet's decided rows (`differences` drops
    the cells gate 1 settled by hand)."""
    found: list[Mismatch] = []
    seen = set()
    for row in rows:
        if row["kind"] != "town":
            continue
        question = gate1_question(items[row["item_id"]])
        key = (question, fold_name(row["listed_as"]))
        sheet = reference.get(key)
        if sheet is None:
            continue  # undecided in the sheet (or not in it): nothing to compare yet
        seen.add(key)
        if not row["graded"]:
            found.append(Mismatch(row["item_id"], row["listed_as"], "row", "decided", "not graded"))
            continue
        graded = {**{column: row[column] for column in VERDICTS},
                  "counted": COUNTED if row["counted"] else "duplicate", "place_value": row.get("place_value")}
        by_hand = settled_by_hand(sheet, graded)
        for column in COMPARED:
            if graded[column] != sheet[column]:
                found.append(Mismatch(row["item_id"], row["listed_as"], column, sheet[column], graded[column],
                                      by_hand=column in by_hand))
    by_question = {gate1_question(item): item_id for item_id, item in items.items()}
    answered = {row["item_id"] for row in rows}
    for key, sheet in reference.items():
        item_id = by_question.get(key[0])
        if key not in seen and item_id in answered:
            found.append(Mismatch(item_id, sheet["listed_as"], "row", "decided", "missing"))
    return found
