"""The 18 dev items say what gate 1 says: the same limits, Overpass filters and keep/drop verdicts.

Gate 1 has its fit rules in code (FIT in check_towns.py), for its 12 main and 6 reserve questions;
each item's match must give FIT's verdict on every tag set in POOL, not only on its own examples, so
a rule that is too broad or too narrow shows up. Where gate 1 needs one object of several kinds in
range (r04: a beach and a coastline, its `all_of`), the item's all_of parts must give gate 1's
verdict on every set of kept objects drawn from POOL. The reserve rules are also checked against
the `decided_by` text of queries.json.
"""

from __future__ import annotations

import itertools
import json
import unittest

from evals.dataset import convert_gate1
from evals.dataset.fit_rule import fit_matches, missing_parts
from evals.dataset.load import load_split
from evals.gate1.check_towns import FIT

QUERIES = json.loads(convert_gate1.QUERIES_PATH.read_text(encoding="utf-8"))
GATE1 = {q["id"]: q for q in QUERIES["queries"] + QUERIES["reserve"]}
ITEMS = {item["origin"].split(":")[1]: item for item in load_split("dev")}

# Per question: tag sets the rule keeps, then tag sets it drops (edge cases included).
CASES: dict[str, tuple[list[dict], list[dict]]] = {
    "q01": ([{"historic": "castle"}, {"historic": "castle", "castle_type": "defensive", "ruins": "yes"}],
            [{"historic": "castle", "castle_type": "manor"}, {"historic": "manor"}, {}]),
    "q02": ([{"heritage:operator": "whc"}, {"heritage:operator": "nid;whc", "heritage": "1"}],
            [{"heritage:operator": "nid"}, {"heritage:operator": "whcx"}, {}]),
    "q03": ([{"leisure": "water_park"}, {"amenity": "public_bath", "bath:type": "thermal"}],
            [{"leisure": "sports_centre", "sport": "swimming"}, {"amenity": "spa"}]),
    "q04": ([{"boundary": "national_park"}, {"boundary": "protected_area", "protect_class": "2"}],
            [{"boundary": "protected_area", "protect_class": "5"}, {"leisure": "nature_reserve"}]),
    "q05": ([{"barrier": "city_wall"}, {"historic": "citywalls"}],
            [{"barrier": "wall"}, {"historic": "city_gate"}]),
    "q06": ([{"man_made": "tower", "tower:type": "observation"}],
            [{"man_made": "tower", "tower:type": "communication"}, {"tower:type": "observation"},
             {"man_made": "tower"}]),
    "q07": ([{"railway": "narrow_gauge"}, {"railway": "preserved", "gauge": "750"},
             {"railway": "preserved", "gauge": "1435;600"}],
            [{"railway": "preserved", "gauge": "1435"}, {"railway": "preserved"}, {"railway": "rail", "gauge": "750"},
             {"railway": "preserved", "gauge": "standard"}, {"railway": "preserved", "gauge": "762.5"},
             {"railway": "preserved", "gauge": "1000.0"}]),
    "q08": ([{"natural": "water", "water": "lake", "name": "Gopło"},
             {"natural": "water", "water": "reservoir", "name": "Zalew Zegrzyński"},
             {"natural": "water", "name": "Jezioro Lednickie"}, {"natural": "water", "name": "zalew Sulejowski"}],
            [{"natural": "water", "water": "lake"}, {"natural": "water", "water": "river", "name": "Warta"},
             {"natural": "water", "water": "pond", "name": "Jezioro Małe"}, {"natural": "water", "name": "Staw"},
             {"natural": "wetland", "name": "Jezioro"}, {"natural": "water", "water": "lake", "name": ""},
             {"natural": "water", "water": "", "name": "Jezioro Głębokie"}]),
    "q09": ([{"man_made": "lighthouse"}], [{"man_made": "beacon"}, {"seamark:type": "light_minor"}]),
    "q10": ([{"historic": "castle", "ruins": "yes"}], [{"historic": "castle", "castle_type": "manor"}]),
    "q11": ([{"aerialway": "chair_lift"}, {"aerialway": "gondola"}, {"aerialway": "cable_car"},
             {"aerialway": "mixed_lift"}],
            [{"aerialway": "drag_lift"}, {"aerialway": "t-bar"}, {"aerialway": "station"}, {}]),
    "q12": ([{"tourism": "zoo"}, {"tourism": "zoo", "zoo": "petting_zoo"}], [{"tourism": "aquarium"}]),
    "r01": ([{"aerialway": "drag_lift"}, {"aerialway": "t-bar"}, {"aerialway": "magic_carpet"},
             {"aerialway": "chair_lift"}],
            [{"aerialway": "station"}, {"aerialway": "pylon"}, {"piste:type": "downhill"}]),
    "r02": ([{"waterway": "waterfall"}], [{"waterway": "weir"}, {"natural": "waterfall"}]),
    "r03": ([{"leisure": "water_park"}], [{"amenity": "public_bath"}, {"leisure": "swimming_pool"}]),
    "r04": ([{"natural": "beach"}, {"natural": "beach", "surface": "sand"}, {"natural": "coastline"}],
            [{"leisure": "beach_resort"}, {"natural": "sand"}, {"natural": "water", "water": "lake"}]),
    "r05": ([{"route": "hiking"}, {"route": "foot"}], [{"route": "bicycle"}, {"route": "ski"}]),
    "r06": ([{"historic": "castle"}, {"historic": "castle", "castle_type": "palace"},
             {"historic": "castle", "castle_type": "stately"}, {"historic": "palace"}, {"building": "palace"}],
            [{"historic": "castle", "castle_type": "manor"}, {"historic": "palace", "castle_type": "manor"},
             {"building": "palace", "castle_type": "manor"}, {"historic": "manor"}]),
}
POOL = [tags for keep, drop in CASES.values() for tags in keep + drop]


class LimitsTest(unittest.TestCase):
    def test_all_18_items_are_compared(self):
        self.assertEqual(sorted(ITEMS), sorted(GATE1))
        self.assertEqual(sorted(CASES), sorted(GATE1))

    def test_limits_equal_queries_json(self):
        for qid, item in ITEMS.items():
            with self.subTest(question=qid):
                self.assertEqual(item["limits"], GATE1[qid]["limits"])

    def test_start_and_fit_text_equal_queries_json(self):
        for qid, item in ITEMS.items():
            with self.subTest(question=qid):
                gate1 = GATE1[qid]
                self.assertEqual(item["start"], {"city": gate1["start_city"], "station": gate1["start_station"]})
                for field in ("what", "source", "within_km", "where"):
                    self.assertEqual(item["fit"][field], gate1["fit"][field], field)


class FitTest(unittest.TestCase):
    def test_overpass_filters_equal_gate1(self):
        for qid, rule in FIT.items():
            with self.subTest(question=qid):
                if rule.get("park"):
                    self.assertNotIn("osm", ITEMS[qid]["fit"])
                else:
                    self.assertEqual(ITEMS[qid]["fit"]["osm"]["filters"], rule["filters"])

    def test_lookups_stand_for_gate1_code(self):
        for qid, rule in FIT.items():
            with self.subTest(question=qid):
                expected = "national_park" if rule.get("park") else "world_heritage" if rule.get("wikidata_whs") else None
                self.assertEqual(ITEMS[qid]["fit"].get("lookup"), expected)
        for qid in ("r01", "r02", "r03", "r04", "r05", "r06"):
            self.assertNotIn("lookup", ITEMS[qid]["fit"])

    def test_match_gives_gate1s_verdict_on_every_tag_set(self):
        for qid, rule in FIT.items():
            if rule.get("park"):
                continue  # q04: the national_park lookup runs gate 1's own check
            match = ITEMS[qid]["fit"]["osm"]["match"]
            for tags in POOL:
                with self.subTest(question=qid, tags=tags):
                    self.assertEqual(fit_matches(match, tags), rule["keep"](tags))

    def test_all_of_parts_give_gate1s_verdict_on_every_set_of_kept_objects(self):
        """Gate 1 empties a place's found objects when one of its all_of groups has none (fit_objects)."""
        with_parts = {qid for qid, rule in FIT.items() if rule.get("all_of")}
        self.assertEqual(with_parts, {qid for qid, item in ITEMS.items() if "all_of" in item["fit"].get("osm", {})})
        self.assertEqual(with_parts, {"r04"})
        for qid in sorted(with_parts):
            groups, osm = FIT[qid]["all_of"], ITEMS[qid]["fit"]["osm"]
            self.assertEqual([part["what"] for part in osm["all_of"]], list(groups), "the same parts, in order")
            kept = [tags for tags in POOL if FIT[qid]["keep"](tags)]
            for size in range(len(kept) + 1):
                for objects in itertools.combinations(kept, size):
                    gate1_missing = [name for name, test in groups.items() if not any(test(t) for t in objects)]
                    with self.subTest(question=qid, objects=objects):
                        self.assertEqual(missing_parts(osm["all_of"], objects), gate1_missing)

    def test_each_question_keeps_and_drops_its_own_cases(self):
        for qid, (keep, drop) in CASES.items():
            fit = ITEMS[qid]["fit"]
            if "osm" not in fit:
                for tags in keep + drop:  # q04: the cases are gate 1's own verdicts
                    with self.subTest(question=qid, tags=tags):
                        self.assertEqual(FIT[qid]["keep"](tags), tags in keep)
                continue
            for tags in keep:
                with self.subTest(question=qid, keeps=tags):
                    self.assertTrue(fit_matches(fit["osm"]["match"], tags))
            for tags in drop:
                with self.subTest(question=qid, drops=tags):
                    self.assertFalse(fit_matches(fit["osm"]["match"], tags))

    def test_reserve_rules_use_the_tags_gate1_named(self):
        for qid in ("r01", "r02", "r03", "r04", "r05", "r06"):
            decided_by = GATE1[qid]["fit"]["decided_by"]
            osm = ITEMS[qid]["fit"]["osm"]
            matches = [osm["match"]] + [part["match"] for part in osm.get("all_of", [])]
            for one in [one for match in matches for one in (match if isinstance(match, list) else [match])]:
                for key, condition in one.items():
                    values = [condition] if isinstance(condition, str) else condition.get("in", [])
                    for value in values:
                        with self.subTest(question=qid, tag=f"{key}={value}"):
                            self.assertTrue(f"{key}={value}" in decided_by or value in decided_by)

    def test_filters_fetch_what_the_match_keeps(self):
        """Every tag value a match needs appears in one of the item's own Overpass filters."""
        for qid, item in ITEMS.items():
            if "osm" not in item["fit"]:
                continue
            filters = " ".join(item["fit"]["osm"]["filters"])
            match = item["fit"]["osm"]["match"]
            for one in match if isinstance(match, list) else [match]:
                first_key, first = next(iter(one.items()))
                if isinstance(first, str):
                    values = [first]
                else:
                    values = first.get("in") or ([first["has"]] if "has" in first else [])
                for value in values:
                    with self.subTest(question=qid, tag=f"{first_key}={value}"):
                        self.assertIn(first_key, filters)
                        self.assertIn(value, filters)


if __name__ == "__main__":
    unittest.main()
