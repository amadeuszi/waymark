"""The run folder: run id, run.json, JSONL rows that survive a crash."""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path

from evals.harness import cli, paths, results
from evals.harness.results import ANSWERS, RUN, TRACES, ResultsError, RunFolder
from evals.harness.tracing import read_spans
from evals.harness.tests.test_cli import FIXTURE, EchoSystem


class RunId(unittest.TestCase):
    def test_shape(self):
        when = dt.datetime(2026, 12, 12, 9, 30, 59, tzinfo=dt.timezone.utc)
        self.assertEqual(results.make_run_id("plain", when, "1a2b3c4d5e6f"), "20261212T0930Z-plain-1a2b3c4")

    def test_system_names_become_safe(self):
        when = dt.datetime(2026, 12, 12, 10, 30, tzinfo=dt.timezone(dt.timedelta(hours=1)))
        self.assertEqual(results.make_run_id("replay:gate1/maps_loop", when, "abcdef0"),
                         "20261212T0930Z-replay-gate1-maps_loop-abcdef0")


class Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_and_read_back(self):
        folder = RunFolder.create(self.root, "20261212T0930Z-echo-abcdef0")
        folder.write_json(RUN, {"run_id": folder.run_id, "k": 1})
        folder.append(ANSWERS, {"item_id": "d01", "text": "Kraków ✓"})
        folder.append(ANSWERS, {"item_id": "d04"})
        again = RunFolder.open(self.root, folder.run_id)
        self.assertEqual(again.read_json(RUN)["k"], 1)
        self.assertEqual([row["item_id"] for row in again.rows(ANSWERS)], ["d01", "d04"])
        self.assertEqual(again.rows(ANSWERS)[0]["text"], "Kraków ✓")
        self.assertEqual([run.run_id for run in results.list_runs(self.root)], [folder.run_id])

    def test_never_overwrites_a_run(self):
        RunFolder.create(self.root, "x")
        with self.assertRaises(ResultsError):
            RunFolder.create(self.root, "x")

    def test_rows_written_before_a_crash_are_kept(self):
        folder = RunFolder.create(self.root, "crashed")
        folder.append(ANSWERS, {"item_id": "d01"})
        folder.append(ANSWERS, {"item_id": "d04"})
        with folder.file(ANSWERS).open("a", encoding="utf-8") as handle:
            handle.write('{"item_id": "d0')  # the process died mid-write
        self.assertEqual([row["item_id"] for row in folder.rows(ANSWERS)], ["d01", "d04"])

    def test_a_bad_line_in_the_middle_is_an_error(self):
        folder = RunFolder.create(self.root, "broken")
        folder.file(ANSWERS).write_text('{"a": 1}\nnot json\n{"a": 2}\n', encoding="utf-8")
        with self.assertRaisesRegex(ResultsError, r"answers.jsonl:2"):
            folder.rows(ANSWERS)

    def test_open_unknown_run(self):
        with self.assertRaises(ResultsError):
            RunFolder.open(self.root, "nope")


class ExecuteRun(unittest.TestCase):
    def test_run_writes_the_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            items = cli.read_items(FIXTURE)
            folder = cli.execute_run(EchoSystem(), items, dataset=cli.dataset_record(FIXTURE),
                                     root=Path(tmp), date=dt.date(2026, 12, 12), k=2)
            record = folder.read_json(RUN)
            self.assertRegex(record["run_id"], r"^\d{8}T\d{4}Z-echo-[0-9a-f]{7}$")
            self.assertEqual(record["travel_date"], "2026-12-12")
            self.assertEqual(record["dataset"]["file"], "evals/harness/tests/fixtures/items3.jsonl")
            self.assertEqual(record["dataset"]["sha256"], results.sha256_file(FIXTURE))
            self.assertEqual(record["totals"], {"items": 3, "answers": 4, "skipped": 2, "ok": 4,
                                                "no_answer": 0, "error": 0, "cost_usd": None,
                                                "seconds": record["totals"]["seconds"]})
            self.assertEqual([(a["item_id"], a["repeat"]) for a in folder.rows(ANSWERS)],
                             [("d01", 1), ("d01", 2), ("d04", 1), ("d04", 2)])
            self.assertRegex(record["prices_sha256"], r"^[0-9a-f]{64}$")
            self.assertIn("Development", record["semconv"]["version"])

    def test_run_writes_eval_spans_and_no_chat_spans(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = cli.execute_run(EchoSystem(), cli.read_items(FIXTURE), dataset=cli.dataset_record(FIXTURE),
                                     root=Path(tmp), tracing_backend="jsonl")
            spans = read_spans(folder.file(TRACES))
            self.assertEqual(sorted(span["name"] for span in spans), ["eval.item"] * 3 + ["eval.run"])
            run = next(span for span in spans if span["name"] == "eval.run")
            items = [span for span in spans if span["name"] == "eval.item"]
            self.assertTrue(all(span["parent_span_id"] == run["span_id"] for span in items))
            self.assertEqual([(s["attributes"]["eval.item.id"], s["attributes"]["eval.skipped"]) for s in items],
                             [("d01", False), ("d04", False), ("d07", True)])
            self.assertEqual(run["attributes"]["eval.totals.skipped"], 1)

    def test_a_system_that_raises_gives_an_error_answer(self):
        class Raises(EchoSystem):
            def answer(self, item, ctx):
                if item["id"] == "d04":
                    raise RuntimeError("boom")
                return super().answer(item, ctx)

        with tempfile.TemporaryDirectory() as tmp:
            folder = cli.execute_run(Raises(), cli.read_items(FIXTURE), dataset=cli.dataset_record(FIXTURE),
                                     root=Path(tmp))
            failed = [a for a in folder.rows(ANSWERS) if a["status"] == "error"]
            self.assertEqual([(a["item_id"], a["error"]) for a in failed], [("d04", "RuntimeError: boom")])
            self.assertEqual(folder.read_json(RUN)["totals"]["error"], 1)

    def test_answers_written_before_a_crash_are_kept(self):
        class Killed(EchoSystem):
            def answer(self, item, ctx):
                if item["id"] == "d04":
                    raise KeyboardInterrupt  # the process is stopped mid-run
                return super().answer(item, ctx)

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(KeyboardInterrupt):
                cli.execute_run(Killed(), cli.read_items(FIXTURE), dataset=cli.dataset_record(FIXTURE),
                                root=Path(tmp), run_id="20261212T0930Z-echo-abcdef0")
            folder = RunFolder.open(Path(tmp), "20261212T0930Z-echo-abcdef0")
            self.assertEqual([a["item_id"] for a in folder.rows(ANSWERS)], ["d01"])
            self.assertIsNone(folder.read_json(RUN)["totals"])  # the run did not finish

    def test_run_json_is_plain_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = cli.execute_run(EchoSystem(), cli.read_items(FIXTURE)[:1],
                                     dataset=cli.dataset_record(FIXTURE), root=Path(tmp))
            json.loads(folder.file(RUN).read_text(encoding="utf-8"))
            self.assertFalse(folder.file(RUN + ".tmp").exists())


class NoLocalPaths(unittest.TestCase):
    """The results are committed to a public repo: no absolute local path may land in a run folder."""

    def test_paths_in_text_become_repo_relative_or_generic(self):
        home = str(Path.home())
        text = (f"no timetable at {paths.data_dir()}/gtfs/x.zip; '{paths.REPO}/evals/a.py'; {home}/agent.py; "
                "cwd=/home/someone/w and /Users/someone/w; https://example.com/home/page stays")
        self.assertEqual(paths.public_text(text),
                         "no timetable at $WAYMARK_DATA_DIR/gtfs/x.zip; './evals/a.py'; ~/agent.py; "
                         "cwd=~/w and ~/w; https://example.com/home/page stays")
        self.assertEqual(paths.public({"a": [text], "n": 1}), {"a": [paths.public_text(text)], "n": 1})

    def test_a_run_folder_holds_no_local_path(self):
        local = (f"no timetable at {paths.data_dir()}/gtfs/polish_trains.zip (repo {paths.REPO}, "
                 f"home {Path.home()}, other /home/someone/x)")

        class Leaky(EchoSystem):
            config = {"command": f"python3 {Path.home()}/my_agent.py"}

            def answer(self, item, ctx):
                if item["id"] == "d04":
                    raise FileNotFoundError(local)
                return super().answer(item, ctx)

        with tempfile.TemporaryDirectory() as tmp:
            folder = cli.execute_run(Leaky(), cli.read_items(FIXTURE), dataset=cli.dataset_record(FIXTURE),
                                     root=Path(tmp))
            error = [a["error"] for a in folder.rows(ANSWERS) if a["status"] == "error"]
            self.assertEqual(error, ["FileNotFoundError: no timetable at $WAYMARK_DATA_DIR/gtfs/polish_trains.zip "
                                     "(repo ., home ~, other ~/x)"])
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["grade", folder.run_id, "--offline", "--facts",
                                           str(paths.REPLAY_DIR / "facts"), "--results-dir", tmp]), 0)
                self.assertEqual(cli.main(["report", "--results-dir", tmp]), 0)
            written = {str(path.relative_to(tmp)): path.read_text(encoding="utf-8")
                       for path in Path(tmp).rglob("*") if path.is_file()}
        self.assertEqual(sorted(name.split("/")[-1] for name in written),
                         ["README.md", ANSWERS, "grades.jsonl", RUN, "summary.json", TRACES])
        for name, text in written.items():
            for local_path in ("/home/", "/Users/", str(Path.home()), str(paths.REPO)):
                self.assertNotIn(local_path, text, name)


if __name__ == "__main__":
    unittest.main()
