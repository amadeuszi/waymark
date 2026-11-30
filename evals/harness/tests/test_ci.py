"""The CI workflow keeps DESIGN.md 2.7's rules: pull requests only, read-only, pinned, no secrets."""

from __future__ import annotations

import re
import unittest

from evals.harness import paths

WORKFLOW = paths.REPO / ".github" / "workflows" / "ci.yml"
REQUIREMENTS = paths.REPO / "evals" / "harness" / "requirements-tracing.txt"


class Workflow(unittest.TestCase):
    text = WORKFLOW.read_text(encoding="utf-8")

    def test_pull_requests_only_never_pull_request_target(self):
        on = re.search(r"^on:\n((?:  .*\n)+)", self.text, re.MULTILINE)
        self.assertEqual(on.group(1).strip(), "pull_request:")
        code = "\n".join(line.split("#")[0] for line in self.text.splitlines())  # comments may name it
        self.assertNotIn("pull_request_target", code)

    def test_the_token_is_read_only(self):
        self.assertRegex(self.text, r"(?m)^permissions:\n  contents: read\n(?!  )")

    def test_every_action_is_pinned_to_a_commit_sha_with_its_version(self):
        uses = re.findall(r"uses: (\S+)(.*)", self.text)
        self.assertGreaterEqual(len(uses), 4)
        for action, comment in uses:
            with self.subTest(action):
                self.assertRegex(action, r"^[\w.-]+/[\w.-]+@[0-9a-f]{40}$")
                self.assertRegex(comment, r"#\s*v\d+\.\d+\.\d+")

    def test_no_secret_is_used(self):
        self.assertNotIn("secrets.", self.text)
        self.assertNotRegex(self.text, r"(?i)api_key|token:")

    def test_the_replay_eval_is_checked_against_the_expected_summary(self):
        self.assertIn("--offline --facts evals/replay/facts", self.text)
        self.assertIn("--expect evals/replay/expected-summary.json", self.text)


class TracingRequirements(unittest.TestCase):
    def test_every_package_is_pinned_with_a_hash(self):
        text = REQUIREMENTS.read_text(encoding="utf-8")
        entries = re.findall(r"^([A-Za-z0-9_.-]+)==(\S+) \\\n\s+--hash=sha256:([0-9a-f]{64})$", text, re.MULTILINE)
        names = {name for name, _version, _hash in entries}
        self.assertEqual(names, {"opentelemetry-api", "opentelemetry-sdk", "opentelemetry-semantic-conventions",
                                 "typing-extensions"})
        lines = [line for line in text.splitlines() if line and not line.startswith(("#", " "))]
        self.assertEqual(len(lines), len(entries), "a requirement without a pin and a hash")


if __name__ == "__main__":
    unittest.main()
