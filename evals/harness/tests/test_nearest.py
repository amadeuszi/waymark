"""`nearest` on gate 1's small test feed: reachable places, quickest first, at most 10."""

from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from evals.gate1.tests.feeds import FeedBuilder
from evals.harness.systems import RunContext, make_system
from evals.harness.systems.nearest import NearestSystem, station_towns
from evals.harness.tests.answers import shape_problems

SATURDAY = dt.date(2026, 12, 5)
PLACES = {  # id: (name, lat, lon)
    "KG": ("Kraków Główny", 50.068, 19.947), "KP": ("Kraków Płaszów", 50.034, 19.997),
    "WP": ("Wieliczka Park", 49.990, 20.050), "WR": ("Wieliczka Rynek", 49.985, 20.060),
    "Z": ("Zabierzów", 50.115, 19.800), "ZR": ("Zabierzów Rząska", 50.100, 19.830),
    "B": ("Bochnia", 49.970, 20.430), "T": ("Tarnów", 50.010, 20.980),
    "NS": ("Nowa Sól", 51.800, 15.710), "ND": ("Nowa Dęba", 50.420, 21.750), "U": ("Unreached", 52.0, 21.0),
}
ITEM = {"id": "d01", "question": "Castles near Kraków on Saturday 5 December 2026?",
        "start": {"city": "Kraków", "station": "Kraków Główny"}, "depart_window": "07:00-10:00"}


def write_feed(path: Path) -> str:
    builder = FeedBuilder()
    for station_id, (name, lat, lon) in PLACES.items():
        builder.station(station_id, name)
    for stop in builder.stops:
        station_id = stop["parent_station"] or stop["stop_id"]
        stop["stop_lat"], stop["stop_lon"] = str(PLACES[station_id][1]), str(PLACES[station_id][2])
    builder.trip("T1", [("KG_1", "07:00"), ("KP_1", "07:05"), ("WP_1", "07:20"), ("WR_1", "07:25"),
                        ("B_1", "07:40"), ("T_1", "08:30")])
    builder.trip("T2", [("KG_2", "07:10"), ("ZR_1", "07:20"), ("Z_1", "07:25"), ("NS_1", "09:00"),
                        ("ND_1", "09:30")])
    return builder.write(path)


class Nearest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.feed = write_feed(Path(self.tmp.name) / "feed.zip")

    def tearDown(self):
        self.tmp.cleanup()

    def test_quickest_first_towns_not_stations(self):
        answer = NearestSystem(self.feed).answer(ITEM, RunContext(date=SATURDAY))
        self.assertEqual(shape_problems(answer), [])
        self.assertEqual([town["name"] for town in answer["towns"]],
                         ["Zabierzów", "Wieliczka", "Bochnia", "Tarnów", "Nowa Sól", "Nowa Dęba"])
        self.assertEqual((answer["status"], answer["cost_usd"], answer["trace_id"]), ("ok", 0.0, None))
        self.assertIn("Zabierzów: 10 min to Zabierzów Rząska, 07:10 > 07:20", answer["text"])

    def test_at_most_the_limit(self):
        answer = NearestSystem(self.feed, limit=3).answer(ITEM, RunContext(date=SATURDAY))
        self.assertEqual([town["name"] for town in answer["towns"]], ["Zabierzów", "Wieliczka", "Bochnia"])

    def test_no_train_that_day_is_no_answer(self):
        sunday = dt.date(2026, 12, 6)  # the test feed runs on Saturdays only
        answer = NearestSystem(self.feed).answer(ITEM, RunContext(date=sunday))
        self.assertEqual((answer["status"], answer["towns"]), ("no_answer", []))

    def test_missing_timetable_names_the_variable(self):
        with self.assertRaisesRegex(FileNotFoundError, "WAYMARK_DATA_DIR"):
            NearestSystem(Path(self.tmp.name) / "none.zip").answer(ITEM, RunContext(date=SATURDAY))

    def test_registered(self):
        self.assertEqual(make_system("nearest", {"gtfs": self.feed}).name, "nearest")


class StationTowns(unittest.TestCase):
    def rows(self, *stations):
        return [{"station": name, "lat": str(lat), "lon": str(lon)} for name, lat, lon in stations]

    def test_rules(self):
        towns = station_towns(self.rows(("Zabierzów", 50.1, 19.8), ("Zabierzów Rząska", 50.1, 19.83),
                                        ("Nowy Sącz", 49.62, 20.69), ("Nowy Sącz Chełmiec", 49.63, 20.67),
                                        ("Wrocław Mikołajów", 51.11, 17.0), ("Wrocław Brochów", 51.08, 17.08),
                                        ("Nowa Sól", 51.8, 15.71), ("Nowa Dęba", 50.42, 21.75),
                                        ("Luboń koło Poznania", 52.34, 16.87)))
        self.assertEqual(towns["Zabierzów Rząska"], "Zabierzów")  # a station of that name
        self.assertEqual(towns["Nowy Sącz Chełmiec"], "Nowy Sącz")  # not "Nowy": the station wins
        self.assertEqual(towns["Wrocław Mikołajów"], "Wrocław")  # shared by a station nearby
        self.assertEqual(towns["Nowa Sól"], "Nowa Sól")  # "Nowa" is shared, but 300 km away
        self.assertEqual(towns["Zabierzów"], "Zabierzów")
        self.assertEqual(towns["Luboń koło Poznania"], "Luboń")  # "koło" = near


if __name__ == "__main__":
    unittest.main()
