"""The stored facts graders read: gate 1's cache, used as gate 1 uses it.

Gate 1 keeps every Overpass and Wikidata answer under `<facts>/overpass/` (named by the hash of
the query) and one station table per start station, `<facts>/stations-qNN.csv`. Its functions
build their paths from module constants (`CHECK_DIR`, `CACHE_DIR`, `GTFS_PATH`), so `Facts.use()`
points those at the facts folder while grading, and puts them back after. Gate 1's files are
never edited.

* **Online** (the default on the maintainer's machine), a lookup not yet stored is fetched once
  by gate 1's own code and stored with its date: the cache is append-only. The names a run lists
  are searched first in batches (`prefetch_places`), as gate 1 searched a question's names in
  one query, so the public Overpass API is asked once per batch rather than once per town. A
  lookup that failed (after gate 1's own retries) is not asked again in the same grade: the towns
  that need it are left ungraded at once, instead of each waiting out the same busy service.
* **Offline** (`--offline`, and always in CI), a lookup not stored raises `FactsMissing`, naming
  it, instead of calling the network.

Every stored file is written whole: a station table into `<name>.tmp`, renamed when complete
(`results.write_whole`), and an answer gate 1 fetches into `overpass/.incoming/`, moved into the
cache only once gate 1 has written all of it. A grade stopped mid-write leaves no part of a file
where a later grade reads.

A stored file that cannot be read raises `FactsCorrupt`, naming it, online and offline: the grade
stops (exit 2) rather than leave towns ungraded, or grade them against a broken table. That is an
answer that is not JSON, and a station table that is empty, not text, cut off (its last line has
no line end), without stations, or with a row whose fields are missing or not numbers where
numbers belong. Only a fact that is not stored (offline), or a lookup that failed on the network,
leaves a town ungraded.

Every stored file read is remembered in `used`, and every place a name was read as in
`places_seen`, so the replay facts can be trimmed to exactly what the recorded answers need
(evals/replay/, built by replay_facts.py).
"""

from __future__ import annotations

import contextlib
import csv
import datetime as dt
import hashlib
import io
import json
import os
import re
from pathlib import Path

from evals.gate1 import check_towns as ct
from evals.gate1 import train_time
from evals.gate1.run import fold_name
from evals.harness.results import write_whole

GATE1_DATE = dt.date(2026, 12, 5)
GATE1_WINDOW = "07:00-10:00"
PLACES_QUERY_START = '[out:json][timeout:180];area["ISO3166-1"="PL"][admin_level=2]->.pl;('
PLACES_BATCH = 25  # names per place search: one Overpass query instead of 25
QUOTED_NAME = re.compile(r'\["name"=("(?:[^"\\]|\\.)*")\]')  # gate 1 writes ["name"="…"]
INCOMING = ".incoming"  # under overpass/: gate 1 writes a fetched answer here; it moves in once whole
STATION_FIELDS = ("station_id", "station", "lat", "lon", "calls_that_day", "fastest_min", "departure", "arrival",
                  "changes", "uses_bus", "legs", "direct_min", "direct_departure", "direct_arrival",
                  "direct_train")  # gate 1's train_time.station_table, one row per station of the feed
STATION_NUMBERS = {"lat": float, "lon": float, "calls_that_day": int, "fastest_min": float, "changes": int,
                   "direct_min": float}  # empty, or a number of this kind


class FactsMissing(Exception):
    """Offline, and a fact the grade needs is not stored. Safe to print."""


class FactsCorrupt(Exception):
    """A stored fact cannot be read (cut off, or edited by hand). Safe to print; the grade stops."""


def read_stored(path: Path) -> dict:
    """A stored answer file ({"query", "answer", ...}); one that is not raises FactsCorrupt."""
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(stored, dict) or "answer" not in stored:
            raise ValueError('not a stored answer (no "answer")')
        return stored
    except ValueError as error:  # JSONDecodeError and UnicodeDecodeError too
        raise FactsCorrupt(f"a stored fact cannot be read: {path} ({error}); restore it (git checkout, for "
                           "evals/replay/facts) or delete it, and an online grade fetches it again") from None


def read_station_table(path: Path) -> list[dict]:
    """A stored station table, checked whole; one that is cut off or broken raises FactsCorrupt.

    A table lists every station of the feed, so it is never empty, and gate 1's writer ends every
    line with a line end: a file whose last line has none was cut off mid-write."""
    def corrupt(why: str) -> FactsCorrupt:
        return FactsCorrupt(f"a station table cannot be read: {path} ({why}); restore it (git checkout, for "
                            "evals/replay/facts) or delete it, and a grade with the timetable computes it again")

    data = path.read_bytes()
    if not data:
        raise corrupt("empty")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise corrupt(f"not text: byte {error.start} is not UTF-8") from None
    if not text.endswith("\n"):
        raise corrupt("cut off: its last line has no line end")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    rows = []
    try:
        missing = [field for field in STATION_FIELDS if field not in (reader.fieldnames or ())]
        if missing:
            raise corrupt(f"its header lacks {', '.join(missing)}")
        for row in reader:
            where = f"line {reader.line_num}"
            if None in row:
                raise corrupt(f"{where} has more fields than the header")
            lacking = [field for field in STATION_FIELDS if row[field] is None]
            if lacking:
                raise corrupt(f"{where} has no {', '.join(lacking)}")
            if not row["station_id"] or not row["station"]:
                raise corrupt(f"{where} names no station")
            for field, kind in STATION_NUMBERS.items():
                if row[field]:
                    try:
                        kind(row[field])
                    except ValueError:
                        raise corrupt(f"{where}: {field} {row[field][:20]!r} is not a number") from None
            rows.append(row)
    except csv.Error as error:
        raise corrupt(f"line {reader.line_num}: {error}") from None
    if not rows:
        raise corrupt("no stations, only a header")
    return rows


def write_station_table(path: Path, rows: list[dict]) -> None:
    """Write a station table whole (results.write_whole), as gate 1's writer lays it out."""
    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_whole(path, text.getvalue())


def cache_name(query: str, prefix: str = "") -> str:
    """The file gate 1 stores an answer under (check_towns.overpass and fetch_json)."""
    return prefix + hashlib.sha256(query.encode("utf-8")).hexdigest()[:24] + ".json"


class Facts:
    def __init__(self, folder: Path, offline: bool = False, gtfs: Path | None = None):
        self.folder = Path(folder)
        self.cache = self.folder / "overpass"
        self.offline = offline
        self.gtfs = Path(gtfs) if gtfs else None
        self.used: set[Path] = set()
        self.places_seen: list[tuple[float, float]] = []  # every candidate place, for trimming the stations
        self.failed: dict[str, Exception] = {}  # lookups that failed in this grade: raised again, not re-asked
        self._searched: dict[str, list[dict]] | None = None
        self._gate1_tables = self._gate1_station_tables()

    # ---- gate 1's module constants, set while grading ------------------------------------

    @contextlib.contextmanager
    def use(self):
        saved = (ct.CHECK_DIR, ct.CACHE_DIR, ct.GTFS_PATH, ct.overpass, ct.fetch_json)
        saved_queries = dict(ct.QUERIES)  # the grader sets the day and window gate 1's notes read
        ct.CHECK_DIR, ct.CACHE_DIR = self.folder, self.cache
        ct.GTFS_PATH = self.gtfs or ct.GTFS_PATH
        ct.overpass, ct.fetch_json = self._overpass(saved[3]), self._fetch_json(saved[4])
        try:
            yield self
        finally:
            ct.CHECK_DIR, ct.CACHE_DIR, ct.GTFS_PATH, ct.overpass, ct.fetch_json = saved
            ct.QUERIES.clear()
            ct.QUERIES.update(saved_queries)

    def _stored(self, name: str, what: str) -> Path | None:
        path = self.cache / name
        if path.is_file():
            self.used.add(path)
            return path
        if self.offline:
            raise FactsMissing(f"offline, and no stored answer for {what} ({path.name})")  # no folder: rows are committed
        return None

    def _fetch_once(self, name: str, fetch) -> dict:
        """Gate 1's fetch (it retries, then stores); a failure is remembered and raised again.

        Gate 1 writes the answer in place, so it writes into `overpass/.incoming/` here, and the
        file moves into the cache, whole, only once gate 1 returns: a fetch stopped mid-write leaves
        nothing a later grade reads (a part left in `.incoming/` is fetched again, never read)."""
        if name in self.failed:
            raise self.failed[name]
        incoming = self.cache / INCOMING
        (incoming / name).unlink(missing_ok=True)  # gate 1 would read a file left there by a stopped fetch
        saved, ct.CACHE_DIR = ct.CACHE_DIR, incoming
        try:
            answer = fetch()
        except Exception as error:
            self.failed[name] = error
            raise
        finally:
            ct.CACHE_DIR = saved
        if (incoming / name).is_file():
            os.replace(incoming / name, self.cache / name)
            with contextlib.suppress(OSError):
                incoming.rmdir()  # only when empty
        self.used.add(self.cache / name)
        return answer

    def _overpass(self, fetch):
        def overpass(query: str, *args, **kwargs) -> dict:
            path = self._stored(cache_name(query), f"the Overpass query {query[:80]!r}")
            if path:
                return read_stored(path)["answer"]
            return self._fetch_once(cache_name(query), lambda: fetch(query, *args, **kwargs))
        return overpass

    def _fetch_json(self, fetch):
        def fetch_json(url: str, cache_key: str, *args, **kwargs) -> dict:
            path = self._stored(cache_name(cache_key, "wd-"), f"the Wikidata lookup {cache_key[:80]!r}")
            if path:
                return read_stored(path)["answer"]
            return self._fetch_once(cache_name(cache_key, "wd-"), lambda: fetch(url, cache_key, *args, **kwargs))
        return fetch_json

    # ---- places by name -----------------------------------------------------------------

    def _index(self) -> dict[str, list[dict]]:
        """Every name gate 1 already searched for, with what it found (its batches, one per question)."""
        if self._searched is None:
            self._searched = {}
            for path in sorted(self.cache.glob("*.json")) if self.cache.is_dir() else []:
                if path.name.startswith("wd-"):
                    continue
                stored = read_stored(path)
                query = stored.get("query", "")
                if not query.startswith(PLACES_QUERY_START):
                    continue
                for quoted in QUOTED_NAME.findall(query):
                    name = json.loads(quoted)
                    found = [e for e in stored["answer"].get("elements", [])
                             if name in (e.get("tags", {}).get("name"), e.get("tags", {}).get("name:en"))]
                    self._searched.setdefault(name, [])
                    self._searched[name].append({"path": path, "found": found})
        return self._searched

    def prefetch_places(self, names) -> int:
        """Online, search every name not stored yet, PLACES_BATCH names a query (gate 1's own
        `find_places`, stored by gate 1's `overpass`). Returns how many names were searched."""
        if self.offline:
            return 0
        missing = sorted({name for name in names if name} - set(self._index()))
        for start in range(0, len(missing), PLACES_BATCH):
            ct.find_places(missing[start:start + PLACES_BATCH])  # through the patched overpass: stored
            self._searched = None  # read the new search on the next lookup
        return len(missing)

    def find_places(self, name: str) -> list[dict]:
        """OSM places in Poland named so (gate 1's find_places), from a stored search if there is one."""
        searches = self._index().get(name)
        if searches:
            self.used.add(searches[0]["path"])
            places = [{"id": e["id"], "lat": e["lat"], "lon": e["lon"], "tags": e.get("tags", {})}
                      for e in searches[0]["found"]]
        else:
            places = ct.find_places([name]).get(name, [])  # through the patched overpass: stored, or offline error
        self.places_seen += [(place["lat"], place["lon"]) for place in places]
        return places

    # ---- station tables -----------------------------------------------------------------

    def _gate1_station_tables(self) -> dict[str, Path]:
        """Gate 1's start station -> its stored table (for gate 1's day and window only)."""
        queries = json.loads((ct.QUERIES_PATH).read_text(encoding="utf-8"))
        starts = {q["id"]: q["start_station"] for q in queries["queries"] + queries["reserve"]}
        return {starts[qid]: self.folder / f"stations-{qid}.csv" for qid in queries["api_queries"]}

    def station_path(self, start: str, date: dt.date, window: str) -> Path:
        if date == GATE1_DATE and window == GATE1_WINDOW and start in self._gate1_tables:
            return self._gate1_tables[start]
        slug = re.sub(r"[^a-z0-9]+", "-", fold_name(start)).strip("-")
        return self.folder / "stations" / f"{slug}-{date:%Y%m%d}-{window.replace(':', '')}.csv"

    def stations(self, start: str, date: dt.date, window: str) -> list[dict]:
        """The station table from a start station: stored, or computed from the timetable and stored."""
        path = self.station_path(start, date, window)
        if not path.is_file():
            if self.offline or not (self.gtfs and self.gtfs.is_file()):
                raise FactsMissing(f"no station table for {start} on {date} {window} ({path.name}), and "
                                   + ("offline" if self.offline else "no timetable file (WAYMARK_DATA_DIR)"))
            feed = train_time.Feed(str(self.gtfs))
            rows = train_time.station_table(feed, date, feed.find_station(start), train_time.parse_window(window))
            write_station_table(path, rows)
        self.used.add(path)
        return read_station_table(path)
