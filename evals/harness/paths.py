"""Where the harness finds things. The only module that knows the folder layout.

`WAYMARK_DATA_DIR` names the folder holding `gate1/check/` (the facts cache) and `gtfs/` (the
timetable). Unset, it is `data/` at the repo root. A git worktree has no `data/` folder, so it
points the variable at the main checkout's (DESIGN.md section 6, step 0). No absolute path is
written into code or committed config, and `public` keeps them out of the run folders too: the
results are committed to a public repo, and an error message can hold any path.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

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


# ---- no local path in what is committed -------------------------------------------------

EDGE_BEFORE, EDGE_AFTER = r"(?<![\w.-])", r"(?![\w.-])"  # a whole path, not part of a word or a URL
OTHER_HOME = re.compile(EDGE_BEFORE + r"/(?:home|Users)/[^/\s'\"`]+")


def _local_paths() -> tuple[re.Pattern, dict[str, str]]:
    """One pattern for the local folders, longest first, and what each becomes."""
    named = {}
    for path, name in ((Path.home(), "~"), (REPO, "."), (data_dir(), "$WAYMARK_DATA_DIR")):
        for form in {str(path), str(path.resolve())}:
            if Path(form).is_absolute() and form != "/":
                named[form.rstrip("/")] = name
    alternatives = "|".join(re.escape(form) for form in sorted(named, key=len, reverse=True))
    return re.compile(EDGE_BEFORE + f"({alternatives})" + EDGE_AFTER), named


def public_text(text: str, _local: tuple[re.Pattern, dict[str, str]] | None = None) -> str:
    """The text with no absolute local path: $WAYMARK_DATA_DIR, the repo (as `.`) and the home
    folder (as `~`) are named instead, and any other /home/<user> or /Users/<user> becomes `~`.
    A path inside a URL is left alone."""
    if "/" not in text:
        return text
    pattern, named = _local or _local_paths()
    return OTHER_HOME.sub("~", pattern.sub(lambda found: named[found.group(1)], text))


def public(value: Any) -> Any:
    """A JSON value with `public_text` applied to every string in it, keys included."""
    local = _local_paths()

    def clean(item: Any) -> Any:
        if isinstance(item, str):
            return public_text(item, local)
        if isinstance(item, dict):
            return {clean(key): clean(inner) for key, inner in item.items()}
        if isinstance(item, (list, tuple)):
            return [clean(inner) for inner in item]
        return item

    return clean(value)
