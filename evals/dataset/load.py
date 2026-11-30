"""Load v1's data: the splits, the snapshot record, and where the local data lives.

    from evals.dataset.load import load_split, load_snapshot, check_date, data_dir

    items = load_split("dev")                       # 18 validated items, in file order
    heldout = load_split("heldout", root=Path(os.environ["WAYMARK_HELDOUT_DIR"]))
    snapshot = load_snapshot()
    check_date(snapshot, dt.date(2026, 12, 12))     # ValueError if the timetable does not run then
    feed = timetable_path(snapshot)                 # $WAYMARK_DATA_DIR/gtfs/polish_trains.zip

The default `root` is the repo's evals/data/v1, found from this file, so it works from any
working directory (DESIGN.md 6.3 writes it as Path("evals/data/v1"), the same folder seen from
the repo root).
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

from .jsonschema_lite import validate

__all__ = ["DEFAULT_ROOT", "SPLITS", "check_date", "data_dir", "facts_dir", "load_snapshot", "load_split",
           "snapshot_covers", "timetable_path"]

REPO = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = REPO / "evals" / "data" / "v1"
ITEM_SCHEMA_PATH = REPO / "evals" / "schema" / "item.schema.json"
SPLITS = ("dev", "heldout")
SNAPSHOT_FIELDS = {"timetable": ("file", "url", "version", "first_day", "last_day", "sha256"),
                   "facts": ("id", "folder")}


def data_dir() -> Path:
    """The folder holding gate1/check/ and gtfs/: $WAYMARK_DATA_DIR, or data/ at the repo root."""
    value = os.environ.get("WAYMARK_DATA_DIR", "").strip()
    return Path(value).expanduser() if value else REPO / "data"


# ---- splits -----------------------------------------------------------------------------------

def load_split(name: str, root: Path = DEFAULT_ROOT) -> list[dict]:
    """The items of one split (`<root>/<name>.jsonl`), validated, in file order.

    Raises ValueError listing every problem as `file:line: field: problem`.
    """
    if name not in SPLITS:
        raise ValueError(f"unknown split {name!r}; the splits are {', '.join(SPLITS)}")
    path = Path(root) / f"{name}.jsonl"
    if not path.is_file():
        hint = " (the held-out split lives outside the repo: pass root=)" if name == "heldout" else ""
        raise FileNotFoundError(f"{path}: no such file{hint}")
    lines, problems = _read_jsonl(path)
    schema = json.loads(ITEM_SCHEMA_PATH.read_text(encoding="utf-8"))
    for line, item in lines:
        problems += [f"{path}:{line}: {_field(message)}" for message in validate(item, schema)]
        if isinstance(item, dict) and item.get("split", name) != name:
            problems.append(f"{path}:{line}: split: {item['split']!r} in the {name} file")
    if problems:
        raise ValueError("\n".join(problems))
    return [item for _, item in lines]


def _read_jsonl(path: Path) -> tuple[list[tuple[int, object]], list[str]]:
    """(line number, value) for every non-blank line, and a problem for each line that is not JSON."""
    lines, problems = [], []
    with path.open(encoding="utf-8") as handle:
        for number, text in enumerate(handle, start=1):
            if not text.strip():
                continue
            try:
                lines.append((number, json.loads(text)))
            except json.JSONDecodeError as error:
                problems.append(f"{path}:{number}: item: not valid JSON ({error.msg}, column {error.colno})")
    return lines, problems


def _field(message: str) -> str:
    """'$.limits[0].max_minutes: …' -> 'limits[0].max_minutes: …'; '$: …' -> 'item: …'."""
    if message.startswith("$."):
        return message[2:]
    if message.startswith("$["):
        return message[1:]
    return "item" + message[1:] if message.startswith("$") else message


# ---- snapshot ---------------------------------------------------------------------------------

def load_snapshot(root: Path = DEFAULT_ROOT) -> dict:
    """The snapshot record (`<root>/snapshot.json`): the timetable file and the facts id."""
    path = Path(root) / "snapshot.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    missing = [f"{part}.{field}" for part, fields in SNAPSHOT_FIELDS.items()
               for field in fields if field not in record.get(part, {})]
    if missing:
        raise ValueError(f"{path}: missing {', '.join(missing)}")
    return record


def snapshot_covers(snapshot: dict, day: dt.date) -> bool:
    """True if the snapshot's timetable runs on `day` (first and last day included)."""
    timetable = snapshot["timetable"]
    first = dt.date.fromisoformat(timetable["first_day"])
    last = dt.date.fromisoformat(timetable["last_day"])
    return first <= day <= last


def check_date(snapshot: dict, day: dt.date) -> None:
    """Refuse a travel day the timetable does not cover (the runner calls this before a run)."""
    if not snapshot_covers(snapshot, day):
        timetable = snapshot["timetable"]
        saturdays = ", ".join(timetable.get("saturdays", []))
        raise ValueError(f"{day.isoformat()} is outside the timetable snapshot ({timetable['first_day']} to "
                         f"{timetable['last_day']}" + (f"; Saturdays: {saturdays})" if saturdays else ")"))


def timetable_path(snapshot: dict) -> Path:
    """The local timetable file the snapshot names, under data_dir()."""
    return data_dir() / snapshot["timetable"]["file"]


def facts_dir(snapshot: dict) -> Path:
    """The local facts folder the snapshot names, under data_dir()."""
    return data_dir() / snapshot["facts"]["folder"]
