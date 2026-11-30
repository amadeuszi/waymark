"""The answer and result schemas load, and the design's answer examples carry every required field."""

from __future__ import annotations

import json
import re
import unittest

from evals.harness import paths

DESIGN = paths.REPO / "docs" / "eval" / "DESIGN.md"


def design_answers() -> list[dict]:
    """Every JSON block in DESIGN.md that is an answer (it has an item_id)."""
    text = DESIGN.read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", text, flags=re.S)
    return [json.loads(block) for block in blocks if '"item_id"' in block]


class SchemaFiles(unittest.TestCase):
    def test_answer_schema_is_the_design_copy(self):
        design = paths.REPO / "docs" / "eval" / "schema" / "answer.schema.json"
        self.assertEqual(json.loads(paths.ANSWER_SCHEMA.read_text(encoding="utf-8")),
                         json.loads(design.read_text(encoding="utf-8")))

    def test_both_schemas_load(self):
        answer = json.loads(paths.ANSWER_SCHEMA.read_text(encoding="utf-8"))
        result = json.loads(paths.RESULT_SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(answer["type"], "object")
        self.assertEqual({"run", "grade", "summary", "metric"} - set(result["$defs"]), set())

    def test_result_refs_resolve(self):
        result = json.loads(paths.RESULT_SCHEMA.read_text(encoding="utf-8"))
        refs = re.findall(r'"\$ref": "#/\$defs/([a-z0-9_]+)"', paths.RESULT_SCHEMA.read_text(encoding="utf-8"))
        self.assertTrue(refs)
        for name in refs:
            self.assertIn(name, result["$defs"])


class DesignExamples(unittest.TestCase):
    def test_the_two_examples_are_found(self):
        statuses = sorted(answer["status"] for answer in design_answers())
        self.assertEqual(statuses, ["error", "ok"])  # 2.5 (ok) and 6.3 (error)

    def test_examples_have_every_required_field(self):
        schema = json.loads(paths.ANSWER_SCHEMA.read_text(encoding="utf-8"))
        call_fields = schema["$defs"]["call"]["required"]
        town_fields = schema["properties"]["towns"]["items"]["required"]
        for answer in design_answers():
            with self.subTest(item=answer["item_id"]):
                self.assertEqual(set(schema["required"]) - set(answer), set())
                self.assertEqual(set(answer) - set(schema["properties"]), set())
                for call in answer["usage"]["calls"]:
                    self.assertEqual(set(call_fields) - set(call), set())
                for town in answer["towns"]:
                    self.assertEqual(set(town_fields) - set(town), set())


class DataDir(unittest.TestCase):
    def test_default_and_variable(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"WAYMARK_DATA_DIR": ""}):
            self.assertEqual(paths.data_dir(), paths.REPO / "data")
        with mock.patch.dict(os.environ, {"WAYMARK_DATA_DIR": "/elsewhere/data"}):
            self.assertEqual(str(paths.facts_dir()), "/elsewhere/data/gate1/check")
            self.assertEqual(str(paths.gtfs_path()), "/elsewhere/data/gtfs/polish_trains.zip")


if __name__ == "__main__":
    unittest.main()
