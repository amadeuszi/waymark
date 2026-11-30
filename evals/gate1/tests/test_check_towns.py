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


# ---- the other main questions -------------------------------------------------------------

DIRECT = {  # like q06: direct train, 1.5 h, stations within 5.0 km
    "id": "q06", "start_city": "Wrocław", "start_station": "Wrocław Główny",
    "limits": [
        {"type": "place"},
        {"type": "direct_train"},
        {"type": "train_time", "max_minutes": 90, "passes_up_to_minutes": 100, "direct_only": True,
         "station_within_km": 5.0},
    ],
}
ADMIN = {  # like q05: in Dolnośląskie, under 20,000 residents, 2 h, stations within 5.0 km
    "id": "q05", "start_city": "Wrocław", "start_station": "Wrocław Główny",
    "limits": [
        {"type": "place"},
        {"type": "region", "name": "Dolnośląskie"},
        {"type": "population", "under": 20000},
        {"type": "train_time", "max_minutes": 120, "passes_up_to_minutes": 130, "direct_only": False,
         "station_within_km": 5.0},
    ],
}


def direct_station(name, lat, lon, direct="85.0", fastest="60.0"):
    row = station(name, lat, lon, minutes=fastest)
    row.update(direct_min=direct, direct_departure="08:10" if direct else "",
               direct_arrival="09:35" if direct else "", direct_train="IC 6101" if direct else "")
    return row


def sheet_row(query="q05"):
    row = {column: "" for column in ct.CELLS}
    row.update({f"{c}_{s}": "" for c in ct.CELLS for s in ("value", "source")})
    row.update(system="app_chatgpt", query=query, set="main", listed_as="Testowo", town="Testowo",
               counted="yes", recheck="", note="")
    for column in ct.CELLS:
        row[column] = "unknown" if column in ("place", "region", "population", "train_time", "fit") \
            else "n/a"
    return row


def wikidata_claim(amount, date=None, rank="normal"):
    claim = {"rank": rank, "mainsnak": {"snaktype": "value",
                                        "datavalue": {"value": {"amount": f"+{amount}"}}}}
    if date:
        claim["qualifiers"] = {"P585": [{"datavalue": {"value": {"time": f"+{date}T00:00:00Z"}}}]}
    return claim


class StationTables(unittest.TestCase):
    def test_each_question_uses_the_table_of_its_start_station(self):
        queries = {"api_queries": ["q01", "q04"], "queries": [
            {"id": "q01", "start_station": "Kraków Główny"}, {"id": "q02", "start_station": "Kraków Główny"},
            {"id": "q04", "start_station": "Wrocław Główny"}, {"id": "q05", "start_station": "Wrocław Główny"}]}
        self.assertEqual(ct.station_table_id("q02", queries), "q01")
        self.assertEqual(ct.station_table_id("q05", queries), "q04")
        self.assertEqual(ct.station_table_id("q04", queries), "q04")

    def test_the_real_questions_all_have_a_table(self):
        import json
        queries = json.loads(ct.QUERIES_PATH.read_text(encoding="utf-8"))
        tables = {q["id"]: ct.station_table_id(q["id"], queries) for q in queries["queries"]}
        self.assertEqual(tables, {"q01": "q01", "q02": "q01", "q03": "q01", "q04": "q04", "q05": "q04",
                                  "q06": "q04", "q07": "q07", "q08": "q07", "q09": "q09", "q10": "q09",
                                  "q11": "q11", "q12": "q11"})


class DirectTrain(unittest.TestCase):
    def setUp(self):
        ct.QUERIES.update(test_date="2026-12-05", window="07:00-10:00")

    def test_a_direct_train_within_the_limit_passes_both_cells(self):
        cells = ct.judge(DIRECT, place(50.0, 20.0), [direct_station("A", 50.01, 20.0, direct="99.0")])
        self.assertEqual((cells["direct_train"][0], cells["train_time"][0]), ("pass", "pass"))
        self.assertNotIn("no_car", cells)
        self.assertIn("IC 6101", cells["direct_train"][1])

    def test_no_direct_train_breaks_both_cells_even_with_a_fast_change(self):
        cells = ct.judge(DIRECT, place(50.0, 20.0), [direct_station("A", 50.01, 20.0, direct="", fastest="40.0")])
        self.assertEqual((cells["direct_train"][0], cells["train_time"][0]), ("break", "break"))
        self.assertIn("no direct train", cells["direct_train"][1])

    def test_the_direct_trains_own_time_is_held_against_the_limit(self):
        cells = ct.judge(DIRECT, place(50.0, 20.0), [direct_station("A", 50.01, 20.0, direct="101.0",
                                                                    fastest="50.0")])
        self.assertEqual((cells["direct_train"][0], cells["train_time"][0]), ("pass", "break"))

    def test_the_fastest_direct_train_of_the_towns_stations_counts(self):
        stations = [direct_station("A", 50.01, 20.0, direct="120.0"), direct_station("B", 50.0, 20.01, direct="95.0")]
        cells = ct.judge(DIRECT, place(50.0, 20.0), stations)
        self.assertEqual(cells["train_time"][0], "pass")
        self.assertIn("direct to B", cells["train_time"][1])

    def test_a_station_4_km_away_counts_when_the_question_has_no_no_car_limit(self):
        cells = ct.judge(DIRECT, place(50.0, 20.0), [direct_station("A", 50.036, 20.0)])  # 4.0 km
        self.assertEqual(cells["direct_train"][0], "pass")
        cells = ct.judge(DIRECT, place(50.0, 20.0), [direct_station("A", 50.054, 20.0)])  # 6.0 km
        self.assertEqual((cells["direct_train"][0], cells["train_time"][0]), ("break", "break"))
        self.assertIn("no station in range", cells["train_time"][1])

    def test_the_start_city_passes_the_direct_train_too(self):
        cells = ct.judge(DIRECT, place(51.1, 17.0, name="Wrocław"), [])
        self.assertEqual((cells["direct_train"][0], cells["train_time"][0]), ("pass", "pass"))

    def test_without_a_no_car_limit_the_fastest_journey_within_5_km_counts(self):
        cells = ct.judge(ADMIN, place(50.0, 20.0), [station("A", 50.036, 20.0, minutes="125.0")])
        self.assertEqual(cells, {"train_time": cells["train_time"]})
        self.assertEqual(cells["train_time"][0], "pass")


class Region(unittest.TestCase):
    PLACE = {"id": 7, "lat": 54.0, "lon": 18.0, "tags": {"name": "Testowo"}}

    def test_the_named_voivodeship_passes(self):
        self.assertEqual(ct.region_cell(["województwo pomorskie"], "Pomorskie", self.PLACE)[0], "pass")
        self.assertEqual(ct.region_cell(["Województwo Dolnośląskie"], "Dolnośląskie", self.PLACE)[0], "pass")

    def test_a_name_that_only_contains_the_region_breaks(self):
        cell = ct.region_cell(["województwo zachodniopomorskie"], "Pomorskie", self.PLACE)
        self.assertEqual(cell[0], "break")
        self.assertEqual(cell[1], "województwo zachodniopomorskie")

    def test_no_voivodeship_found_is_left_unknown(self):
        self.assertEqual(ct.region_cell([], "Pomorskie", self.PLACE)[0], "unknown")


class Population(unittest.TestCase):
    def test_the_latest_value_by_its_point_in_time_wins(self):
        entity = {"claims": {"P1082": [wikidata_claim(21000, "2011-03-31", rank="preferred"),
                                       wikidata_claim(19500, "2021-12-31"),
                                       wikidata_claim(20500, "2016-12-31")]}}
        self.assertEqual(ct.latest_population(entity), (19500, "2021-12-31"))

    def test_a_tie_on_the_date_goes_to_the_preferred_rank_and_deprecated_is_skipped(self):
        entity = {"claims": {"P1082": [wikidata_claim(100, "2021-12-31"),
                                       wikidata_claim(200, "2021-12-31", rank="preferred"),
                                       wikidata_claim(300, "2024-12-31", rank="deprecated")]}}
        self.assertEqual(ct.latest_population(entity), (200, "2021-12-31"))

    def test_a_dated_value_beats_an_undated_one(self):
        entity = {"claims": {"P1082": [wikidata_claim(5000, rank="preferred"), wikidata_claim(4000, "2020-01-01")]}}
        self.assertEqual(ct.latest_population(entity), (4000, "2020-01-01"))

    def _cell(self, amount, under):
        original = ct.fetch_json
        ct.fetch_json = lambda url, key: {"entities": {"Q1": {"claims": {"P1082": [
            wikidata_claim(amount, "2021-12-31")]}}}}
        try:
            return ct.population_cell({"id": 1, "tags": {"wikidata": "Q1"}}, under)
        finally:
            ct.fetch_json = original

    def test_under_means_strictly_under(self):
        self.assertEqual(self._cell(19999, 20000)[0], "pass")
        self.assertEqual(self._cell(20000, 20000)[0], "break")

    def test_a_place_node_without_a_wikidata_link_is_left_unknown(self):
        self.assertEqual(ct.population_cell({"id": 1, "tags": {}}, 20000)[0], "unknown")


class SeveralPlaces(unittest.TestCase):
    """README odd cases: a shared name takes the place that does best against the limits."""

    def setUp(self):
        ct.QUERIES.update(test_date="2026-12-05", window="07:00-10:00")
        self.fit_calls = []

    def candidate(self, node_id, lat, kind="village"):
        return {"id": node_id, "lat": lat, "lon": 20.0, "tags": {"name": "Testowo", "place": kind}}

    def fit_of(self, fits):
        def fit(query_id, place):
            self.fit_calls.append(place["id"])
            return (fits.get(place["id"], "no"), "", "test")
        return fit

    def test_far_candidates_are_dropped_before_the_slow_fit_lookup(self):
        near, far = self.candidate(1, 50.0, "town"), self.candidate(2, 53.0, "town")
        stations = [station("A", 50.01, 20.0)]
        best, others = ct.pick_place(QUERY, [far, near], stations, fit_of=self.fit_of({}))
        self.assertEqual(best["place"]["id"], 1)
        self.assertEqual(self.fit_calls, [1])  # the far one breaks 2 limits: never looked up
        self.assertIn("node/2", others[0])

    def test_a_fit_beats_a_bigger_place_among_equals(self):
        town, village = self.candidate(5, 50.0, "town"), self.candidate(3, 50.001, "village")
        stations = [station("A", 50.01, 20.0)]
        best, _ = ct.pick_place(QUERY, [village, town], stations, fit_of=self.fit_of({3: "yes"}))
        self.assertEqual(best["place"]["id"], 3)
        self.assertEqual(self.fit_calls, [5, 3])  # town first (bigger), then the village

    def test_the_lookups_stop_at_the_first_fit(self):
        city, town = self.candidate(9, 50.0, "city"), self.candidate(4, 50.001, "town")
        stations = [station("A", 50.01, 20.0)]
        best, _ = ct.pick_place(QUERY, [town, city], stations, fit_of=self.fit_of({9: "yes", 4: "yes"}))
        self.assertEqual(best["place"]["id"], 9)
        self.assertEqual(self.fit_calls, [9])

    def test_admin_limits_are_looked_up_only_for_candidates_that_can_still_win(self):
        a, b = self.candidate(1, 50.0, "town"), self.candidate(2, 50.001, "town")
        stations = [station("A", 50.01, 20.0)]
        admin = {1: {"region": ("break", "", "t"), "population": ("pass", "", "t")},
                 2: {"region": ("pass", "", "t"), "population": ("pass", "", "t")}}
        best, others = ct.pick_place(ADMIN, [a, b], stations, fit_of=self.fit_of({}),
                                     admin_of=lambda query, p: admin[p["id"]])
        self.assertEqual(best["place"]["id"], 2)
        self.assertEqual(self.fit_calls, [2])
        self.assertIn("1 broken (rail and admin)", others[0])


class Rows(unittest.TestCase):
    def setUp(self):
        ct.QUERIES.update(test_date="2026-12-05", window="07:00-10:00")

    def test_a_row_with_any_unknown_cell_is_undecided(self):
        row = sheet_row()
        self.assertTrue(ct.undecided(row))
        for column in ("place", "region", "population", "train_time", "fit"):
            row[column] = "pass" if column != "fit" else "yes"
        self.assertFalse(ct.undecided(row))
        row["population"] = "unknown"
        self.assertTrue(ct.undecided(row))

    def test_a_place_that_does_not_exist_sets_every_other_cell_to_n_a(self):
        row = sheet_row()
        ct.no_place(row, "no such place", "OSM")
        self.assertEqual({row[c] for c in ct.CELLS[1:]}, {"n/a"})
        self.assertEqual(row["place"], "break")

    def test_decide_row_writes_the_admin_cells_and_names_each_failure(self):
        row = sheet_row()
        cells = {"train_time": ("pass", "60 min to A", "t"),
                 "region": ("break", "województwo opolskie", "t"),
                 "population": ("break", "25,000 (2021-12-31), Q1", "t")}
        ct.decide_row(row, ADMIN, place(50.0, 20.0), [], "test", cells=cells, fit=("no", "none", "t"))
        self.assertEqual((row["place"], row["region"], row["population"], row["fit"]),
                         ("pass", "break", "break", "no"))
        self.assertIn("region: not in Dolnośląskie", row["note"])
        self.assertIn("population: 25,000, not under 20,000", row["note"])
        self.assertIn("unfit", row["note"])

    def test_the_note_for_a_slow_direct_train(self):
        row = sheet_row("q06")
        row.update(region="n/a", population="n/a", direct_train="unknown")
        cells = ct.judge(DIRECT, place(50.0, 20.0), [direct_station("A", 50.01, 20.0, direct="140.0")])
        ct.decide_row(row, DIRECT, place(50.0, 20.0), [], "test", cells=cells, fit=("yes", "x", "t"))
        self.assertEqual(row["note"], "train time: 140 min direct to A")

    def test_the_note_flags_a_cell_left_unknown(self):
        row = sheet_row()
        cells = {"train_time": ("pass", "60 min to A", "t"), "region": ("pass", "x", "t"),
                 "population": ("unknown", "no wikidata tag", "")}
        ct.decide_row(row, ADMIN, place(50.0, 20.0), [], "test", cells=cells, fit=("yes", "x", "t"))
        self.assertEqual(row["note"], "unknown: population (settle by hand)")


class FitRules(unittest.TestCase):
    def test_the_lake_rule(self):
        keep = ct.FIT["q08"]["keep"]
        self.assertTrue(keep({"natural": "water", "water": "lake", "name": "Jezioro Testowe"}))
        self.assertTrue(keep({"natural": "water", "water": "reservoir", "name": "Zbiornik"}))
        self.assertTrue(keep({"natural": "water", "name": "Zalew Testowy"}))
        self.assertFalse(keep({"natural": "water", "water": "river", "name": "Jezioro?"}))
        self.assertFalse(keep({"natural": "water", "water": "lake"}))  # no name
        self.assertFalse(keep({"natural": "water", "name": "Staw"}))

    def test_the_world_heritage_tag_may_be_one_of_several_operators(self):
        keep = ct.FIT["q02"]["keep"]
        self.assertTrue(keep({"heritage:operator": "whc"}))
        self.assertTrue(keep({"heritage:operator": "nid; whc"}))
        self.assertFalse(keep({"heritage:operator": "nid"}))

    def test_the_world_heritage_items_keep_only_those_round_poland(self):
        original = ct.fetch_json
        ct.fetch_json = lambda url, key: {"results": {"bindings": [
            {"item": {"value": "http://www.wikidata.org/entity/Q1"}, "itemLabel": {"value": "Mine"},
             "coord": {"value": "Point(20.05 49.98)"}},
            {"item": {"value": "http://www.wikidata.org/entity/Q2"}, "itemLabel": {"value": "Far"},
             "coord": {"value": "Point(2.29 48.86)"}}]}}
        try:
            items = ct.whs_items()
        finally:
            ct.fetch_json = original
        self.assertEqual([(i["id"], i["lat"], i["lon"]) for i in items], [("Q1", 49.98, 20.05)])


# ---- the 6 reserve questions --------------------------------------------------------------

def real_queries() -> dict:
    import json
    return json.loads(ct.QUERIES_PATH.read_text(encoding="utf-8"))


def reserve(query_id: str) -> dict:
    return next(q for q in real_queries()["reserve"] if q["id"] == query_id)


class ReserveFitRules(unittest.TestCase):
    """Each reserve fit rule is the "decided_by" text of queries.json, read as it stands."""

    def test_every_reserve_question_has_a_rule_and_the_3_km_radius_the_code_uses(self):
        for query in real_queries()["reserve"]:
            self.assertIn(query["id"], ct.FIT)
            self.assertEqual(query["fit"]["within_km"], 3.0, query["id"])

    def test_r01_takes_exactly_the_lift_types_queries_json_names(self):
        text = reserve("r01")["fit"]["decided_by"]
        self.assertTrue(text.startswith("an OSM way tagged aerialway="))
        named = tuple(text.split("aerialway=", 1)[1].replace(" or ", ", ").split(", "))
        self.assertEqual(named, ct.SKI_LIFTS)
        keep = ct.FIT["r01"]["keep"]
        for lift in named:
            self.assertTrue(keep({"aerialway": lift}), lift)
        for other in ("station", "pylon", "zip_line", "goods"):
            self.assertFalse(keep({"aerialway": other}), other)
        self.assertTrue(ct.FIT["r01"]["filters"][0].startswith("way{where}"))  # "an OSM way"

    def test_r02_waterfall(self):
        self.assertIn("waterway=waterfall", reserve("r02")["fit"]["decided_by"])
        keep = ct.FIT["r02"]["keep"]
        self.assertTrue(keep({"waterway": "waterfall"}))
        self.assertFalse(keep({"waterway": "river"}))

    def test_r03_water_park_only_no_public_bath_unlike_q03(self):
        self.assertEqual(reserve("r03")["fit"]["decided_by"], "an OSM object tagged leisure=water_park")
        keep = ct.FIT["r03"]["keep"]
        self.assertTrue(keep({"leisure": "water_park"}))
        self.assertFalse(keep({"amenity": "public_bath"}))
        self.assertFalse(keep({"leisure": "sports_centre", "sport": "swimming"}))

    def test_r05_hiking_or_foot_route_relations(self):
        self.assertIn("route=hiking or route=foot", reserve("r05")["fit"]["decided_by"])
        keep = ct.FIT["r05"]["keep"]
        self.assertTrue(keep({"type": "route", "route": "hiking"}))
        self.assertTrue(keep({"type": "route", "route": "foot"}))
        self.assertFalse(keep({"type": "route", "route": "bicycle"}))
        self.assertTrue(ct.FIT["r05"]["filters"][0].startswith("rel{where}"))  # a route relation

    def test_r06_castle_or_palace_but_never_a_manor(self):
        text = reserve("r06")["fit"]["decided_by"]
        for tag in ("historic=castle", "castle_type=palace", "castle_type=stately", "historic=palace",
                    "building=palace", "castle_type is not manor"):
            self.assertIn(tag, text)
        keep = ct.FIT["r06"]["keep"]
        self.assertTrue(keep({"historic": "castle", "ruins": "yes"}))
        self.assertTrue(keep({"historic": "castle", "castle_type": "palace"}))
        self.assertTrue(keep({"historic": "castle", "castle_type": "stately"}))
        self.assertTrue(keep({"historic": "palace"}))
        self.assertTrue(keep({"building": "palace"}))
        self.assertFalse(keep({"building": "palace", "castle_type": "manor"}))
        self.assertFalse(keep({"historic": "castle", "castle_type": "manor"}))
        self.assertFalse(keep({"historic": "manor"}))


class ReserveFitLookups(unittest.TestCase):
    """fit_objects / judge_fit on made-up Overpass answers (r04 needs both kinds, r05 is a route)."""

    def setUp(self):
        self.original = ct.overpass

    def tearDown(self):
        ct.overpass = self.original

    def answer(self, *elements):
        ct.overpass = lambda query: {"elements": [{"type": "area", "id": 3600000001,
                                                   "tags": {"admin_level": "7"}}, *elements]}

    @staticmethod
    def element(kind, number, tags, lat=54.70, lon=18.70):
        return {"type": kind, "id": number, "tags": tags, "center": {"lat": lat, "lon": lon}}

    def test_r04_a_beach_without_a_coastline_is_unfit(self):
        self.answer(self.element("way", 11, {"natural": "beach", "name": "Plaża"}))
        cell = ct.judge_fit("r04", place(54.70, 18.70))
        self.assertEqual(cell[0], "no")
        self.assertIn("no natural=coastline way", cell[1])
        self.assertIn("found only: way/11", cell[1])

    def test_r04_a_beach_and_a_coastline_fit_and_both_are_shown(self):
        self.answer(self.element("way", 11, {"natural": "beach"}),
                    self.element("way", 12, {"natural": "coastline"}),
                    self.element("way", 13, {"natural": "beach"}, lat=54.71))
        cell = ct.judge_fit("r04", place(54.70, 18.70))
        self.assertEqual(cell[0], "yes")
        self.assertIn("way/11", cell[1])
        self.assertIn("way/12", cell[1])
        self.assertIn("(+1 more)", cell[1])

    def test_r05_a_route_counts_by_a_member_in_range_not_by_its_centre(self):
        self.answer(self.element("relation", 21, {"type": "route", "route": "hiking", "name": "Szlak"},
                                 lat=49.90))
        cell = ct.judge_fit("r05", place(50.20, 18.70))
        self.assertEqual(cell[0], "yes")
        self.assertIn("relation/21 Szlak", cell[1])
        self.assertIn("a member within 3.0 km", cell[1])

    def test_r03_a_sports_centre_alone_is_unfit(self):
        self.answer(self.element("way", 31, {"leisure": "sports_centre", "sport": "swimming"}))
        self.assertEqual(ct.judge_fit("r03", place(52.40, 17.07))[0], "no")


class ReserveRows(unittest.TestCase):
    def setUp(self):
        ct.QUERIES.clear()
        ct.QUERIES.update(real_queries())

    def test_each_reserve_question_borrows_the_table_of_its_start_station(self):
        queries = real_queries()
        tables = {q["id"]: ct.station_table_id(q["id"], queries) for q in queries["reserve"]}
        self.assertEqual(tables, {"r01": "q01", "r02": "q04", "r03": "q07", "r04": "q09", "r05": "q11",
                                  "r06": "q07"})
        by_id = {q["id"]: q for q in queries["queries"]}
        for query in queries["reserve"]:  # the same start city and station as the table's question
            table = by_id[tables[query["id"]]]
            self.assertEqual((query["start_city"], query["start_station"]),
                             (table["start_city"], table["start_station"]))

    def test_r01_three_hours_pass_up_to_190_minutes(self):
        query = reserve("r01")
        self.assertEqual(ct.judge(query, place(49.30, 19.95), [station("A", 49.30, 19.96, minutes="190.0")])
                         ["train_time"][0], "pass")
        self.assertEqual(ct.judge(query, place(49.30, 19.95), [station("A", 49.30, 19.96, minutes="190.5")])
                         ["train_time"][0], "break")
        self.assertEqual(ct.station_radius(query), 2.0)

    def test_r04_is_direct_only_with_stations_within_5_km(self):
        query = reserve("r04")
        self.assertTrue(ct.is_direct(query))
        self.assertEqual(ct.station_radius(query), 5.0)
        cells = ct.judge(query, place(54.70, 18.70), [direct_station("A", 54.73, 18.70, direct="125.0")])
        self.assertEqual((cells["direct_train"][0], cells["train_time"][0]), ("pass", "pass"))

    def test_fill_decides_a_reserve_row_from_made_up_facts_and_leaves_decided_rows_alone(self):
        import tempfile
        from pathlib import Path
        from evals.gate1 import score
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        sheet = Path(tmp.name) / "sheet.csv"
        decided = score.new_row("app_chatgpt", "q01", "main", "Ojcowo", ["place", "no_car", "train_time"])
        decided.update(place="pass", no_car="pass", train_time="pass", fit="yes", note="kept as is")
        todo = score.new_row("app_chatgpt", "r06", "reserve", "Testowo", ["place", "no_car", "train_time"])
        score.save_sheet(sheet, [decided, todo])
        before = score.load_sheet(sheet)[0]
        town = {"id": 7, "lat": 52.30, "lon": 16.50, "tags": {"name": "Testowo", "place": "town"}}
        tables_read = []
        patches = {
            "find_places": lambda names: {name: [town] for name in names},
            "load_stations": lambda table: tables_read.append(table) or [station("Testowo", 52.305, 16.50,
                                                                                 minutes="75.0")],
            "overpass": lambda query: {"elements": [
                {"type": "way", "id": 41, "tags": {"historic": "castle", "castle_type": "palace",
                                                   "name": "Pałac"}, "center": {"lat": 52.301, "lon": 16.50}}]},
        }
        originals = {name: getattr(ct, name) for name in patches}
        for name, fake in patches.items():
            setattr(ct, name, fake)
        try:
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                ct.main(["fill", "--sheet", str(sheet)])
        finally:
            for name, original in originals.items():
                setattr(ct, name, original)
        rows = score.load_sheet(sheet)
        self.assertEqual(rows[0], before)  # a decided row is not touched
        row = rows[1]
        self.assertEqual((row["place"], row["no_car"], row["train_time"], row["fit"]),
                         ("pass", "pass", "pass", "yes"))
        self.assertIn("way/41 Pałac", row["fit_value"])
        self.assertIn("historic=palace or building=palace", row["fit_source"])
        self.assertIn("passes up to 130 min", row["train_time_source"])
        self.assertEqual(tables_read, ["q07"])
        self.assertEqual(row["note"], "keeps every limit, fits")


class RateLimit(unittest.TestCase):
    """fetch_json waits out Wikidata's HTTP 429 instead of giving up after a few short waits."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.tmp = tempfile.TemporaryDirectory()
        self.original_dir = ct.CACHE_DIR
        ct.CACHE_DIR = Path(self.tmp.name)
        self.errors = []

    def tearDown(self):
        ct.CACHE_DIR = self.original_dir
        self.tmp.cleanup()
        for error in self.errors:  # an unclosed HTTPError warns when it is collected, maybe in a later test
            error.close()

    def too_many(self, retry_after=None):
        import email.message
        import urllib.error
        headers = email.message.Message()
        if retry_after is not None:
            headers["Retry-After"] = retry_after
        error = urllib.error.HTTPError("https://query.wikidata.org/sparql", 429, "Too Many Requests",
                                       headers, None)
        self.errors.append(error)
        return error

    def opener(self, failures):
        import io
        calls = []

        def fake(request, timeout):
            calls.append(request.full_url)
            if len(calls) <= len(failures):
                raise failures[len(calls) - 1]
            return io.BytesIO(b'{"ok": true}')
        return fake, calls

    def test_a_429_waits_at_least_65_seconds_then_succeeds(self):
        waits = []
        fake, calls = self.opener([self.too_many(), self.too_many("10")])
        answer = ct.fetch_json("https://example.invalid/a", "key a", opener=fake, sleep=waits.append)
        self.assertEqual(answer, {"ok": True})
        self.assertEqual(len(calls), 3)
        self.assertEqual(waits[:2], [65.0, 65.0])  # no header, then a header shorter than the minimum

    def test_a_longer_retry_after_is_followed_but_capped(self):
        waits = []
        fake, _ = self.opener([self.too_many("120"), self.too_many("99999")])
        ct.fetch_json("https://example.invalid/b", "key b", opener=fake, sleep=waits.append)
        self.assertEqual(waits[:2], [120.0, ct.MAX_WAIT])

    def test_the_tries_are_capped_and_the_last_429_is_raised(self):
        import urllib.error
        waits = []
        fake, calls = self.opener([self.too_many() for _ in range(ct.FETCH_TRIES)])
        with self.assertRaises(urllib.error.HTTPError):
            ct.fetch_json("https://example.invalid/c", "key c", opener=fake, sleep=waits.append)
        self.assertEqual(len(calls), ct.FETCH_TRIES)
        self.assertEqual(len(waits), ct.FETCH_TRIES - 1)

    def test_the_answer_is_cached_and_not_fetched_again(self):
        fake, calls = self.opener([])
        ct.fetch_json("https://example.invalid/d", "key d", opener=fake, sleep=lambda s: None)
        ct.fetch_json("https://example.invalid/d", "key d", opener=fake, sleep=lambda s: None)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
