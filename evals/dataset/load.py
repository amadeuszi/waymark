"""Load v1's data: the splits, the snapshot record, and where the local data lives.

    from evals.dataset.load import snapshot_covers
"""

from __future__ import annotations

import datetime as dt

__all__ = ["snapshot_covers"]


def snapshot_covers(snapshot: dict, day: dt.date) -> bool:
    """True if the snapshot's timetable runs on `day` (first and last day included)."""
    timetable = snapshot["timetable"]
    first = dt.date.fromisoformat(timetable["first_day"])
    last = dt.date.fromisoformat(timetable["last_day"])
    return first <= day <= last
