"""DESIGN.md 6.2 step 14: with the network blocked, run, grade and report reproduce expected-summary.json."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import socket
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from evals.harness import cli, paths, report
from evals.harness.replay_facts import CONTACT_TAGS, SYSTEMS, without_contacts
from evals.harness.results import result_problems

FACTS = paths.REPLAY_DIR / "facts"
EXPECTED = paths.REPLAY_DIR / "expected-summary.json"


def no_network(*args, **kwargs):
    raise OSError("the network is blocked in this test")


@contextlib.contextmanager
def network_blocked():
    with mock.patch.object(socket.socket, "connect", no_network), \
            mock.patch.object(socket, "create_connection", no_network), \
            mock.patch.object(urllib.request, "urlopen", no_network):
        yield


def replay_eval(root: Path, expected: Path) -> tuple[int, str]:
    """The CI replay check: the four systems replayed, graded offline from evals/replay/facts, reported."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), network_blocked():
        for system in SYSTEMS:
            assert cli.main(["run", "--system", f"replay:gate1/{system}", "--split", "dev",
                             "--results-dir", str(root)]) == 0
        for folder in sorted(path for path in root.iterdir() if path.is_dir()):
            assert cli.main(["grade", folder.name, "--offline", "--facts", str(FACTS),
                             "--results-dir", str(root)]) == 0
        code = cli.main(["report", "--results-dir", str(root), "--expect", str(expected)])
    return code, out.getvalue()


@unittest.skipUnless(EXPECTED.is_file() and FACTS.is_dir(), "evals/replay/ is not built yet")
class ReplayCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name) / "results"
        cls.code, cls.out = replay_eval(cls.root, EXPECTED)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def summaries(self) -> list[dict]:
        return [json.loads((folder / "summary.json").read_text()) for folder in sorted(self.root.iterdir())
                if folder.is_dir()]

    def test_offline_run_grade_report_reproduce_the_expected_summary_exactly(self):
        self.assertEqual(self.code, 0, self.out)
        self.assertIn("replay check: the summaries match", self.out)

    def test_one_changed_number_fails_the_check(self):
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
        changed = copy.deepcopy(expected)
        changed["summaries"]["replay:gate1/maps"]["metrics"]["unfit"]["value"] += 0.01
        path = Path(self.tmp.name) / "changed.json"
        path.write_text(json.dumps(changed), encoding="utf-8")
        summaries = self.summaries()
        found = report.check_expected(summaries, changed["summaries"])
        self.assertEqual(len(found), 1)
        self.assertIn("replay:gate1/maps: metrics.unfit.value is 0.055556, expected 0.065556", found[0])
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = cli.main(["report", "--results-dir", str(self.root), "--expect", str(path)])
        self.assertEqual(code, 1)
        self.assertIn("replay check: FAILED, 1 differences", out.getvalue())

    def test_the_expected_summaries_are_valid_and_cover_the_four_systems(self):
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))["summaries"]
        self.assertEqual(sorted(expected), sorted(f"replay:gate1/{system}" for system in SYSTEMS))
        answered = {"maps": 2, "maps_loop": 3, "app_chatgpt": 18, "app_gemini": 12}  # of 18 (ChatGPT: + reserve)
        for system, summary in expected.items():
            with self.subTest(system):
                self.assertEqual(result_problems("summary", {**summary, "run_id": "20261130T0000Z-x-0000000"}), [])
                self.assertEqual((summary["n_answered"], summary["n_items"]),
                                 (answered[system.split("/")[1]], 18))

    def test_a_missing_or_extra_system_is_a_difference(self):
        summaries = self.summaries()
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))["summaries"]
        found = report.check_expected(summaries[:3], expected)
        self.assertEqual(len(found), 1)
        self.assertIn("expected, but no run of it was reported", found[0])
        found = report.check_expected(summaries + summaries[:1], expected)
        self.assertIn("reported twice", found[0])


class Trimming(unittest.TestCase):
    def test_contact_tags_are_dropped_and_the_rest_kept(self):
        stored = {"answer": {"elements": [{"type": "node", "id": 1, "tags": {
            "tourism": "zoo", "name": "Zoo", "email": "x@example.com", "phone": "+48 1", "contact:website": "w"}}]}}
        tags = without_contacts(stored)["answer"]["elements"][0]["tags"]
        self.assertEqual(tags, {"tourism": "zoo", "name": "Zoo"})
        self.assertIn("email", CONTACT_TAGS)

    @unittest.skipUnless(FACTS.is_dir(), "evals/replay/ is not built yet")
    def test_the_committed_facts_hold_no_contact_tags_and_no_local_paths(self):
        for path in (FACTS / "overpass").glob("*.json"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn('"email":', text, path.name)
            self.assertNotIn("/home/", text, path.name)


if __name__ == "__main__":
    unittest.main()
