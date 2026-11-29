#!/usr/bin/env python3
"""Fastest train time from one station to every other station, from a GTFS feed.

Gate 1 uses this to decide "within N hours by train" and "direct train" in code,
without asking a model. Standard library only. The feed is read straight from
the zip with zipfile and csv: nothing is extracted and nothing in it is run.

The reading of "N hours by train" that this file implements:

* the journey leaves the start station between 07:00 and 10:00 (both ends
  included) on one named date, and its length is the arrival time at the
  target station minus that departure time;
* the answer for a station is the shortest such journey over all departures
  in the window;
* a change of trains needs at least MIN_CHANGE_MIN minutes at the same station
  (all platforms of one station count as that station). Where the feed's
  transfers.txt gives its own time for a station, or links two trips as legs
  of one train, the feed wins;
* there is no walking between different stations, and no getting off at the
  start station again (that would be a later departure in disguise);
* every trip in the feed counts, including the rail replacement buses that the
  railways run under a train timetable. A journey that uses one is flagged.

Example:

    python3 evals/gate1/train_time.py --gtfs data/gtfs/polish_trains.zip \
        --date 2026-12-05 --from "Gdańsk Główny" --window 07:00-10:00 \
        --to "Warszawa Centralna"
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import sys
import unicodedata
import zipfile
from bisect import bisect_left
from collections import defaultdict

MIN_CHANGE_MIN = 5
WINDOW = "07:00-10:00"
MAX_HOURS = 8
DAY = 86400
BUS_ROUTE_TYPES = {3, 11} | set(range(700, 800)) | set(range(200, 210))
LINKED_TRANSFER_TYPES = {"1", "4"}  # timed transfer, in-seat transfer


class FeedError(Exception):
    """A problem with the feed or with the arguments, safe to show to the user."""


def parse_gtfs_time(text: str) -> int:
    """'25:10:00' -> 90600 seconds after midnight of the service day."""
    parts = text.strip().split(":")
    if len(parts) != 3:
        raise ValueError(f"not a GTFS time: {text!r}")
    hours, minutes, seconds = (int(p) for p in parts)
    return hours * 3600 + minutes * 60 + seconds


def parse_clock(text: str) -> int:
    """'07:00' or '07:00:00' -> seconds after midnight."""
    parts = text.strip().split(":")
    if len(parts) == 2:
        parts.append("00")
    return parse_gtfs_time(":".join(parts))


def parse_window(text: str) -> tuple[int, int]:
    start, _, end = text.partition("-")
    lo, hi = parse_clock(start), parse_clock(end)
    if hi < lo:
        raise ValueError(f"window ends before it starts: {text!r}")
    return lo, hi


def fmt_clock(seconds: int) -> str:
    """Seconds after midnight of the named date -> 'HH:MM', with '+1' after midnight."""
    days, rest = divmod(int(seconds), DAY)
    text = f"{rest // 3600:02d}:{rest % 3600 // 60:02d}"
    if rest % 60:
        text += f":{rest % 60:02d}"
    if days:
        text += f"{days:+d}"
    return text


def fold(text: str) -> str:
    """Lower case, no accents: 'Gdańsk Główny' -> 'gdansk glowny'."""
    text = text.replace("ł", "l").replace("Ł", "L")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold().strip()


class Feed:
    """The parts of a GTFS feed needed for a station-to-station search."""

    def __init__(self, path: str):
        self.path = str(path)
        try:
            self._zip = zipfile.ZipFile(self.path)
        except (OSError, zipfile.BadZipFile) as error:
            raise FeedError(f"cannot open the feed {self.path}: {error}") from error
        self._names = {name.rsplit("/", 1)[-1]: name for name in self._zip.namelist()}
        self.stops: dict[str, dict] = {}
        self.station_of: dict[str, str] = {}
        self.route_type: dict[str, int] = {}
        self.route_name: dict[str, str] = {}
        self.trips: dict[str, tuple[str, str, str]] = {}  # trip -> route, service, short name
        self._calendar: list[dict] = []
        self._added: dict[str, set[str]] = defaultdict(set)
        self._removed: dict[str, set[str]] = defaultdict(set)
        self.links_from: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        self.station_change_seconds: dict[str, int] = {}
        self._load()

    def has(self, name: str) -> bool:
        return name in self._names

    def rows(self, name: str):
        """Yield (header index, row) for a file of the feed; empty if the file is missing."""
        if name not in self._names:
            return
        with self._zip.open(self._names[name]) as raw:
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline=""))
            try:
                header = [h.strip() for h in next(reader)]
            except StopIteration:
                return
            index = {column: i for i, column in enumerate(header)}
            for row in reader:
                if row:
                    yield index, row

    @staticmethod
    def _get(index: dict, row: list, column: str, default: str = "") -> str:
        i = index.get(column)
        if i is None or i >= len(row):
            return default
        return row[i].strip()

    def _load(self) -> None:
        get = self._get
        for required in ("stops.txt", "trips.txt", "stop_times.txt"):
            if not self.has(required):
                raise FeedError(f"the feed has no {required}")
        if not (self.has("calendar.txt") or self.has("calendar_dates.txt")):
            raise FeedError("the feed has neither calendar.txt nor calendar_dates.txt")

        for index, row in self.rows("stops.txt"):
            stop_id = get(index, row, "stop_id")
            self.stops[stop_id] = {
                "name": get(index, row, "stop_name"),
                "lat": get(index, row, "stop_lat"),
                "lon": get(index, row, "stop_lon"),
                "parent": get(index, row, "parent_station"),
                "location_type": get(index, row, "location_type") or "0",
            }
        for stop_id, stop in self.stops.items():
            parent = stop["parent"]
            self.station_of[stop_id] = parent if parent in self.stops else stop_id

        for index, row in self.rows("routes.txt"):
            route_id = get(index, row, "route_id")
            try:
                self.route_type[route_id] = int(get(index, row, "route_type") or 2)
            except ValueError:
                self.route_type[route_id] = 2
            self.route_name[route_id] = get(index, row, "route_short_name") or get(
                index, row, "route_long_name"
            )

        for index, row in self.rows("trips.txt"):
            self.trips[get(index, row, "trip_id")] = (
                get(index, row, "route_id"),
                get(index, row, "service_id"),
                get(index, row, "trip_short_name"),
            )

        for index, row in self.rows("calendar.txt"):
            self._calendar.append(
                {
                    "service": get(index, row, "service_id"),
                    "days": [
                        get(index, row, day) == "1"
                        for day in (
                            "monday",
                            "tuesday",
                            "wednesday",
                            "thursday",
                            "friday",
                            "saturday",
                            "sunday",
                        )
                    ],
                    "start": get(index, row, "start_date"),
                    "end": get(index, row, "end_date"),
                }
            )
        for index, row in self.rows("calendar_dates.txt"):
            target = self._added if get(index, row, "exception_type") == "1" else self._removed
            target[get(index, row, "date")].add(get(index, row, "service_id"))

        for index, row in self.rows("transfers.txt"):
            from_stop = get(index, row, "from_stop_id")
            to_stop = get(index, row, "to_stop_id")
            from_trip = get(index, row, "from_trip_id")
            to_trip = get(index, row, "to_trip_id")
            kind = get(index, row, "transfer_type") or "0"
            if from_trip and to_trip and kind in LINKED_TRANSFER_TYPES:
                self.links_from[from_trip].append((from_stop, to_trip, to_stop))
            elif kind == "2" and not from_trip and not to_trip:
                seconds = get(index, row, "min_transfer_time")
                station = self.station_of.get(from_stop)
                if seconds.isdigit() and station and station == self.station_of.get(to_stop):
                    known = self.station_change_seconds.get(station, 0)
                    self.station_change_seconds[station] = max(known, int(seconds))

    def is_bus(self, trip_id: str) -> bool:
        route_id = self.trips[trip_id][0]
        return self.route_type.get(route_id, 2) in BUS_ROUTE_TYPES

    def trip_label(self, trip_id: str) -> str:
        route_id, _, short = self.trips[trip_id]
        name = self.route_name.get(route_id, "")
        return " ".join(part for part in (name, short) if part) or trip_id

    def services_on(self, date: dt.date) -> set[str]:
        key = date.strftime("%Y%m%d")
        active = {
            entry["service"]
            for entry in self._calendar
            if entry["days"][date.weekday()] and entry["start"] <= key <= entry["end"]
        }
        return (active | self._added.get(key, set())) - self._removed.get(key, set())

    def covered_dates(self) -> tuple[str, str] | None:
        """First and last date (YYYYMMDD) with any service, or None."""
        dates = set(self._added)
        for entry in self._calendar:
            dates.update((entry["start"], entry["end"]))
        dates.discard("")
        return (min(dates), max(dates)) if dates else None

    def station_name(self, station_id: str) -> str:
        return self.stops[station_id]["name"]

    def find_station(self, name: str) -> str:
        """Station id for an exact station name (accents and case do not matter)."""
        wanted = fold(name)
        found = sorted(
            {
                self.station_of[stop_id]
                for stop_id, stop in self.stops.items()
                if fold(stop["name"]) == wanted
            }
        )
        if not found:
            raise FeedError(f"no station named {name!r} in the feed")
        if len(found) > 1:
            raise FeedError(
                f"{len(found)} stations are named {name!r}: {', '.join(found)}. "
                "Pick one with its id (--from-id / --to-id)."
            )
        return found[0]

    def stop_times_for(self, trip_ids: set[str]) -> dict[str, list[tuple]]:
        """trip -> [(sequence, stop, arrival, departure, may board, may alight)], in order."""
        get = self._get
        out: dict[str, list[tuple]] = defaultdict(list)
        for index, row in self.rows("stop_times.txt"):
            trip_id = get(index, row, "trip_id")
            if trip_id not in trip_ids:
                continue
            arrival = get(index, row, "arrival_time")
            departure = get(index, row, "departure_time")
            if not arrival and not departure:
                continue  # a stop without times cannot be used for timing
            arrival_s = parse_gtfs_time(arrival or departure)
            departure_s = parse_gtfs_time(departure or arrival)
            try:
                sequence = int(get(index, row, "stop_sequence") or 0)
            except ValueError:
                sequence = len(out[trip_id])
            out[trip_id].append(
                (
                    sequence,
                    get(index, row, "stop_id"),
                    arrival_s,
                    departure_s,
                    get(index, row, "pickup_type") != "1",
                    get(index, row, "drop_off_type") != "1",
                )
            )
        for calls in out.values():
            calls.sort(key=lambda call: call[0])
        return out


class Day:
    """All trips that run on one date, with times in seconds after that date's midnight.

    Trips of the day before are included too: a call at 31:30:00 on Friday's
    service is 07:30 on Saturday.
    """

    def __init__(self, feed: Feed, date: dt.date):
        self.feed = feed
        self.date = date
        offsets: dict[str, list[int]] = defaultdict(list)
        for offset, day in ((-DAY, date - dt.timedelta(days=1)), (0, date)):
            services = feed.services_on(day)
            for trip_id, (_, service_id, _) in feed.trips.items():
                if service_id in services:
                    offsets[trip_id].append(offset)
        self.services_today = feed.services_on(date)
        stop_times = feed.stop_times_for(set(offsets))

        self.station_ids: list[str] = []
        self._station_index: dict[str, int] = {}
        self.instances: list[tuple[str, int, bool]] = []  # trip, offset, is bus
        self.instance_index: dict[tuple[str, int], int] = {}
        self.calls: list[list[tuple]] = []  # per instance: station, stop, arr, dep, board, alight
        for trip_id, raw_calls in stop_times.items():
            if len(raw_calls) < 2:
                continue
            for offset in offsets[trip_id]:
                self.instance_index[(trip_id, offset)] = len(self.instances)
                self.instances.append((trip_id, offset, feed.is_bus(trip_id)))
                self.calls.append(
                    [
                        (
                            self._station(feed.station_of.get(stop_id, stop_id)),
                            stop_id,
                            arrival + offset,
                            departure + offset,
                            may_board,
                            may_alight,
                        )
                        for _, stop_id, arrival, departure, may_board, may_alight in raw_calls
                    ]
                )

    def _station(self, station_id: str) -> int:
        index = self._station_index.get(station_id)
        if index is None:
            index = len(self.station_ids)
            self._station_index[station_id] = index
            self.station_ids.append(station_id)
        return index

    def station_index(self, station_id: str) -> int | None:
        return self._station_index.get(station_id)

    def calls_per_station(self) -> dict[str, int]:
        """Station id -> number of calls on the named date where a passenger can board or alight."""
        counts: dict[str, int] = defaultdict(int)
        for calls in self.calls:
            for station, _, arrival, departure, may_board, may_alight in calls:
                usable = (may_alight and 0 <= arrival < DAY) or (may_board and 0 <= departure < DAY)
                if usable:
                    counts[self.station_ids[station]] += 1
        return dict(counts)

    def connections(self, earliest: int, latest: int) -> list[tuple]:
        """Stop-to-next-stop hops that depart within [earliest, latest], by departure time."""
        out = []
        for instance, calls in enumerate(self.calls):
            for here, there in zip(calls, calls[1:]):
                departure = here[3]
                if earliest <= departure <= latest:
                    out.append(
                        (
                            departure,
                            there[2],
                            here[0],
                            there[0],
                            instance,
                            here[4],
                            there[5],
                            here[1],
                            there[1],
                        )
                    )
        out.sort(key=lambda c: (c[0], c[1], c[4]))
        return out


def _legs(day: Day, node: tuple | None) -> list[dict]:
    legs = []
    while node is not None:
        previous, instance, from_station, departure, to_station, arrival, linked = node
        trip_id, _, is_bus = day.instances[instance]
        legs.append(
            {
                "trip_id": trip_id,
                "label": day.feed.trip_label(trip_id),
                "from": day.feed.station_name(day.station_ids[from_station]),
                "departure": departure,
                "to": day.feed.station_name(day.station_ids[to_station]),
                "arrival": arrival,
                "bus": is_bus,
                "linked": linked,
            }
        )
        node = previous
    legs.reverse()
    return legs


def count_changes(legs: list[dict]) -> int:
    """Changes of vehicle. Going on in the same train under a second trip id is not a change."""
    changes = 0
    for before, after in zip(legs, legs[1:]):
        same_train = after["linked"] and not before["bus"] and not after["bus"]
        if not same_train:
            changes += 1
    return changes


def fastest_from(
    day: Day,
    start_station_id: str,
    window: tuple[int, int] = parse_window(WINDOW),
    min_change_seconds: int = MIN_CHANGE_MIN * 60,
    max_seconds: int = MAX_HOURS * 3600,
) -> dict[str, dict]:
    """Shortest journey to every station, over all departures from the start in the window.

    Returns station id -> {"seconds", "departure", "arrival", "changes", "uses_bus", "legs"}.
    Stations that cannot be reached within max_seconds are left out.
    """
    start = day.station_index(start_station_id)
    if start is None:
        return {}
    window_start, window_end = window
    connections = day.connections(window_start, window_end + max_seconds)
    departures = [c[0] for c in connections]
    start_times = sorted(
        {c[0] for c in connections if c[2] == start and c[5] and c[0] <= window_end}
    )
    feed = day.feed
    change_at = [
        feed.station_change_seconds.get(station_id, min_change_seconds)
        for station_id in day.station_ids
    ]
    links_from = feed.links_from
    instances = day.instances
    instance_index = day.instance_index
    infinity = float("inf")
    best: dict[int, tuple] = {}

    for leave in start_times:
        arrived = [infinity] * len(day.station_ids)
        how = [None] * len(day.station_ids)
        aboard: list[tuple | None] = [None] * len(instances)
        link_ready: dict[int, tuple] = {}
        horizon = leave + max_seconds
        for position in range(bisect_left(departures, leave), len(connections)):
            (departure, arrival, from_station, to_station, instance, may_board, may_alight,
             from_stop, to_stop) = connections[position]
            if departure > horizon:
                break
            boarded = aboard[instance]
            if boarded is None:
                ready = link_ready.get(instance)
                if ready is not None and ready[2] == from_stop and ready[0] <= departure:
                    # same train going on under a second trip id: no change time
                    boarded = (ready[1], from_station, departure, True)
                elif may_board:
                    if from_station == start and departure == leave:
                        boarded = (None, from_station, departure, False)
                    elif arrived[from_station] + change_at[from_station] <= departure:
                        boarded = (how[from_station], from_station, departure, False)
                if boarded is None:
                    continue
                aboard[instance] = boarded
            if arrival > horizon:
                continue
            node = None
            # No getting off at the start again: a journey that comes back and takes a
            # later train there would really be leaving after the window.
            if may_alight and to_station != start and arrival < arrived[to_station]:
                node = (boarded[0], instance, boarded[1], boarded[2], to_station, arrival,
                        boarded[3])
                arrived[to_station] = arrival
                how[to_station] = node
            trip_id, offset, _ = instances[instance]
            for link_from_stop, next_trip, link_to_stop in links_from.get(trip_id, ()):
                if link_from_stop != to_stop:
                    continue
                next_instance = instance_index.get((next_trip, offset))
                if next_instance is None:
                    continue
                known = link_ready.get(next_instance)
                if known is None or arrival < known[0]:
                    if node is None:
                        node = (boarded[0], instance, boarded[1], boarded[2], to_station,
                                arrival, boarded[3])
                    link_ready[next_instance] = (arrival, node, link_to_stop)
        for station, arrival in enumerate(arrived):
            if arrival == infinity or station == start:
                continue
            seconds = arrival - leave
            known = best.get(station)
            if known is None or seconds < known[0]:
                best[station] = (seconds, leave, arrival, how[station])

    out = {}
    for station, (seconds, leave, arrival, node) in best.items():
        legs = _legs(day, node)
        out[day.station_ids[station]] = {
            "seconds": int(seconds),
            "departure": leave,
            "arrival": int(arrival),
            "changes": count_changes(legs),
            "uses_bus": any(leg["bus"] for leg in legs),
            "legs": legs,
        }
    return out


def direct_from(
    day: Day,
    start_station_id: str,
    window: tuple[int, int] = parse_window(WINDOW),
) -> dict[str, dict]:
    """Shortest direct train to every station: one train, no change, leaving in the window.

    A train that the feed splits into linked trips (transfers.txt, trip to trip)
    is one train. Replacement buses are not direct trains.
    Returns station id -> {"seconds", "departure", "arrival", "trip_id", "label"}.
    """
    start = day.station_index(start_station_id)
    if start is None:
        return {}
    window_start, window_end = window
    feed = day.feed
    best: dict[int, tuple] = {}

    def later_calls(instance: int, after: int, seen: frozenset) -> list[tuple]:
        calls = list(day.calls[instance][after + 1:])
        trip_id, offset, _ = day.instances[instance]
        last_stop = day.calls[instance][-1][1]
        for link_from_stop, next_trip, link_to_stop in feed.links_from.get(trip_id, ()):
            following = day.instance_index.get((next_trip, offset))
            if link_from_stop != last_stop or following is None or following in seen:
                continue
            if day.instances[following][2]:
                continue  # the train goes on as a bus: that is a change
            for position, call in enumerate(day.calls[following]):
                if call[1] == link_to_stop:
                    calls += later_calls(following, position, seen | {following})
                    break
        return calls

    for instance, calls in enumerate(day.calls):
        trip_id, _, is_bus = day.instances[instance]
        if is_bus:
            continue
        for position, call in enumerate(calls):
            station, _, _, departure, may_board, _ = call
            if station != start or not may_board or not window_start <= departure <= window_end:
                continue
            for target, _, arrival, _, _, may_alight in later_calls(
                instance, position, frozenset({instance})
            ):
                if not may_alight or target == start or arrival < departure:
                    continue
                seconds = arrival - departure
                known = best.get(target)
                if known is None or seconds < known[0]:
                    best[target] = (seconds, departure, arrival, trip_id)
    return {
        day.station_ids[station]: {
            "seconds": int(seconds),
            "departure": departure,
            "arrival": arrival,
            "trip_id": trip_id,
            "label": feed.trip_label(trip_id),
        }
        for station, (seconds, departure, arrival, trip_id) in best.items()
    }


def describe_legs(legs: list[dict]) -> str:
    parts = []
    for leg in legs:
        kind = " (bus)" if leg["bus"] else ""
        parts.append(
            f"{fmt_clock(leg['departure'])} {leg['from']} > "
            f"{fmt_clock(leg['arrival'])} {leg['to']} [{leg['label']}{kind}]"
        )
    return "; ".join(parts)


def station_table(
    feed: Feed,
    date: dt.date,
    start_station_id: str,
    window: tuple[int, int] = parse_window(WINDOW),
    min_change_seconds: int = MIN_CHANGE_MIN * 60,
    max_seconds: int = MAX_HOURS * 3600,
) -> list[dict]:
    """One row per station of the feed: service that day, fastest journey, fastest direct train."""
    day = Day(feed, date)
    fastest = fastest_from(day, start_station_id, window, min_change_seconds, max_seconds)
    direct = direct_from(day, start_station_id, window)
    calls = day.calls_per_station()
    rows = []
    for station_id in sorted({feed.station_of[s] for s in feed.stops}, key=feed.station_name):
        stop = feed.stops[station_id]
        row = {
            "station_id": station_id,
            "station": stop["name"],
            "lat": stop["lat"],
            "lon": stop["lon"],
            "calls_that_day": calls.get(station_id, 0),
            "fastest_min": "",
            "departure": "",
            "arrival": "",
            "changes": "",
            "uses_bus": "",
            "legs": "",
            "direct_min": "",
            "direct_departure": "",
            "direct_arrival": "",
            "direct_train": "",
        }
        found = fastest.get(station_id)
        if found:
            row.update(
                fastest_min=round(found["seconds"] / 60, 1),
                departure=fmt_clock(found["departure"]),
                arrival=fmt_clock(found["arrival"]),
                changes=found["changes"],
                uses_bus="yes" if found["uses_bus"] else "no",
                legs=describe_legs(found["legs"]),
            )
        found = direct.get(station_id)
        if found:
            row.update(
                direct_min=round(found["seconds"] / 60, 1),
                direct_departure=fmt_clock(found["departure"]),
                direct_arrival=fmt_clock(found["arrival"]),
                direct_train=found["label"],
            )
        rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--gtfs", required=True, help="path to the GTFS zip")
    parser.add_argument("--date", required=True, help="the named date, YYYY-MM-DD")
    parser.add_argument("--from", dest="start", help="start station, by exact name")
    parser.add_argument("--from-id", help="start station, by id (if the name is not unique)")
    parser.add_argument("--window", default=WINDOW, help=f"departure window (default {WINDOW})")
    parser.add_argument("--min-change", type=float, default=MIN_CHANGE_MIN,
                        help=f"minimum change time in minutes (default {MIN_CHANGE_MIN})")
    parser.add_argument("--max-hours", type=float, default=MAX_HOURS,
                        help=f"ignore journeys longer than this (default {MAX_HOURS})")
    parser.add_argument("--to", action="append", default=[],
                        help="print the result for this station (may be repeated)")
    parser.add_argument("--to-id", action="append", default=[],
                        help="like --to, by station id")
    parser.add_argument("--csv", help="write one row per station of the feed to this file")
    args = parser.parse_args(argv)

    try:
        date = dt.date.fromisoformat(args.date)
        window = parse_window(args.window)
        feed = Feed(args.gtfs)
        if args.from_id:
            if args.from_id not in feed.stops:
                raise FeedError(f"no stop with id {args.from_id!r} in the feed")
            start = feed.station_of[args.from_id]
        elif args.start:
            start = feed.find_station(args.start)
        else:
            raise FeedError("give the start station with --from or --from-id")
        targets = [feed.find_station(name) for name in args.to]
        for stop_id in args.to_id:
            if stop_id not in feed.stops:
                raise FeedError(f"no stop with id {stop_id!r} in the feed")
            targets.append(feed.station_of[stop_id])
        if not feed.services_on(date):
            covered = feed.covered_dates()
            span = f" (it covers {covered[0]} to {covered[1]})" if covered else ""
            raise FeedError(f"the feed has no service on {date.isoformat()}{span}")
        rows = station_table(feed, date, start, window, int(args.min_change * 60),
                             int(args.max_hours * 3600))
    except (FeedError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    print(
        f"from {feed.station_name(start)} on {date.isoformat()} ({date.strftime('%A')}), "
        f"leaving {fmt_clock(window[0])}-{fmt_clock(window[1])}, "
        f"change >= {args.min_change:g} min; "
        f"{sum(1 for r in rows if r['fastest_min'] != '')} of {len(rows)} stations reached "
        f"within {args.max_hours:g} h"
    )
    by_id = {row["station_id"]: row for row in rows}
    for station_id in targets:
        row = by_id[station_id]
        if row["fastest_min"] == "":
            print(f"{row['station']}: not reached "
                  f"(calls that day: {row['calls_that_day']})")
            continue
        direct = f"{row['direct_min']:g} min ({row['direct_train']})" if row["direct_min"] != "" \
            else "none"
        print(
            f"{row['station']}: {row['fastest_min']:g} min, "
            f"{row['departure']} > {row['arrival']}, changes {row['changes']}, "
            f"bus {row['uses_bus']}; direct: {direct}\n  {row['legs']}"
        )
    if args.csv:
        with open(args.csv, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        print(f"wrote {len(rows)} stations to {args.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
