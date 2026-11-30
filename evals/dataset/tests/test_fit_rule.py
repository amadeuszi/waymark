"""Tests for fit_rule: each form of `match` keeps one tag set and drops another; all_of parts."""

from __future__ import annotations

import unittest

from evals.dataset.fit_rule import fit_matches, missing_parts


class FormTest(unittest.TestCase):
    def keeps_and_drops(self, match, keep: dict, drop: dict) -> None:
        self.assertTrue(fit_matches(match, keep), f"{match!r} should keep {keep!r}")
        self.assertFalse(fit_matches(match, drop), f"{match!r} should drop {drop!r}")

    def test_equals(self):
        self.keeps_and_drops({"historic": "castle"}, {"historic": "castle"}, {"historic": "manor"})
        self.assertFalse(fit_matches({"historic": "castle"}, {}), "a missing tag is not equal")

    def test_not(self):
        match = {"castle_type": {"not": "manor"}}
        self.keeps_and_drops(match, {"castle_type": "defensive"}, {"castle_type": "manor"})
        self.assertTrue(fit_matches(match, {}), "a missing tag is not the value")

    def test_in(self):
        match = {"aerialway": {"in": ["chair_lift", "gondola", "cable_car", "mixed_lift"]}}
        self.keeps_and_drops(match, {"aerialway": "gondola"}, {"aerialway": "drag_lift"})
        self.assertFalse(fit_matches(match, {}))

    def test_has(self):
        match = {"heritage:operator": {"has": "whc"}}
        self.keeps_and_drops(match, {"heritage:operator": "nid; whc"}, {"heritage:operator": "nid"})
        self.assertFalse(fit_matches(match, {"heritage:operator": "whc-like"}), "a whole part, not a substring")
        self.assertFalse(fit_matches(match, {}))

    def test_below(self):
        match = {"gauge": {"below": 1435}}
        self.keeps_and_drops(match, {"gauge": "750"}, {"gauge": "1435"})
        self.assertTrue(fit_matches(match, {"gauge": "1435;600"}), "the smallest of a list counts")
        self.assertTrue(fit_matches(match, {"gauge": "1435, 600"}), "a comma list too, as gate 1 reads it")
        self.assertFalse(fit_matches({"gauge": {"below": 1000}}, {"gauge": "762.5"}),
                         "whole numbers only, as gate 1's gauge check reads them")
        self.assertFalse(fit_matches(match, {"gauge": "1000.0"}), "1000.0 is not a whole number")
        self.assertTrue(fit_matches(match, {"gauge": "1000.0;750"}), "the whole numbers of a list still count")
        self.assertFalse(fit_matches(match, {"gauge": "-600"}), "a sign is not a digit")
        self.assertFalse(fit_matches(match, {"gauge": "standard"}), "no number, no match")
        self.assertFalse(fit_matches(match, {}))

    def test_missing(self):
        self.keeps_and_drops({"water": {"missing": True}}, {"natural": "water"},
                             {"natural": "water", "water": "river"})
        self.keeps_and_drops({"name": {"missing": False}}, {"name": "Gopło"}, {"natural": "water"})
        self.assertFalse(fit_matches({"name": {"missing": False}}, {"name": ""}),
                         "set means set and not empty, as gate 1's bool(tags.get('name'))")
        self.assertFalse(fit_matches({"water": {"missing": True}}, {"water": ""}),
                         "missing means not set, as gate 1's 'water' not in tags")

    def test_starts(self):
        match = {"name": {"starts": ["Jezioro", "Zalew"]}}
        self.keeps_and_drops(match, {"name": "jezioro Lednickie"}, {"name": "Staw Młyński"})
        self.assertTrue(fit_matches(match, {"name": "ZALEW Sulejowski"}), "case is ignored")
        self.assertFalse(fit_matches(match, {}))

    def test_every_key_of_one_object(self):
        match = {"man_made": "tower", "tower:type": "observation"}
        self.keeps_and_drops(match, {"man_made": "tower", "tower:type": "observation"},
                             {"man_made": "tower", "tower:type": "communication"})

    def test_list_means_any(self):
        match = [{"railway": "narrow_gauge"}, {"railway": "preserved", "gauge": {"below": 1435}}]
        self.keeps_and_drops(match, {"railway": "preserved", "gauge": "600"},
                             {"railway": "preserved", "gauge": "1435"})
        self.assertTrue(fit_matches(match, {"railway": "narrow_gauge"}))


BEACH_AND_COAST = [{"what": "natural=beach area", "match": {"natural": "beach"}},
                   {"what": "natural=coastline way", "match": {"natural": "coastline"}}]


class AllOfTest(unittest.TestCase):
    """all_of: each part must be matched by one of the kept objects (gate 1's r04: beach and coastline)."""

    def test_every_part_there(self):
        kept = [{"natural": "coastline"}, {"natural": "beach", "surface": "sand"}]
        self.assertEqual(missing_parts(BEACH_AND_COAST, kept), [])

    def test_a_part_missing_is_named(self):
        self.assertEqual(missing_parts(BEACH_AND_COAST, [{"natural": "beach"}]), ["natural=coastline way"])
        self.assertEqual(missing_parts(BEACH_AND_COAST, [{"natural": "coastline"}] * 3), ["natural=beach area"])

    def test_nothing_kept_misses_every_part_in_order(self):
        self.assertEqual(missing_parts(BEACH_AND_COAST, []), ["natural=beach area", "natural=coastline way"])

    def test_no_all_of_asks_for_nothing(self):
        self.assertEqual(missing_parts([], [{"natural": "beach"}]), [])
        self.assertEqual(missing_parts([], []), [])

    def test_kept_may_be_a_generator(self):
        kept = (tags for tags in [{"natural": "beach"}, {"natural": "coastline"}])
        self.assertEqual(missing_parts(BEACH_AND_COAST, kept), [])

    def test_a_part_uses_the_full_match_grammar(self):
        parts = [{"what": "a chair lift", "match": {"aerialway": {"in": ["chair_lift", "mixed_lift"]}}},
                 {"what": "a named piste", "match": [{"piste:type": "downhill", "name": {"missing": False}}]}]
        self.assertEqual(missing_parts(parts, [{"aerialway": "mixed_lift"}, {"piste:type": "downhill"}]),
                         ["a named piste"])

    def test_bad_parts_raise_even_when_nothing_is_kept(self):
        for all_of in ({"what": "x", "match": {"a": "b"}},
                       [{"match": {"a": "b"}}],
                       [{"what": "x", "match": {"a": "b"}, "extra": 1}],
                       [{"what": 1, "match": {"a": "b"}}],
                       [{"what": "x", "match": {"a": {"like": "b"}}}],
                       [{"what": "x", "match": {}}]):
            with self.subTest(all_of=all_of), self.assertRaises(ValueError):
                missing_parts(all_of, [])


class SchemaAgreesTest(unittest.TestCase):
    """Every form the matcher reads is one the item schema accepts, and no other."""

    def test_schema_accepts_each_form(self):
        import json
        from pathlib import Path

        from evals.dataset.jsonschema_lite import validate

        schema = json.loads((Path(__file__).resolve().parents[2] / "schema" / "item.schema.json")
                            .read_text(encoding="utf-8"))
        tag_match = {"$ref": "#/$defs/tag_match", "$defs": schema["$defs"]}
        good = {"a": "v", "b": {"not": "v"}, "c": {"in": ["v"]}, "d": {"has": "v"}, "e": {"below": 1},
                "f": {"missing": True}, "g": {"starts": ["v"]}}
        self.assertEqual(validate(good, tag_match), [])
        self.assertTrue(fit_matches(good, {"a": "v", "c": "v", "d": "v", "e": "0", "g": "vv"}))
        for bad in ({"a": {"like": "v"}}, {"a": {"missing": "yes"}}, {"a": {"starts": []}}, {"a": {"in": "v"}},
                    {"a": {"in": [""]}}, {"a": {"has": ""}}, {"a": {"below": "1"}}, {"a": {"below": True}},
                    {"a": {"starts": "v"}}, {"a": {"not": 1}}):
            with self.subTest(bad=bad):
                self.assertTrue(validate(bad, tag_match))
                with self.assertRaises(ValueError):
                    fit_matches(bad, {"a": "v"})

    def test_schema_accepts_all_of_parts_and_no_other_shape(self):
        import json
        from pathlib import Path

        from evals.dataset.jsonschema_lite import validate

        schema = json.loads((Path(__file__).resolve().parents[2] / "schema" / "item.schema.json")
                            .read_text(encoding="utf-8"))
        osm = schema["$defs"]["fit"]["properties"]["osm"]
        osm = {**osm, "$defs": schema["$defs"]}
        filters = ['way{where}["natural"="beach"]', 'way{where}["natural"="coastline"]']
        good = {"filters": filters, "match": {"natural": {"in": ["beach", "coastline"]}}, "all_of": BEACH_AND_COAST}
        self.assertEqual(validate(good, osm), [])
        self.assertEqual(validate({"filters": filters, "match": {"natural": "beach"}}, osm), [], "all_of is optional")
        for bad in (BEACH_AND_COAST[:1], [{"what": "", "match": {"natural": "beach"}}] * 2,
                    [{"match": {"natural": "beach"}}] * 2, [{"what": "a", "match": {"natural": "beach"}, "x": 1}] * 2):
            with self.subTest(bad=bad):
                self.assertTrue(validate({**good, "all_of": bad}, osm))


class BadRuleTest(unittest.TestCase):
    def test_unknown_form_raises(self):
        with self.assertRaisesRegex(ValueError, "unknown match form 'like'"):
            fit_matches({"name": {"like": "Zamek"}}, {"name": "Zamek"})

    def test_two_forms_in_one_condition_raise(self):
        with self.assertRaisesRegex(ValueError, "one form"):
            fit_matches({"gauge": {"below": 1435, "not": "750"}}, {"gauge": "600"})

    def test_a_value_of_the_wrong_type_raises(self):
        """Before this check, {"in": "chair_lift"} matched substrings and {"starts": "Jezioro"} single letters."""
        tags = {"aerialway": "chair", "name": "J", "gauge": "600", "water": "lake", "heritage:operator": "whc"}
        for match in ({"aerialway": {"in": "chair_lift"}}, {"aerialway": {"in": []}}, {"aerialway": {"in": ["a", 1]}},
                      {"name": {"starts": "Jezioro"}}, {"name": {"starts": [""]}}, {"name": {"starts": []}},
                      {"gauge": {"below": "1435"}}, {"gauge": {"below": True}}, {"gauge": {"below": None}},
                      {"water": {"missing": "yes"}}, {"water": {"missing": 0}}, {"water": {"not": 1}},
                      {"heritage:operator": {"has": ["whc"]}}, {"heritage:operator": {"has": ""}}):
            with self.subTest(match=match), self.assertRaisesRegex(ValueError, "needs"):
                fit_matches(match, tags)
            with self.subTest(match=match, tags="none"), self.assertRaisesRegex(ValueError, "needs"):
                fit_matches(match, {})

    def test_the_whole_rule_is_checked_before_any_tag_is_read(self):
        """A bad condition after a key that fails, or in a later list entry, still raises."""
        for match, tags in (({"historic": "castle", "castle_type": {"in": "manor"}}, {}),
                            ([{"historic": "castle"}, {"historic": {"like": "palace"}}], {"historic": "castle"}),
                            ([{"historic": "castle"}, {"historic": {"below": "5"}}], {"historic": "castle"})):
            with self.subTest(match=match), self.assertRaises(ValueError):
                fit_matches(match, tags)

    def test_lists_do_not_nest(self):
        with self.assertRaisesRegex(ValueError, "non-empty object"):
            fit_matches([[{"historic": "castle"}], {"historic": "palace"}], {"historic": "castle"})

    def test_numbers_of_either_kind_are_fine_for_below(self):
        self.assertTrue(fit_matches({"gauge": {"below": 1435.5}}, {"gauge": "1435"}))
        self.assertFalse(fit_matches({"gauge": {"below": 600}}, {"gauge": "600"}))

    def test_empty_rules_raise(self):
        for match in ({}, [], "castle"):
            with self.subTest(match=match), self.assertRaises(ValueError):
                fit_matches(match, {"historic": "castle"})


if __name__ == "__main__":
    unittest.main()
