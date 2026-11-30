"""Tests for jsonschema_lite: every keyword passes and fails once, and the design's examples pass."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from evals.dataset.jsonschema_lite import SchemaError, validate

REPO = Path(__file__).resolve().parents[3]
DESIGN = REPO / "docs" / "eval" / "DESIGN.md"
ITEM_SCHEMA = REPO / "evals" / "schema" / "item.schema.json"
ANSWER_SCHEMA = REPO / "docs" / "eval" / "schema" / "answer.schema.json"  # B copies it to evals/schema/


class KeywordTest(unittest.TestCase):
    """One passing and one failing instance per keyword of the subset."""

    def check(self, schema: dict, good, bad, says: str) -> list[str]:
        self.assertEqual(validate(good, schema), [], f"should pass: {good!r}")
        problems = validate(bad, schema)
        self.assertTrue(problems, f"should fail: {bad!r}")
        self.assertIn(says, " | ".join(problems))
        return problems

    def test_type(self):
        self.check({"type": "string"}, "a", 1, "expected string, got integer")
        self.check({"type": "object"}, {}, [], "expected object, got array")
        self.check({"type": "array"}, [], {}, "expected array")
        self.check({"type": "boolean"}, False, 0, "expected boolean, got integer")

    def test_type_null_and_lists(self):
        schema = {"type": ["number", "null"]}
        self.assertEqual(validate(None, schema), [])
        self.assertEqual(validate(2.5, schema), [])
        self.check(schema, 3, "3", "expected number or null, got string")
        self.check({"type": "null"}, None, False, "expected null, got boolean")

    def test_integer_and_number(self):
        self.check({"type": "integer"}, 3, 3.5, "expected integer, got number")
        self.assertEqual(validate(3.0, {"type": "integer"}), [], "1.0 is an integer in JSON Schema")
        self.check({"type": "integer"}, 0, True, "got boolean")
        self.check({"type": "number"}, 7, None, "expected number, got null")

    def test_required(self):
        problems = self.check({"type": "object", "required": ["id"]}, {"id": 1}, {}, "required field")
        self.assertEqual(problems, ["$.id: required field is missing"])

    def test_properties(self):
        schema = {"properties": {"n": {"type": "integer"}}}
        problems = self.check(schema, {"n": 1}, {"n": "1"}, "expected integer")
        self.assertTrue(problems[0].startswith("$.n:"))

    def test_additional_properties_false(self):
        schema = {"properties": {"a": {}}, "additionalProperties": False}
        problems = self.check(schema, {"a": 1}, {"a": 1, "b": 2}, "field is not allowed")
        self.assertEqual(problems, ["$.b: field is not allowed"])

    def test_additional_properties_schema(self):
        schema = {"additionalProperties": {"type": "integer", "minimum": 0}}
        problems = self.check(schema, {"maps": 3}, {"maps": -1}, "below the minimum")
        self.assertTrue(problems[0].startswith("$.maps:"))

    def test_enum(self):
        self.check({"enum": ["dev", "heldout"]}, "dev", "test", '"test" is not one of: "dev", "heldout"')
        self.check({"enum": [1]}, 1.0, True, "is not one of")  # true is not 1 in JSON

    def test_pattern(self):
        schema = {"type": "string", "pattern": "\\{date\\}"}
        self.check(schema, "I go on {date}.", "I go on 5 December.", "does not match the pattern")
        self.assertEqual(validate(5, {"pattern": "x"}), [], "pattern ignores non-strings")

    def test_min_length(self):
        self.check({"minLength": 1}, "a", "", "shorter than 1")
        self.assertEqual(validate("żó", {"minLength": 2}), [], "counts characters, not bytes")

    def test_min_items(self):
        self.check({"minItems": 2}, [1, 2], [1], "has 1 item(s), at least 2 needed")

    def test_min_properties(self):
        self.check({"minProperties": 1}, {"a": 1}, {}, "has 0 field(s), at least 1 needed")

    def test_minimum(self):
        self.check({"minimum": 1}, 1, 0, "below the minimum 1")

    def test_exclusive_minimum(self):
        self.check({"exclusiveMinimum": 0}, 0.1, 0, "must be greater than 0")

    def test_items(self):
        problems = self.check({"items": {"type": "string"}}, ["a", "b"], ["a", 2], "expected string")
        self.assertTrue(problems[0].startswith("$[1]:"))

    def test_ref(self):
        schema = {"$defs": {"id": {"type": "string", "pattern": "^d[0-9]{2}$"}},
                  "properties": {"id": {"$ref": "#/$defs/id"}}}
        self.check(schema, {"id": "d01"}, {"id": "x"}, "$.id:")

    def test_one_of(self):
        schema = {"oneOf": [{"type": "string"}, {"type": "object", "required": ["not"]}]}
        self.check(schema, {"not": "manor"}, {"no": "manor"}, "matches none of the 2 oneOf options")
        both = {"oneOf": [{"type": "integer"}, {"type": "number"}]}
        self.check(both, 1.5, 1, "matches 2 oneOf options, exactly one is allowed")

    def test_any_of(self):
        schema = {"anyOf": [{"required": ["osm"]}, {"required": ["lookup"]}]}
        self.check(schema, {"lookup": "x"}, {"what": "x"}, "matches none of the 2 anyOf options")

    def test_near_miss_names_the_problem(self):
        schema = {"oneOf": [{"type": "string"},
                            {"type": "object", "required": ["below"], "additionalProperties": False,
                             "properties": {"below": {"type": "number"}}}]}
        problems = validate({"below": "1435"}, schema)
        self.assertEqual(len(problems), 1)
        self.assertIn("nearest: $.below: expected number, got string", problems[0])

    def test_paths_quote_odd_keys(self):
        problems = validate({"heritage:operator": 1}, {"additionalProperties": {"type": "string"}})
        self.assertEqual(problems, ['$["heritage:operator"]: expected string, got integer'])

    def test_boolean_schemas(self):
        self.assertEqual(validate(1, True), [])
        self.assertEqual(validate(1, False), ["$: no value is allowed here"])


class SchemaErrorTest(unittest.TestCase):
    def test_unknown_keyword_is_refused(self):
        with self.assertRaisesRegex(SchemaError, "unsupported keyword.*const"):
            validate(1, {"const": 1})

    def test_annotations_are_ignored(self):
        self.assertEqual(validate(1, {"title": "t", "description": "d", "$schema": "x", "$defs": {}}), [])

    def test_remote_ref_is_refused(self):
        with self.assertRaisesRegex(SchemaError, "only local"):
            validate(1, {"$ref": "https://example.com/s.json"})

    def test_dangling_ref_is_refused(self):
        with self.assertRaisesRegex(SchemaError, "points at nothing"):
            validate(1, {"$ref": "#/$defs/missing"})

    def test_unknown_type_name_is_refused(self):
        with self.assertRaisesRegex(SchemaError, "unknown type"):
            validate(1, {"type": "int"})


def design_examples() -> tuple[list[dict], list[dict]]:
    """The JSON examples in DESIGN.md, sorted into items and answers (other blocks skipped)."""
    items, answers = [], []
    for block in re.findall(r"```json\n(.*?)```", DESIGN.read_text(encoding="utf-8"), re.S):
        value = json.loads(block)
        if "item_id" in value:
            answers.append(value)
        elif "question" in value and "id" in value:
            items.append(value)
    return items, answers


class DesignExamplesTest(unittest.TestCase):
    """The examples in sections 2.1, 2.5 and 6.3 of the design pass their schemas."""

    def test_examples_pass(self):
        items, answers = design_examples()
        self.assertEqual((len(items), len(answers)), (1, 2), "2.1 has one item; 2.5 and 6.3 one answer each")
        item_schema = json.loads(ITEM_SCHEMA.read_text(encoding="utf-8"))
        answer_schema = json.loads(ANSWER_SCHEMA.read_text(encoding="utf-8"))
        for item in items:
            self.assertEqual(validate(item, item_schema), [])
        for answer in answers:
            self.assertEqual(validate(answer, answer_schema), [])

    def test_a_broken_example_fails_with_its_path(self):
        items, answers = design_examples()
        item = json.loads(json.dumps(items[0]))
        item["limits"][0]["max_minutes"] = 0
        item_schema = json.loads(ITEM_SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(validate(item, item_schema),
                         ["$.limits[0].max_minutes: 0 is below the minimum 1"])
        answer = json.loads(json.dumps(answers[0]))
        answer["trace_id"] = "not-hex"
        answer_schema = json.loads(ANSWER_SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(len(validate(answer, answer_schema)), 1)


if __name__ == "__main__":
    unittest.main()
