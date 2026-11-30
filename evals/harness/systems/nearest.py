"""`nearest`: no model, the floor every model must beat (DESIGN.md 2.5).

It lists the 10 places with a station that are quickest to reach by train from the start, in the
departure window of the travel date, whatever was asked for. Train times come from gate 1's
`train_time.station_table` on the timetable in `$WAYMARK_DATA_DIR/gtfs/`. It costs nothing.

A timetable names stations, not towns. A station's town is read from the station names alone, by
two general rules (no list of names): a leading part of the name that is itself a station's
name ("Zabierzów Rząska" -> "Zabierzów"), else a leading part that another station within 10 km
shares ("Wieliczka Park" and "Wieliczka Bogucice" -> "Wieliczka"). Polish timetables add "koło X"
("near X") to tell places apart ("Luboń koło Poznania"); that part is dropped. Stations in the
start city are left out. A name that still is not a town is graded `not_a_place`, as for any system.
"""

from __future__ import annotations

import datetime as dt
import re
import time
from pathlib import Path

from evals.gate1 import train_time
from evals.gate1.check_towns import km_between
from evals.gate1.run import fold_name
from evals.harness import paths
from evals.harness.systems import SystemSpecError, make_answer, register

LIMIT = 10
SHARED_PREFIX_KM = 10.0
NEAR = re.compile(r"\s+(?:koło|k\.)\s+.*$")  # "Luboń koło Poznania" -> "Luboń"


def station_towns(rows: list[dict]) -> dict[str, str]:
    """Station name -> the town it serves, for every station of a station table."""
    names = {row["station"] for row in rows}
    where: dict[str, list[tuple[str, float, float]]] = {}  # word prefix -> stations starting with it
    for row in rows:
        words = row["station"].split()
        for k in range(1, len(words)):
            if row["lat"] not in ("", None):
                where.setdefault(" ".join(words[:k]), []).append((row["station"], float(row["lat"]), float(row["lon"])))
    towns = {}
    for row in rows:
        name, words = row["station"], row["station"].split()
        prefixes = [" ".join(words[:k]) for k in range(1, len(words))]
        town = next((p for p in prefixes if p in names), None)
        if town is None and row["lat"] not in ("", None):
            lat, lon = float(row["lat"]), float(row["lon"])
            for prefix in reversed(prefixes):
                if any(other != name and km_between(lat, lon, olat, olon) <= SHARED_PREFIX_KM
                       for other, olat, olon in where.get(prefix, [])):
                    town = prefix
                    break
        towns[name] = NEAR.sub("", town or name)
    return towns


def quickest_towns(rows: list[dict], start_city: str, limit: int = LIMIT) -> list[dict]:
    """The `limit` quickest towns: {"town", "station", "minutes", "departure", "arrival"}."""
    reached = [row for row in rows if row["fastest_min"] not in ("", None) and int(row["calls_that_day"] or 0) > 0]
    reached.sort(key=lambda row: (float(row["fastest_min"]), row["station"]))
    towns = station_towns(rows)
    start = fold_name(start_city)
    out, seen = [], set()
    for row in reached:
        town = towns[row["station"]]
        key = fold_name(town)
        if key == start or key in seen or fold_name(row["station"]).startswith(start + " "):
            continue
        seen.add(key)
        out.append({"town": town, "station": row["station"], "minutes": float(row["fastest_min"]),
                    "departure": row["departure"], "arrival": row["arrival"]})
        if len(out) == limit:
            break
    return out


class NearestSystem:
    name = "nearest"
    models: list[str] = []
    prompt_sha256 = None

    def __init__(self, feed_path: Path | None = None, limit: int = LIMIT):
        self.feed_path = Path(feed_path) if feed_path else None
        self.limit = limit
        self.config = {"limit": limit, "timetable": "$WAYMARK_DATA_DIR/gtfs/polish_trains.zip"}
        self._feed = None
        self._tables: dict[tuple, list[dict]] = {}

    def feed(self) -> train_time.Feed:
        if self._feed is None:
            path = self.feed_path or paths.gtfs_path()
            if not path.is_file():
                raise FileNotFoundError(f"no timetable at {path}; set WAYMARK_DATA_DIR (DESIGN.md section 6, step 0)")
            self._feed = train_time.Feed(str(path))
        return self._feed

    def table(self, station: str, date: dt.date, window: str) -> list[dict]:
        key = (station, date, window)
        if key not in self._tables:
            feed = self.feed()
            self._tables[key] = train_time.station_table(feed, date, feed.find_station(station),
                                                         train_time.parse_window(window))
        return self._tables[key]

    def answer(self, item: dict, ctx) -> dict:
        started = time.monotonic()
        rows = self.table(item["start"]["station"], ctx.date, item["depart_window"])
        found = quickest_towns(rows, item["start"]["city"], self.limit)
        text = "\n".join(f"{t['town']}: {t['minutes']:g} min to {t['station']}, {t['departure']} > {t['arrival']}"
                         for t in found)
        return make_answer(item["id"], self.name, ctx.repeat, "ok" if found else "no_answer",
                           towns=[{"name": t["town"], "claims": []} for t in found], text=text,
                           seconds=round(time.monotonic() - started, 3), cost_usd=0.0, rounds=0)


@register("nearest")
def _make(rest: str, options: dict) -> NearestSystem:
    """Refuses at once when the timetable is missing: a setup error, not an error answer per item."""
    path = Path(options.get("gtfs") or paths.gtfs_path())
    if not path.is_file():
        raise SystemSpecError(f"nearest needs the timetable, and there is none at {path}: set WAYMARK_DATA_DIR "
                              "(DESIGN.md section 6, step 0)")
    return NearestSystem(path)
