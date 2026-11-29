"""A tiny GTFS feed, built in memory and written as a zip, for the tests."""

from __future__ import annotations

import csv
import io
import zipfile

SATURDAY = "20261205"  # the day the tests search on


def write_zip(path, tables: dict[str, list[dict]]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, rows in tables.items():
            columns: list[str] = []
            for row in rows:
                columns += [key for key in row if key not in columns]
            text = io.StringIO()
            writer = csv.DictWriter(text, fieldnames=columns, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
            archive.writestr(name, text.getvalue())


class FeedBuilder:
    """Stations with two platforms each, a rail route "R", a bus route "BUS", five services.

    Services: SAT (Saturdays), WEEKDAY (Monday to Friday), FRI (Fridays),
    EXTRA (only added for the test Saturday by calendar_dates.txt),
    GONE (Saturdays, but removed for the test Saturday by calendar_dates.txt).
    """

    def __init__(self):
        self.stops: list[dict] = []
        self.trips: list[dict] = []
        self.stop_times: list[dict] = []
        self.transfers: list[dict] = []
        self.routes = [
            {"route_id": "R", "route_short_name": "IC", "route_type": "2"},
            {"route_id": "BUS", "route_short_name": "ZKA", "route_type": "3"},
        ]
        span = {"start_date": "20261101", "end_date": "20261231"}
        days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

        def week(service: str, pattern: str) -> dict:
            return {"service_id": service, **dict(zip(days, pattern)), **span}

        self.calendar = [
            week("SAT", "0000010"),
            week("WEEKDAY", "1111100"),
            week("FRI", "0000100"),
            week("GONE", "0000010"),
        ]
        self.calendar_dates = [
            {"service_id": "EXTRA", "date": SATURDAY, "exception_type": "1"},
            {"service_id": "GONE", "date": SATURDAY, "exception_type": "2"},
        ]

    def station(self, station_id: str, name: str | None = None) -> "FeedBuilder":
        self.stops.append({"stop_id": station_id, "stop_name": name or station_id,
                           "stop_lat": "50.0", "stop_lon": "20.0",
                           "location_type": "1", "parent_station": ""})
        for platform in ("1", "2"):
            self.stops.append({"stop_id": f"{station_id}_{platform}",
                               "stop_name": name or station_id,
                               "stop_lat": "50.0", "stop_lon": "20.0",
                               "location_type": "0", "parent_station": station_id})
        return self

    def stations(self, *station_ids: str) -> "FeedBuilder":
        for station_id in station_ids:
            self.station(station_id)
        return self

    def trip(self, trip_id: str, calls: list[tuple], service: str = "SAT",
             route: str = "R") -> "FeedBuilder":
        """calls: (stop, "HH:MM") or (stop, "HH:MM", {extra stop_times columns})."""
        self.trips.append({"route_id": route, "service_id": service, "trip_id": trip_id,
                           "trip_short_name": trip_id})
        for sequence, call in enumerate(calls):
            stop, clock = call[0], call[1]
            extra = call[2] if len(call) > 2 else {}
            time = clock if clock.count(":") == 2 else clock + ":00"
            self.stop_times.append({"trip_id": trip_id, "arrival_time": time,
                                    "departure_time": time, "stop_id": stop,
                                    "stop_sequence": str(sequence), "pickup_type": "",
                                    "drop_off_type": "", **extra})
        return self

    def link(self, from_trip: str, to_trip: str, stop: str) -> "FeedBuilder":
        """The same train goes on under a second trip id."""
        self.transfers.append({"from_stop_id": stop, "to_stop_id": stop,
                               "from_trip_id": from_trip, "to_trip_id": to_trip,
                               "transfer_type": "1", "min_transfer_time": ""})
        return self

    def change_time(self, from_stop: str, to_stop: str, seconds: int) -> "FeedBuilder":
        self.transfers.append({"from_stop_id": from_stop, "to_stop_id": to_stop,
                               "from_trip_id": "", "to_trip_id": "",
                               "transfer_type": "2", "min_transfer_time": str(seconds)})
        return self

    def write(self, path, leave_out: tuple[str, ...] = ()) -> str:
        tables = {
            "stops.txt": self.stops,
            "routes.txt": self.routes,
            "trips.txt": self.trips,
            "stop_times.txt": self.stop_times,
            "calendar.txt": self.calendar,
            "calendar_dates.txt": self.calendar_dates,
        }
        if self.transfers:
            tables["transfers.txt"] = self.transfers
        for name in leave_out:
            tables.pop(name, None)
        write_zip(path, tables)
        return str(path)
