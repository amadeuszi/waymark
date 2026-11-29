"""The town checks that fill the check sheet (check_towns.py), without the network."""

from __future__ import annotations

import unittest

from evals.gate1 import check_towns as ct

QUERY = {
    "id": "q01", "start_city": "Kraków", "start_station": "Kraków Główny",
    "limits": [
        {"type": "place"},
        {"type": "no_car", "station_within_km": 2.0},
        {"type": "train_time", "max_minutes": 120, "passes_up_to_minutes": 130},
    ],
}


def station(name, lat, lon, calls=10, minutes="90.0"):
    return {"station": name, "lat": str(lat), "lon": str(lon), "calls_that_day": str(calls),
            "fastest_min": minutes, "departure": "08:00", "arrival": "09:30", "changes": "0",
            "uses_bus": "no", "legs": "08:00 A > 09:30 B [IC 1]"}


def place(lat, lon, name="Testowo"):
    return {"id": 1, "lat": lat, "lon": lon, "tags": {"name": name, "place": "town"}}


class Helpers(unittest.TestCase):
    def setUp(self):
        ct.QUERIES.update(test_date="2026-12-05", window="07:00-10:00")

    def test_distance_of_one_hundredth_of_a_degree_of_latitude(self):
        self.assertAlmostEqual(ct.km_between(50.0, 20.0, 50.01, 20.0), 1.112, places=2)

    def test_gauge_under_the_standard_gauge(self):
        self.assertTrue(ct.gauge_under("750", 1435))
        self.assertTrue(ct.gauge_under("600;750", 1435))
        self.assertFalse(ct.gauge_under("1435", 1435))
        self.assertFalse(ct.gauge_under("", 1435))

    def test_a_station_without_calls_that_day_does_not_count(self):
        near = ct.stations_near([station("A", 50.0, 20.0, calls=0)], 50.0, 20.0, 2.0)
        self.assertEqual(near, [])

    def test_station_within_2_km_and_fast_enough_passes(self):
        cells = ct.judge(QUERY, place(50.0, 20.0), [station("A", 50.01, 20.0, minutes="129.0")])
        self.assertEqual(cells["no_car"][0], "pass")
        self.assertEqual(cells["train_time"][0], "pass")

    def test_more_than_the_tolerance_breaks_the_train_limit(self):
        cells = ct.judge(QUERY, place(50.0, 20.0), [station("A", 50.01, 20.0, minutes="131.0")])
        self.assertEqual(cells["train_time"][0], "break")

    def test_the_fastest_of_the_towns_stations_counts(self):
        stations = [station("A", 50.01, 20.0, minutes="140.0"), station("B", 50.0, 20.01, minutes="100.0")]
        cells = ct.judge(QUERY, place(50.0, 20.0), stations)
        self.assertEqual(cells["train_time"][0], "pass")
        self.assertIn("to B", cells["train_time"][1])

    def test_no_station_within_2_km_breaks_both_limits(self):
        cells = ct.judge(QUERY, place(50.0, 20.0), [station("A", 50.03, 20.0)])  # 3.3 km
        self.assertEqual(cells["no_car"][0], "break")
        self.assertEqual(cells["train_time"][0], "break")

    def test_a_station_not_reached_in_the_window_breaks_the_train_limit(self):
        cells = ct.judge(QUERY, place(50.0, 20.0), [station("A", 50.01, 20.0, minutes="")])
        self.assertEqual(cells["no_car"][0], "pass")
        self.assertEqual(cells["train_time"][0], "break")

    def test_the_start_city_passes_its_train_limits(self):
        cells = ct.judge(QUERY, place(50.0, 20.0, name="Kraków"), [])
        self.assertEqual((cells["no_car"][0], cells["train_time"][0]), ("pass", "pass"))

    def test_a_place_that_does_not_exist_breaks_only_the_place_limit(self):
        row = {"place": "unknown", "no_car": "unknown", "train_time": "unknown", "fit": "unknown"}
        ct.no_place(row, "no such place", "OSM")
        self.assertEqual(row["place"], "break")
        self.assertEqual((row["no_car"], row["train_time"], row["fit"]), ("n/a", "n/a", "n/a"))

    def test_the_castle_rule_leaves_out_manor_houses(self):
        keep = ct.FIT["q01"]["keep"]
        self.assertTrue(keep({"historic": "castle", "ruins": "yes"}))
        self.assertFalse(keep({"historic": "castle", "castle_type": "manor"}))


if __name__ == "__main__":
    unittest.main()
