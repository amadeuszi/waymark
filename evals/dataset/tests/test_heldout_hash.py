"""Step 10: the held-out split stays private; only its hash is in the repo (DESIGN.md 6.1).

The checks against the file itself run only where the private folder is set ($WAYMARK_HELDOUT_DIR);
elsewhere they are skipped, so the suite still needs no private data and no network.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from evals.dataset.load import DEFAULT_ROOT, load_split

HASH_FILE = DEFAULT_ROOT / "heldout.sha256"
EVALS = DEFAULT_ROOT.parents[1]


def private_file() -> Path | None:
    folder = os.environ.get("WAYMARK_HELDOUT_DIR")
    path = Path(folder) / "heldout.jsonl" if folder else None
    return path if path and path.is_file() else None


class HeldoutHashTest(unittest.TestCase):
    def test_the_hash_file_holds_one_sha256_of_heldout_jsonl(self):
        lines = HASH_FILE.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1, "one line, in sha256sum's format")
        self.assertRegex(lines[0], r"^[0-9a-f]{64}  heldout\.jsonl$")

    def test_no_heldout_file_is_in_the_repo(self):
        self.assertEqual(sorted(EVALS.rglob("heldout*.jsonl")), [])

    @unittest.skipUnless(shutil.which("git") and (EVALS.parent / ".git").exists(), "needs the git checkout")
    def test_git_ignores_a_heldout_file_copied_into_evals(self):
        """A held-out copy dropped next to dev.jsonl (or anywhere under evals/) is never staged by mistake."""
        for path in ("evals/data/v1/heldout.jsonl", "evals/data/v2/heldout-draft.jsonl", "evals/heldout.jsonl"):
            with self.subTest(path=path):
                ignored = subprocess.run(["git", "-C", str(EVALS.parent), "check-ignore", "-q", "--no-index", path])
                self.assertEqual(ignored.returncode, 0, f"{path} is not ignored")
        kept = subprocess.run(["git", "-C", str(EVALS.parent), "check-ignore", "-q", "--no-index",
                               "evals/data/v1/dev.jsonl"])
        self.assertEqual(kept.returncode, 1, "dev.jsonl must stay tracked")

    def test_the_heldout_split_is_not_loaded_from_the_repo(self):
        with self.assertRaisesRegex(FileNotFoundError, "outside the repo"):
            load_split("heldout")

    @unittest.skipUnless(private_file(), "the held-out file is private: set WAYMARK_HELDOUT_DIR to check it")
    def test_the_hash_matches_the_private_file(self):
        digest = hashlib.sha256(private_file().read_bytes()).hexdigest()
        self.assertEqual(HASH_FILE.read_text(encoding="utf-8").split()[0], digest,
                         "the held-out file changed: re-run validate.py and trap_check.py, then commit its new hash")

    @unittest.skipUnless(private_file(), "the held-out file is private: set WAYMARK_HELDOUT_DIR to check it")
    def test_the_private_file_has_13_to_17_items_and_2_or_3_traps(self):
        items = load_split("heldout", root=private_file().parent)
        self.assertTrue(13 <= len(items) <= 17, len(items))
        self.assertIn(sum(item["trap"] for item in items), (2, 3))
        self.assertTrue(all(item["id"].startswith("h") for item in items))


if __name__ == "__main__":
    unittest.main()
