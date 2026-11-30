# Eval harness

One command line to answer the eval's questions with any system, grade the answers by code, and
report every score with a 95% interval and the number of questions behind it. The design, and
why it looks like this: [docs/eval/DESIGN.md](../../docs/eval/DESIGN.md) (section 6.2 is the build).

Python 3.14 and the standard library only. Run everything from the repo root.

## The replay eval in one minute

Gate 1 recorded the answers of four systems (`evals/gate1/answers/`) and stored the map and
timetable facts it checked them with. Replaying them costs nothing and needs no network and no key:

```bash
R=$(mktemp -d)
for s in maps maps_loop app_chatgpt app_gemini; do
  python3 -m evals.harness run --system replay:gate1/$s --split dev --results-dir "$R"
done
for d in "$R"/*/; do
  python3 -m evals.harness grade "$d" --offline --facts evals/replay/facts --results-dir "$R"
done
python3 -m evals.harness report --results-dir "$R" --expect evals/replay/expected-summary.json
```

The last line starts with `replay check: the summaries match`. That is the check CI runs on every
pull request ([.github/workflows/ci.yml](../../.github/workflows/ci.yml)); a changed number fails
it. Open `$R/README.md` for the table. Without `--results-dir`, runs go to `evals/results/`, which
is committed: the scores of record.

## The three commands

| Command | Does | Writes |
|---|---|---|
| `run --system <spec> --split dev` | answers every item (`--k` times), checks every answer against the schema | `run.json`, `answers.jsonl`, `traces.jsonl` |
| `grade <run>` | grades each town of each answer by code; `--offline` never calls the network | `grades.jsonl`, `eval.grade` spans |
| `report [<run> ...]` | the statistics of each graded run, and the results table | `summary.json`, `evals/results/README.md` |

Answering and grading are separate on purpose: a grader fix re-grades old answers without paying
for them again. `python3 -m evals.harness <command> --help` lists every option.

**A stopped command is never reported as a result.** `grade` writes `grades.jsonl` whole (it fills
`grades.jsonl.partial` and renames it at the end), so a grade that is stopped leaves the previous
grades, or none. `grade` refuses a run that did not finish (`run.json` has no totals), and `report`
refuses, with exit 2 and before it writes any summary or the table, a folder whose answers do not
match `run.json`'s totals or whose grades do not cover every answer and every listed town.

**A system that did not run is never read as a score.** When every answer of a run is an error (a
program that is not there, a missing key), `run` warns with the first error, and `report` shows
the run as it is ("18 of 18, 18 errors", with n/a in every quality cell; cost per answer and the
median time stay, since the errors were paid for and waited on), warns, and exits 1.

**Systems** (`--system`):

| Spec | What it is | Costs |
|---|---|---|
| `replay:gate1/<maps, maps_loop, app_chatgpt, app_gemini>` | gate 1's recorded answers; an item never recorded is skipped, not failed | nothing |
| `nearest` | the 10 places quickest to reach by train, from the timetable; a baseline that ignores the question | nothing; needs the timetable (below) |
| `plain --provider google --model <id>` | one model call, no tools, gate 1's prompt | paid: needs `--max-usd` and a key |
| `command:<name> --command "<program>"` | any program: one JSON item on stdin, one answer on stdout. This is how Waymark plugs in | whatever the program spends |

**Paid runs** are by hand only, never in CI. `--max-usd` is required: before each call the budget
guard adds the most that call could cost and refuses it if the total could pass the cap (gate 1's
`Ledger`). Failed tries count too, as in gate 1: a failed response that reports usage is priced
from it, a refused call (4xx) costs nothing, and a try with no usage back (a timeout, a 5xx) is
counted at the most it could have cost. Set a spend cap at the provider as well. Keys come from the environment or `.env`
(`GEMINI_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`) and are never printed.

**Local data.** The timetable and gate 1's full facts cache are not in git. Point
`WAYMARK_DATA_DIR` at the folder that holds `gate1/check/` and `gtfs/` (unset, it is `data/` at the
repo root; in a git worktree, the main checkout's `data/`). Only `nearest`, online grading and the
maintainer's rebuild of `evals/replay/` need it; the replay eval does not.

## Adding a system

The harness never looks inside a system: it hands over one item (with `{date}` filled in) and a
`RunContext` (date, repeat, budget, tracer, step cap, deadline), and gets back one answer.

- **Any language:** write a program for `command`. It reads
  `{"item": {...}, "run": {"date": ..., "repeat": ..., "max_steps": ..., "deadline_seconds": ...}}`
  on stdin and prints one answer on stdout, shaped by
  [evals/schema/answer.schema.json](../schema/answer.schema.json). A timeout, a crash or bad JSON
  becomes an `error` answer, never a crashed run: it fails pass^k, finds zero fitting towns, and
  the table names it ("3 of 18, 1 error"). Example: `tests/fixtures/command_agent.py`.
- **In Python:** add a module under `systems/` with a class that has `name` and
  `answer(item, ctx) -> dict` (build the dict with `make_answer`), and register a factory with
  `@register("<name>")`. Raise `SkipItem` when the system has nothing for an item. A system
  that calls paid models sets `paid = True`: `run` then refuses it without `--max-usd`.

Fill in `seconds`, `cost_usd`, `usage` and `trace_id` when the system measures them; `null` means
not measured, never zero. Every answer is checked against the schema; an invalid one becomes an
`error` answer.

## Reading the results

Each run is one folder, `evals/results/<run_id>/` (UTC time, system, git sha). Every row is
written through `paths.public`, which writes `$WAYMARK_DATA_DIR`, the repo (`.`) and any home
folder (`~`) in place of those paths, since the folders are committed to a public repo. Other
absolute paths are kept as they are: a `--command` program under `/tmp` keeps its full path in
`run.json` and in its error answers, so name programs inside the repo or the home folder.

| File | Holds |
|---|---|
| `run.json` | what is needed to repeat the run: git sha, dataset and its sha256, system config, models, travel date, timetable sha256, facts snapshot, prices sha256, k, budget, bootstrap seed, totals |
| `answers.jsonl` | one answer per item and repeat |
| `grades.jsonl` | one row per town with gate 1's check-sheet columns (a verdict, value and source per limit, then the fit), the citation check, the deciding layer and the failure types; one row per answer for the answer-level checks |
| `traces.jsonl` | the spans: `eval.run`, `eval.item`, `chat` for model calls, `eval.grade` with one `gen_ai.evaluation.result` event per verdict |
| `summary.json` | each metric with its value, 95% interval, method, counts and `n_questions` (the questions behind it); `n_answered` of `n_items`, and `answers` by status (`ok`, `no_answer`, `error`) |

The metrics ([DESIGN.md 1.3](../../docs/eval/DESIGN.md#13-what-good-means-the-metrics)):

| Metric | Means | Interval |
|---|---|---|
| `limits_broken` | of the towns listed, the share that break at least one hard limit | cluster bootstrap |
| `unfit` | of the towns listed, the share without the thing asked for | cluster bootstrap |
| `fitting_towns` | towns that keep every limit and fit, per answer (at most 10 count); an answer with a town not decided that could still fit is left out, as for pass^k | cluster bootstrap |
| `pass_k` | the share of questions where every one of the k repeats keeps every limit | Wilson |
| `nothing_fits_said` | on trap questions, the share answered "nothing fits" with no towns | Wilson |
| `citations_valid` | of the claims made, the share citing an allowed source | cluster bootstrap |
| `cost_per_answer`, `cost_per_answer_keeping_limits` | US$ per answer, and per answer that broke no limit | cluster bootstrap |
| `seconds_median`, `seconds_slowest_5` | wall clock per answer | none (rough with few answers) |
| `rounds_per_answer`, `tool_calls_per_answer` | model calls and tool calls per answer | cluster bootstrap |

How to read them:

- **n answered first.** A replayed system is graded only on the questions it answered: gate 1's
  `maps` answered 2 of 18. Errors (a crash, a timeout, the budget) and no-answers are named beside
  it, as their own share (DESIGN.md 2.5): `maps_loop` reads "3 of 18, 1 error", since gate 1's
  recording of q07 did not finish. Each fails pass^k and finds zero fitting towns.
- **Then q, the questions behind each share** (`n_questions` in `summary.json`). It differs by
  column: a town share counts the questions with a town decided, and fitting towns and pass^k
  leave out a question with a town not yet decided. Compare systems only on the questions they
  share: gate 1's Gemini app finds 5.9 fitting towns over 10 q and ChatGPT 4.9 over 17 q, but on
  Gemini's 10, ChatGPT finds 4.8.
- **The interval is the honest number.** "0.0% [0.0–12.5]†" (no town broken over 27 q) means
  "somewhere between none and one in eight". Two systems differ only when the paired interval of
  the difference excludes 0 and the gap beats an A/A run (DESIGN.md 2.3). With only 2 or 3
  questions the bootstrap interval is itself too narrow, since it can only reshuffle those few:
  `maps`' unfit "5.6% [0.0–12.5] (1/18 towns, 2 q)" is much less certain than it looks.
- **No interval is ever zero-width.** When every question gives the same value (none or all of
  its towns broken, or one question), resampling cannot vary it, so a share's interval is Wilson
  with the q questions as the tries, marked † (`wilson_questions`): 0 of 18 towns over 2 q reads
  "0.0% [0.0–65.8]†", since the towns of one question may break together and q questions are
  then worth q tries. A mean says "[no variation]" (`no_variation`) instead of an interval.
- **Which towns count.** A town counts when it is listed (a place listed twice counts once), graded
  and fully decided. The rest is in `towns` of `summary.json` and in the table's last column:
  `unknown` (a cell code cannot decide, such as a place with no region boundary in OpenStreetMap)
  and `not graded` (offline with its facts not stored, or its lookup failed on the network: the
  town is skipped and counted, never guessed). Nothing else leaves a town ungraded: a stored fact
  that cannot be read, a facts folder that does not exist, or `--offline` with no stored facts stops
  the grade (exit 2), naming the file or folder. As in gate 1's `score.py`, a town with a `break`
  beside an `unknown` cell is not decided, so it stays out of the shares too (only a `place` break
  settles the other cells); its answer still fails pass^k.
- **Broken % alone can be gamed** by listing one safe town; read it next to fitting towns found.
- `grades.jsonl` says why: each town row names its failure types (`not_a_place`, `region`,
  `population`, `no_car`, `direct_train`, `train_time`, `unfit`, `bad_citation`) and the answer row
  `missed_trap` or `parse`. Counting them by type is how the next fix is chosen.

## Grading against gate 1

`graders/gate1.py` is the one adapter to gate 1's checks (`evals/gate1/`, imported, never edited):
it builds the same Overpass query text as gate 1 for gate 1's questions, so gate 1's stored facts
are reused (`graders/facts.py`). When `grade` grades a replay of a gate 1 system, it compares its
rows with the decided rows of `evals/gate1/check-sheet.csv` on the verdict columns and prints every
difference (`--strict` exits 1 on one). Against gate 1's final sheet (`maps` 18, `maps_loop` 18,
`app_chatgpt` 102 and `app_gemini` 86 decided rows), no row that both decide by code differs. What
is left: q02's 4 towns of each web app are not graded, since their World Heritage list is not
stored (`evals/replay/README.md`), and two Gemini cells gate 1 settled by hand are decided
otherwise by code (below).

**Where the harness differs from gate 1, on purpose:**

- **What gate 1 settled by hand, the harness decides by code alone.** A name that matches no place
  in Poland breaks `place` (`not_a_place`); a population whose place has no Wikidata link stays
  `unknown`; of several places with one name, gate 1's own tie-break picks. Gate 1 writes "settled
  by hand" into the source of a cell an agent decided by a manual lookup. The sheet comparison prints such a cell
  apart when code decides otherwise. `--strict` does not fail on a hand-settled place only where
  the harness picked a different place (that row is exempt), nor on a hand-settled cell only where
  the harness says `unknown`. Today two: Lubań's population (`app_gemini`, d05: break by hand, unknown
  here) and Kalisz (`app_gemini`, d07: gate 1 picked the city by hand; the tie-break takes the
  village Kalisz in Pomerania, which has a station within 2 km, so `no_car` passes here).
- **A town whose facts are missing is not graded** (`graded: false`, counted), where gate 1 would
  fetch them. Offline grading needs every fact stored; online grading (the default on the
  maintainer's machine) fetches a missing fact once and stores it; the names a run lists are
  searched first in batches of 25, one Overpass query each, to go easy on the public API.
- **Citations** are checked against one allow-list, `ALLOWED_SOURCES` in `graders/citations.py`:
  the open data the graders trust (OpenStreetMap, Wikidata, Wikipedia, UNESCO) and the official
  rail timetables and operators. Whether a cited page exists, and whether it says what the claim
  says, comes later (the LLM judge, E7). Changing the list changes a metric, so it changes only in
  a reviewed pull request.

## Tracing

`tracing.py` writes spans with the OpenTelemetry GenAI names (`gen_ai.operation.name`,
`gen_ai.usage.input_tokens`, ...). Without the SDK it writes the same JSON shape to
`traces.jsonl`; with it (`pip install --require-hashes -r evals/harness/requirements-tracing.txt`),
it uses the SDK, and also exports over OTLP when `OTEL_EXPORTER_OTLP_ENDPOINT` is set (that needs
`opentelemetry-exporter-otlp-proto-http` too, which is not pinned here). The `plain` system
records prompts and replies on its `chat` spans by default, since eval questions are made up; set
`OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT=NO_CONTENT` to leave them out (the convention's
own default, and the one production keeps).

## Known gaps

- `plain` with the Google provider sends `generation_config.max_output_tokens`; it is tested only
  against recorded responses, never on a real call. The first paid smoke run confirms it.
- q02's World Heritage list is not stored, so q02's 4 towns of each web app are not graded. Grade
  once online when the Wikidata Query Service answers, then rebuild `evals/replay/`
  (`python3 -m evals.harness.replay_facts`). Until then `summary.json` and gate 1's `score.py`
  count the same breaks and unfit towns over fewer towns (ChatGPT 3 and 12 of 98, `score.py` 3
  and 12 of 102), and Gemini's Lubań, settled by hand, is left out (3 broken of 81, `score.py`
  4 of 86).
- Same-name places: the harness takes the candidate that does best against the limits and cannot apply
  METHOD's "the one the answer describes" clause (the answer schema has no place id or region). That is
  lenient and can understate the broken share: 79 of the 224 check-sheet rows had more than one
  place with that name; code picked 78 and an agent settled 1 by a manual lookup (Kalisz). Populations gate 1 settled by hand stay `unknown` here.
- `nearest` on dev needs the timetable and, once, the network for its facts (online `grade`).
  Not graded online yet: on 2026-11-30 the public Overpass API answered HTTP 429 ("intended for
  browser-based and human-operated tools; for automated use, run a local instance") and the
  Wikidata query service 429 with a 1,000 s Retry-After. A 2-item slice did run the real path
  (the timetable, a station table computed and stored, one place search fetched and stored),
  which is how batched name searches and the fail-fast for a failed lookup came in. The grade
  is incremental: run `grade <run_id>` again later and only what is missing is fetched. For
  regular online grading, a local Overpass instance (or a dated OSM extract) is the production
  answer.

## Tests

```bash
python3 -m unittest            # standard library only, no network, no keys
```

The OpenTelemetry tests skip without the SDK; CI's second job installs it and runs them.
