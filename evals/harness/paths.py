"""Where the harness finds things. The only module that knows the folder layout.

`WAYMARK_DATA_DIR` names the folder holding `gate1/check/` (the facts cache) and `gtfs/` (the
timetable). Unset, it is `data/` at the repo root. A git worktree has no `data/` folder, so it
points the variable at the main checkout's (DESIGN.md section 6, step 0). No absolute path is
written into code or committed config.
"""

from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EVALS = REPO / "evals"
SCHEMA_DIR = EVALS / "schema"
ANSWER_SCHEMA = SCHEMA_DIR / "answer.schema.json"
RESULT_SCHEMA = SCHEMA_DIR / "result.schema.json"
GATE1_DIR = EVALS / "gate1"
DATASET_DIR = EVALS / "data" / "v1"
RESULTS_DIR = EVALS / "results"
REPLAY_DIR = EVALS / "replay"
PRICES_PATH = EVALS / "prices.json"


def data_dir() -> Path:
    """The folder holding gate1/check/ and gtfs/: $WAYMARK_DATA_DIR, else data/ at the repo root."""
    value = os.environ.get("WAYMARK_DATA_DIR", "").strip()
    return Path(value).expanduser() if value else REPO / "data"


def gtfs_path() -> Path:
    return data_dir() / "gtfs" / "polish_trains.zip"


def facts_dir() -> Path:
    """Gate 1's facts cache: station tables and the Overpass and Wikidata answers."""
    return data_dir() / "gate1" / "check"
