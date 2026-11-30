"""Step 10: the held-out split stays private; only its hash is in the repo (DESIGN.md 6.1).

The checks against the file itself run only where the private folder is set ($WAYMARK_HELDOUT_DIR);
elsewhere they are skipped, so the suite still needs no private data and no network.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from evals.dataset import validate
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


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_validate(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = validate.main(list(argv))
    return code, out.getvalue()


class HashCheckTest(unittest.TestCase):
    """load_split and validate.py refuse a held-out file other than the one heldout.sha256 commits.

    A made-up held-out file stands in for the private one: its hash is "committed" in a temporary
    heldout.sha256, so these tests need no private data."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "heldout.jsonl"
        dev = (DEFAULT_ROOT / "dev.jsonl").read_text(encoding="utf-8").splitlines()
        items = []
        for number in (1, 2, 3):
            item = json.loads(dev[number - 1])
            item.update({"id": f"h{number:02d}", "split": "heldout", "origin": "new",
                         "written": {"on": "2026-11-30", "by": "a test", "blind": True}})
            items.append(json.dumps(item, ensure_ascii=False))
        self.lines = items
        self.path.write_text("".join(line + "\n" for line in items), encoding="utf-8")
        self.committed = sha256(self.path)
        hash_file = self.root / "heldout.sha256"
        hash_file.write_text(f"{self.committed}  heldout.jsonl\n", encoding="utf-8")
        patch = mock.patch.object(validate, "HELDOUT_HASH_PATH", hash_file)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_committed_file_loads_and_validates(self):
        self.assertEqual([item["id"] for item in load_split("heldout", root=self.root)], ["h01", "h02", "h03"])
        self.assertEqual(run_validate(str(self.path))[0], 0)

    def assert_refused(self, path: Path) -> None:
        actual = sha256(path)
        with self.assertRaises(ValueError) as caught:
            load_split("heldout", root=path.parent)
        first = str(caught.exception).splitlines()[0]
        for part in (str(path), actual, self.committed):
            self.assertIn(part, first)
        code, out = run_validate(str(path))
        self.assertEqual(code, 1)
        self.assertIn(first, out.splitlines())

    def test_a_copy_with_one_item_dropped_is_refused_naming_both_hashes(self):
        self.path.write_text("".join(line + "\n" for line in self.lines[:2]), encoding="utf-8")
        self.assert_refused(self.path)

    def test_an_empty_file_is_refused(self):
        self.path.write_text("", encoding="utf-8")
        self.assert_refused(self.path)

    def test_a_file_checked_as_heldout_is_hash_checked_whatever_its_name(self):
        draft = self.root / "draft.jsonl"
        draft.write_text(self.lines[0] + "\n", encoding="utf-8")
        code, out = run_validate("--split", "heldout", str(draft))
        self.assertEqual(code, 1)
        self.assertIn(f"{draft}: sha256: the file hashes to {sha256(draft)}", out)

    def test_dev_is_never_hash_checked(self):
        self.assertEqual(run_validate(str(DEFAULT_ROOT / "dev.jsonl"))[0], 0)


@unittest.skipUnless(private_file(), "the held-out file is private: set WAYMARK_HELDOUT_DIR to check it")
class PrivateFileHashCheckTest(unittest.TestCase):
    """The same checks on the real held-out file; nothing of its text is printed."""

    def test_the_real_file_passes_load_split_and_validate(self):
        self.assertTrue(load_split("heldout", root=private_file().parent))
        self.assertEqual(run_validate(str(private_file()))[0], 0, "validate.py refused the committed held-out file")

    def test_an_edited_copy_of_the_real_file_is_refused(self):
        lines = [line for line in private_file().read_text(encoding="utf-8").splitlines() if line.strip()]
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "heldout.jsonl"
            copy.write_text("".join(line + "\n" for line in lines[:-1]), encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                load_split("heldout", root=copy.parent)
            message = str(caught.exception)
            self.assertIn(f"{copy}: sha256: the file hashes to {sha256(copy)}", message)
            self.assertIn(HASH_FILE.read_text(encoding="utf-8").split()[0], message)
            self.assertEqual(run_validate(str(copy))[0], 1)


if __name__ == "__main__":
    unittest.main()
