"""Tests for fit_rule: each form of `match` keeps one tag set and drops another."""

from __future__ import annotations

import unittest

from evals.dataset.fit_rule import fit_matches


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
        self.assertTrue(fit_matches({"gauge": {"below": 1000}}, {"gauge": "762.5"}), "decimals are numbers")
        self.assertFalse(fit_matches(match, {"gauge": "standard"}), "no number, no match")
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


class BadRuleTest(unittest.TestCase):
    def test_unknown_form_raises(self):
        with self.assertRaisesRegex(ValueError, "unknown match form 'like'"):
            fit_matches({"name": {"like": "Zamek"}}, {"name": "Zamek"})

    def test_two_forms_in_one_condition_raise(self):
        with self.assertRaisesRegex(ValueError, "one form"):
            fit_matches({"gauge": {"below": 1435, "not": "750"}}, {"gauge": "600"})

    def test_empty_rules_raise(self):
        for match in ({}, [], "castle"):
            with self.subTest(match=match), self.assertRaises(ValueError):
                fit_matches(match, {"historic": "castle"})


if __name__ == "__main__":
    unittest.main()
