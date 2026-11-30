"""The run folder (DESIGN.md 2.6): `evals/results/<run_id>/` with run.json and JSONL files.

    run.json        all that is needed to repeat the run, and its totals
    answers.jsonl   one answer per item and repeat
    grades.jsonl    one row per town (and one per answer), from `grade`
    traces.jsonl    the run's spans
    summary.json    each metric with its value, 95% interval and counts, from `report`

JSONL rows are appended one at a time and flushed to disk, so a run that crashes keeps every
row written before the crash. A torn last line (the crash hit mid-write) is dropped on reading.
A file derived whole from others (grades.jsonl) is written to `<name>.partial` and renamed only
when it is complete, so a grade that is stopped leaves the previous file, or none, never part of one.
Every row and file goes through `paths.public` first, which writes the data folder, the repo and
any home folder as names (the results are committed to a public repo); other absolute paths, such
as /tmp, are kept.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from evals.dataset.jsonschema_lite import validate
from evals.harness import paths

RUN, ANSWERS, GRADES, TRACES, SUMMARY = ("run.json", "answers.jsonl", "grades.jsonl", "traces.jsonl",
                                         "summary.json")
PARTIAL = ".partial"
NO_GIT = "0000000"


RESULT_SCHEMA = json.loads(paths.RESULT_SCHEMA.read_text(encoding="utf-8"))


def result_problems(kind: str, instance: dict) -> list[str]:
    """Check run.json (`run`), a grades.jsonl row (`grade`) or summary.json (`summary`)."""
    return validate(instance, {"$ref": f"#/$defs/{kind}", "$defs": RESULT_SCHEMA["$defs"]})


class ResultsError(Exception):
    """A run folder is missing or broken. Safe to print."""


def slug(text: str) -> str:
    """'replay:gate1/maps_loop' -> 'replay-gate1-maps_loop'."""
    return re.sub(r"[^a-z0-9_.]+", "-", text.lower()).strip("-.") or "system"


def make_run_id(system: str, when: dt.datetime, sha: str) -> str:
    """The UTC time, the system and the short git sha: 20261212T0930Z-plain-1a2b3c4."""
    when = when.astimezone(dt.timezone.utc)
    return f"{when:%Y%m%dT%H%MZ}-{slug(system)}-{sha[:7]}"


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=paths.REPO, capture_output=True, text=True,
                          check=True).stdout.strip()


def git_sha() -> str:
    """The commit the harness runs from, or 0000000 outside git."""
    try:
        return git("rev-parse", "HEAD")
    except (OSError, subprocess.CalledProcessError):
        return NO_GIT


def git_dirty() -> bool:
    """True when tracked files differ from the commit: the run may not be repeatable from the sha."""
    try:
        return bool(git("status", "--porcelain", "--untracked-files=no"))
    except (OSError, subprocess.CalledProcessError):
        return True


def write_whole(path: Path, text: str) -> None:
    """Write a whole file at once: into `<name>.tmp`, flushed to disk, then renamed over `<name>`.
    A crash or a kill leaves the old file or the new one, never part of one."""
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class RunFolder:
    """One run's folder. Create it with `create`, open an existing one with `open`."""

    def __init__(self, path: Path):
        self.path = Path(path)

    @property
    def run_id(self) -> str:
        return self.path.name

    @classmethod
    def create(cls, root: Path, run_id: str) -> "RunFolder":
        path = Path(root) / run_id
        try:
            path.mkdir(parents=True)
        except FileExistsError:
            raise ResultsError(f"{path} exists already; a run never overwrites another") from None
        return cls(path)

    @classmethod
    def open(cls, root: Path, run_id: str) -> "RunFolder":
        """By run id under `root`, or by a path to the folder."""
        for path in (Path(root) / run_id, Path(run_id)):
            if (path / RUN).is_file():
                return cls(path)
        raise ResultsError(f"no run {run_id!r} under {root} (no {RUN})")

    def file(self, name: str) -> Path:
        return self.path / name

    def has(self, name: str) -> bool:
        return self.file(name).is_file()

    def write_json(self, name: str, data: dict) -> None:
        """Write the whole file at once (write_whole): a crash leaves the old file or the new one."""
        write_whole(self.file(name), json.dumps(paths.public(data), ensure_ascii=False, indent=1) + "\n")

    def read_json(self, name: str) -> dict:
        try:
            return json.loads(self.file(name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ResultsError(f"{self.file(name)} is missing") from None

    def append(self, name: str, row: dict) -> None:
        """Append one JSONL row and flush it to disk."""
        with self.file(name).open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(paths.public(row), ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def rows(self, name: str) -> list[dict]:
        """Every row of a JSONL file. A torn last line is dropped; a bad line elsewhere is an error."""
        if not self.has(name):
            return []
        lines = self.file(name).read_text(encoding="utf-8").split("\n")
        out = []
        for number, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                if number == len(lines):  # no newline after it: the write was cut off
                    break
                raise ResultsError(f"{self.file(name)}:{number}: not JSON") from None
        return out

    def clear(self, name: str) -> None:
        """Remove a derived file (grades, summary) before writing it again."""
        self.file(name).unlink(missing_ok=True)

    @contextlib.contextmanager
    def replacing(self, name: str):
        """Write a JSONL file whole: yields `write(row)`, which appends to `<name>.partial`; that file
        replaces `<name>` only when the block ends without an error. Stopped (an error, Ctrl-C, a
        killed process), the old file stays as it was, or there is none."""
        partial = name + PARTIAL
        self.clear(partial)
        self.file(partial).touch()
        try:
            yield lambda row: self.append(partial, row)
        except BaseException:
            self.clear(partial)
            raise
        os.replace(self.file(partial), self.file(name))


def list_runs(root: Path) -> list[RunFolder]:
    """Every run folder under `root`, newest first (run ids start with the UTC time)."""
    root = Path(root)
    if not root.is_dir():
        return []
    found = [RunFolder(path) for path in root.iterdir() if (path / RUN).is_file()]
    return sorted(found, key=lambda run: run.run_id, reverse=True)


def check_finished(record: dict, answers: list[dict], run_id: str) -> None:
    """Every answer of the run is there: run.json has its totals (written last, so a run that was
    stopped has none) and answers.jsonl holds what they count. Raises ResultsError otherwise."""
    if not record.get("totals"):
        raise ResultsError(f"{run_id} did not finish (run.json has no totals, so its answers are partial): "
                           "run it again")
    found = {"answers": len(answers), **{status: sum(a["status"] == status for a in answers)
                                         for status in ("ok", "no_answer", "error")}}
    differ = [f"{key} {count}, not {record['totals'][key]}" for key, count in found.items()
              if key in record["totals"] and record["totals"][key] != count]
    if differ:
        raise ResultsError(f"{run_id}: answers.jsonl does not match run.json's totals ({'; '.join(differ)}): "
                           "it was cut short or changed after the run")


def totals(answers: list[dict], items: int, skipped: int, seconds: float) -> dict:
    """The totals block of run.json."""
    by_status = {status: sum(a["status"] == status for a in answers) for status in ("ok", "no_answer", "error")}
    costs = [a["cost_usd"] for a in answers if a.get("cost_usd") is not None]
    return {"items": items, "answers": len(answers), "skipped": skipped, **by_status,
            "cost_usd": round(sum(costs), 6) if costs else None, "seconds": round(seconds, 3)}
