"""train_time.py on a tiny synthetic feed."""

from __future__ import annotations

import contextlib
import csv
import datetime as dt
import io
import tempfile
import unittest
from pathlib import Path

from evals.gate1 import train_time as tt
from evals.gate1.tests.feeds import FeedBuilder

DATE = dt.date(2026, 12, 5)


class FeedCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def search(self, builder: FeedBuilder, start: str = "A", **options):
        """(fastest, direct, calls per station) from `start` on the test Saturday."""
        feed = tt.Feed(builder.write(self.dir / "feed.zip"))
        day = tt.Day(feed, DATE)
        if "min_change" in options:
            options["min_change_seconds"] = int(options.pop("min_change") * 60)
        if "max_hours" in options:
            options["max_seconds"] = int(options.pop("max_hours") * 3600)
        fastest = tt.fastest_from(day, start, **options)
        return fastest, tt.direct_from(day, start), day.calls_per_station()

    def minutes(self, found: dict, station: str) -> float:
        self.assertIn(station, found, f"{station} was not reached")
        return found[station]["seconds"] / 60


class Clock(unittest.TestCase):
    def test_the_test_date_is_a_saturday(self):
        self.assertEqual(DATE.weekday(), 5)

    def test_times_after_midnight(self):
        self.assertEqual(tt.parse_gtfs_time("25:10:00"), 90600)
        self.assertEqual(tt.parse_gtfs_time(" 07:05:30 "), 7 * 3600 + 5 * 60 + 30)
        with self.assertRaises(ValueError):
            tt.parse_gtfs_time("7.30")

    def test_window(self):
        self.assertEqual(tt.parse_window("07:00-10:00"), (25200, 36000))
        with self.assertRaises(ValueError):
            tt.parse_window("10:00-07:00")

    def test_clock_text(self):
        self.assertEqual(tt.fmt_clock(25200), "07:00")
        self.assertEqual(tt.fmt_clock(90600), "01:10+1")

    def test_fold(self):
        self.assertEqual(tt.fold("Gdańsk Główny"), "gdansk glowny")
        self.assertEqual(tt.fold(" ŁÓDŹ "), "lodz")


class Search(FeedCase):
    def test_direct(self):
        feed = FeedBuilder().stations("A", "B").trip("T1", [("A_1", "08:00"), ("B_1", "09:00")])
        fastest, direct, calls = self.search(feed)
        self.assertEqual(self.minutes(fastest, "B"), 60)
        self.assertEqual(fastest["B"]["changes"], 0)
        self.assertFalse(fastest["B"]["uses_bus"])
        self.assertEqual((fastest["B"]["departure"], fastest["B"]["arrival"]),
                         (8 * 3600, 9 * 3600))
        self.assertEqual(self.minutes(direct, "B"), 60)
        self.assertEqual(calls, {"A": 1, "B": 1})
        self.assertNotIn("A", fastest)

    def test_one_change_between_platforms_of_one_station(self):
        feed = (FeedBuilder().stations("A", "B", "C")
                .trip("T1", [("A_1", "08:00"), ("B_1", "08:30")])
                .trip("T2", [("B_2", "08:40"), ("C_1", "09:10")]))
        fastest, direct, _ = self.search(feed)
        self.assertEqual(self.minutes(fastest, "C"), 70)
        self.assertEqual(fastest["C"]["changes"], 1)
        self.assertEqual([leg["trip_id"] for leg in fastest["C"]["legs"]], ["T1", "T2"])
        self.assertNotIn("C", direct)

    def test_missed_change_waits_for_the_next_train(self):
        feed = (FeedBuilder().stations("A", "B", "C")
                .trip("T1", [("A_1", "08:00"), ("B_1", "08:30")])
                .trip("T2", [("B_2", "08:33"), ("C_1", "09:00")])   # 3 minutes: too tight
                .trip("T3", [("B_2", "09:03"), ("C_1", "09:30")]))
        fastest, _, _ = self.search(feed)
        self.assertEqual(self.minutes(fastest, "C"), 90)
        fastest, _, _ = self.search(feed, min_change=2)
        self.assertEqual(self.minutes(fastest, "C"), 60)

    def test_a_change_of_exactly_five_minutes_is_made(self):
        feed = (FeedBuilder().stations("A", "B", "C")
                .trip("T1", [("A_1", "08:00"), ("B_1", "08:30")])
                .trip("T2", [("B_2", "08:35"), ("C_1", "09:00")]))
        fastest, _, _ = self.search(feed)
        self.assertEqual(self.minutes(fastest, "C"), 60)

    def test_no_change_between_different_stations(self):
        feed = (FeedBuilder().stations("A", "B", "B2", "C")
                .trip("T1", [("A_1", "08:00"), ("B_1", "08:30")])
                .trip("T2", [("B2_1", "08:50"), ("C_1", "09:10")]))
        fastest, _, _ = self.search(feed)
        self.assertNotIn("C", fastest)

    def test_weekday_only_service_does_not_run_on_saturday(self):
        feed = FeedBuilder().stations("A", "B").trip(
            "T1", [("A_1", "08:00"), ("B_1", "09:00")], service="WEEKDAY")
        fastest, direct, calls = self.search(feed)
        self.assertEqual((fastest, direct, calls), ({}, {}, {}))

    def test_service_removed_for_the_day(self):
        feed = FeedBuilder().stations("A", "B").trip(
            "T1", [("A_1", "08:00"), ("B_1", "09:00")], service="GONE")
        fastest, direct, calls = self.search(feed)
        self.assertEqual((fastest, direct, calls), ({}, {}, {}))

    def test_service_added_for_the_day(self):
        feed = FeedBuilder().stations("A", "B").trip(
            "T1", [("A_1", "08:00"), ("B_1", "09:00")], service="EXTRA")
        fastest, direct, calls = self.search(feed)
        self.assertEqual(self.minutes(fastest, "B"), 60)
        self.assertEqual(self.minutes(direct, "B"), 60)
        self.assertEqual(calls["B"], 1)

    def test_calendar_dates_alone_is_enough(self):
        builder = FeedBuilder().stations("A", "B").trip(
            "T1", [("A_1", "08:00"), ("B_1", "09:00")], service="EXTRA")
        feed = tt.Feed(builder.write(self.dir / "dates-only.zip", leave_out=("calendar.txt",)))
        self.assertEqual(feed.services_on(DATE), {"EXTRA"})
        self.assertEqual(feed.services_on(DATE + dt.timedelta(days=1)), set())

    def test_friday_trip_after_midnight_runs_on_saturday_morning(self):
        feed = FeedBuilder().stations("A", "B").trip(
            "T1", [("A_1", "31:30:00"), ("B_1", "32:30:00")], service="FRI")
        fastest, direct, calls = self.search(feed)
        self.assertEqual(self.minutes(fastest, "B"), 60)
        self.assertEqual(fastest["B"]["departure"], 7 * 3600 + 30 * 60)
        self.assertEqual(self.minutes(direct, "B"), 60)
        self.assertEqual(calls, {"A": 1, "B": 1})

    def test_saturday_trip_at_25_10_is_after_the_window(self):
        feed = FeedBuilder().stations("A", "B").trip(
            "T1", [("A_1", "25:10:00"), ("B_1", "26:00:00")])
        fastest, direct, calls = self.search(feed)
        self.assertEqual((fastest, direct), ({}, {}))
        self.assertEqual(calls, {})  # 01:10 on Sunday is not a call on the Saturday

    def test_arrival_after_midnight_and_the_longest_journey_allowed(self):
        feed = FeedBuilder().stations("A", "B").trip(
            "T1", [("A_1", "09:30"), ("B_1", "24:20:00")])
        fastest, _, _ = self.search(feed)
        self.assertNotIn("B", fastest)  # 14 h 50 min is past the 8 h default
        fastest, _, _ = self.search(feed, max_hours=16)
        self.assertEqual(self.minutes(fastest, "B"), 14 * 60 + 50)
        self.assertEqual(tt.fmt_clock(fastest["B"]["arrival"]), "00:20+1")

    def test_window_edges(self):
        feed = (FeedBuilder().stations("A", "B", "C", "D")
                .trip("T1", [("A_1", "06:59"), ("B_1", "07:30")])
                .trip("T2", [("A_1", "10:00"), ("C_1", "10:30")])
                .trip("T3", [("A_1", "10:01"), ("D_1", "10:30")]))
        fastest, direct, _ = self.search(feed)
        self.assertEqual(sorted(fastest), ["C"])
        self.assertEqual(sorted(direct), ["C"])
        self.assertEqual(self.minutes(fastest, "C"), 30)

    def test_fastest_of_several_departures(self):
        feed = (FeedBuilder().stations("A", "B")
                .trip("SLOW", [("A_1", "07:00"), ("B_1", "09:00")])
                .trip("FAST", [("A_1", "09:00"), ("B_1", "09:45")])
                .trip("MID", [("A_2", "08:00"), ("B_2", "09:10")]))
        fastest, direct, _ = self.search(feed)
        self.assertEqual(self.minutes(fastest, "B"), 45)
        self.assertEqual(fastest["B"]["departure"], 9 * 3600)
        self.assertEqual(self.minutes(direct, "B"), 45)

    def test_a_train_that_leaves_after_the_window_never_counts(self):
        feed = (FeedBuilder().stations("A", "X", "B")
                .trip("T1", [("A_1", "09:58"), ("X_1", "10:03")])
                .trip("LATE", [("A_1", "10:15"), ("B_1", "10:45")])
                .trip("BACK", [("X_2", "10:08"), ("A_2", "10:10")])  # back in time for LATE
                .trip("T3", [("X_2", "10:20"), ("B_2", "11:30")]))
        fastest, direct, _ = self.search(feed)
        self.assertEqual(self.minutes(fastest, "B"), 92)  # 09:58 > X > 11:30, not LATE
        self.assertEqual([leg["trip_id"] for leg in fastest["B"]["legs"]], ["T1", "T3"])
        self.assertNotIn("B", direct)

    def test_no_boarding_and_no_alighting_stops(self):
        feed = (FeedBuilder().stations("A", "B", "C", "D")
                .trip("T1", [("A_1", "08:00"), ("B_1", "08:30", {"drop_off_type": "1"}),
                             ("C_1", "09:00")])
                .trip("T2", [("A_2", "08:10", {"pickup_type": "1"}), ("D_1", "08:40")]))
        fastest, direct, _ = self.search(feed)
        self.assertEqual(sorted(fastest), ["C"])
        self.assertEqual(sorted(direct), ["C"])

    def test_linked_trips_are_one_train(self):
        feed = (FeedBuilder().stations("A", "M", "C")
                .trip("T_LEG0", [("A_1", "08:00"), ("M_1", "08:30")])
                .trip("T_LEG1", [("M_1", "08:31"), ("C_1", "09:00")]))
        fastest, direct, _ = self.search(feed)
        self.assertNotIn("C", fastest)  # without the link: a 1-minute change
        feed.link("T_LEG0", "T_LEG1", "M_1")
        fastest, direct, _ = self.search(feed)
        self.assertEqual(self.minutes(fastest, "C"), 60)
        self.assertEqual(fastest["C"]["changes"], 0)
        self.assertEqual(self.minutes(direct, "C"), 60)
        self.assertEqual(self.minutes(direct, "M"), 30)

    def test_a_train_that_goes_on_as_a_bus_is_not_direct(self):
        feed = (FeedBuilder().stations("A", "M", "C")
                .trip("T_LEG0", [("A_1", "08:00"), ("M_1", "08:30")])
                .trip("T_LEG1", [("M_1", "08:31"), ("C_1", "09:00")], route="BUS")
                .link("T_LEG0", "T_LEG1", "M_1"))
        fastest, direct, _ = self.search(feed)
        self.assertEqual(self.minutes(fastest, "C"), 60)
        self.assertTrue(fastest["C"]["uses_bus"])
        self.assertEqual(fastest["C"]["changes"], 1)
        self.assertNotIn("C", direct)

    def test_a_replacement_bus_counts_for_time_but_is_never_a_direct_train(self):
        feed = FeedBuilder().stations("A", "B").trip(
            "ZKA1", [("A_1", "08:00"), ("B_1", "09:00")], route="BUS")
        fastest, direct, calls = self.search(feed)
        self.assertEqual(self.minutes(fastest, "B"), 60)
        self.assertTrue(fastest["B"]["uses_bus"])
        self.assertEqual(direct, {})
        self.assertEqual(calls["B"], 1)

    def test_change_time_given_by_the_feed_wins(self):
        def feed():
            return (FeedBuilder().stations("A", "B", "C")
                    .trip("T1", [("A_1", "08:00"), ("B_1", "08:30")])
                    .trip("T2", [("B_2", "08:37"), ("C_1", "09:00")])
                    .trip("T3", [("B_2", "09:10"), ("C_1", "09:30")]))
        fastest, _, _ = self.search(feed())
        self.assertEqual(self.minutes(fastest, "C"), 60)
        fastest, _, _ = self.search(feed().change_time("B_1", "B_2", 600))
        self.assertEqual(self.minutes(fastest, "C"), 90)  # 7 minutes is under the feed's 10
        tight = (FeedBuilder().stations("A", "B", "C")
                 .trip("T1", [("A_1", "08:00"), ("B_1", "08:30")])
                 .trip("T2", [("B_2", "08:33"), ("C_1", "09:00")])
                 .change_time("B_1", "B_2", 120))
        fastest, _, _ = self.search(tight)
        self.assertEqual(self.minutes(fastest, "C"), 60)

    def test_unknown_start_station(self):
        feed = FeedBuilder().stations("A", "B").trip("T1", [("A_1", "08:00"), ("B_1", "09:00")])
        fastest, direct, _ = self.search(feed, start="NOWHERE")
        self.assertEqual((fastest, direct), ({}, {}))


class Stations(FeedCase):
    def test_find_station_by_name(self):
        builder = FeedBuilder()
        builder.station("A", "Gdańsk Główny").station("B", "Nowa").station("B2", "Nowa")
        feed = tt.Feed(builder.trip("T1", [("A_1", "08:00"), ("B_1", "09:00")])
                       .write(self.dir / "feed.zip"))
        self.assertEqual(feed.find_station("gdansk glowny"), "A")
        with self.assertRaisesRegex(tt.FeedError, "no station named"):
            feed.find_station("Gdańsk")
        with self.assertRaisesRegex(tt.FeedError, "2 stations are named"):
            feed.find_station("Nowa")

    def test_feed_problems_are_reported(self):
        with self.assertRaisesRegex(tt.FeedError, "cannot open"):
            tt.Feed(str(self.dir / "missing.zip"))
        builder = FeedBuilder().stations("A", "B").trip(
            "T1", [("A_1", "08:00"), ("B_1", "09:00")])
        with self.assertRaisesRegex(tt.FeedError, "no stop_times.txt"):
            tt.Feed(builder.write(self.dir / "broken.zip", leave_out=("stop_times.txt",)))
        with self.assertRaisesRegex(tt.FeedError, "neither calendar"):
            tt.Feed(builder.write(self.dir / "nodates.zip",
                                  leave_out=("calendar.txt", "calendar_dates.txt")))


class CommandLine(FeedCase):
    def run_main(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tt.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def feed_path(self) -> str:
        builder = FeedBuilder()
        builder.station("A", "Alfa").station("B", "Beta").station("C", "Gama")
        builder.trip("T1", [("A_1", "08:00"), ("B_1", "09:00")])
        builder.trip("T2", [("A_1", "08:00"), ("C_1", "09:30")], service="WEEKDAY")
        return builder.write(self.dir / "feed.zip")

    def test_csv_has_one_row_per_station(self):
        target = self.dir / "table.csv"
        code, out, _ = self.run_main("--gtfs", self.feed_path(), "--date", "2026-12-05",
                                     "--from", "Alfa", "--to", "Beta", "--to", "Gama",
                                     "--csv", str(target))
        self.assertEqual(code, 0)
        self.assertIn("Beta: 60 min", out)
        self.assertIn("direct: 60 min", out)
        self.assertIn("Gama: not reached (calls that day: 0)", out)
        with target.open(encoding="utf-8", newline="") as handle:
            rows = {row["station"]: row for row in csv.DictReader(handle)}
        self.assertEqual(sorted(rows), ["Alfa", "Beta", "Gama"])
        self.assertEqual(rows["Beta"]["fastest_min"], "60.0")
        self.assertEqual(rows["Beta"]["direct_min"], "60.0")
        self.assertEqual(rows["Beta"]["changes"], "0")
        self.assertEqual(rows["Beta"]["calls_that_day"], "1")
        self.assertEqual((rows["Gama"]["fastest_min"], rows["Gama"]["calls_that_day"]), ("", "0"))

    def test_errors_end_with_code_2(self):
        path = self.feed_path()
        code, _, err = self.run_main("--gtfs", path, "--date", "2026-12-05", "--from", "Omega")
        self.assertEqual(code, 2)
        self.assertIn("no station named", err)
        code, _, err = self.run_main("--gtfs", path, "--date", "2027-03-06", "--from", "Alfa")
        self.assertEqual(code, 2)
        self.assertIn("no service on 2027-03-06", err)
        code, _, err = self.run_main("--gtfs", path, "--date", "2026-12-05")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
