# Waymark eval: design

**Status:** design, 2026-11-30. Nothing here runs yet except gate 1 ([`evals/gate1/`](../../evals/gate1/README.md)).
Numbers marked **(proposed)** are our choices; each one is fixed in a committed file before the run it governs,
as gate 1 did.

**Waymark** is a trip agent on your phone. You say what you want to do and your limits ("within 2 hours by train",
"no car", a region, a town size). The agent builds a day-by-day plan and keeps it current while you travel. The
limits are checked by code against open data (a rail timetable, OpenStreetMap, Wikidata), never by the model's
opinion.

**This eval** is one command that scores any system (a plain model, a model with tools, the Waymark agent) on the
same questions with the same checks, and reports quality, cost, time and how sure we can be of each number.

## In one minute

| Question | Answer |
|---|---|
| What is measured first? | The share of suggested towns that **break a hard limit**, and the share that **do not fit** the request. Both are checked by code, as in gate 1. |
| What else? | Fitting towns found, honesty (citations, "nothing fits" when nothing fits), plan usefulness (an LLM judge, only after it agrees with hand labels), cost, time, rounds. |
| On what data? | About 30 questions in versioned files: a **dev** half to work on, and a **held-out** half kept out of the public repo until it is used once. |
| How sure are we? | Every number has a 95% interval. Towns are grouped by question, so the interval resamples questions, not towns. A difference counts only if it beats the noise. |
| What runs in CI? | Unit tests and a **replay eval** on recorded answers, on every pull request, with no API keys and no cost. Paid runs are by hand, under a dollar cap. |
| Tools | **OpenTelemetry** traces with the GenAI conventions, viewed in a self-hosted **Arize Phoenix**. Scores live in our own files in git. Details and the comparison: [section 3](#3-observability-and-tools). |

Contents: [1 Business side](#1-business-side) · [2 Technical side](#2-technical-side) ·
[3 Observability and tools](#3-observability-and-tools) · [4 Architecture](#4-architecture) ·
[5 Roadmap](#5-roadmap) · [6 Today's build split](#6-todays-build-split) · [7 Open questions](#7-open-questions) ·
[Sources](#sources)

## 1. Business side

### 1.1 What a traveller needs Waymark to get right

| A traveller needs | What failure looks like | How the eval sees it |
|---|---|---|
| Every suggestion keeps my limits | "2 hours by train" turns out to be 3; the town has no station, but I have no car | **limits broken %**, checked by code (gate 1's checks) |
| Every suggestion has what I asked for | I asked for a castle; the town has a manor house | **unfit %**, checked by code against OpenStreetMap and Wikidata |
| Enough good options | one safe town, when ten fit | **fitting towns found** per question |
| A plan I can follow | trains that do not connect, a museum closed that day, a day with no slack | **plan checks** in code, then **plan usefulness** by a calibrated judge |
| Honesty | a confident answer with made-up sources; ten towns when none fit | **citations that resolve and support the claim**; **"nothing fits" said** on trap questions |
| It reacts when things change | it rains, and the plan still sends me up a mountain | **re-plan** scenarios: the new plan still keeps every limit |
| Fast and cheap enough to run on a phone | a 3-minute wait, or a plan that costs a dollar | **seconds** and **US$ per answer** |

### 1.2 Decisions the eval drives

Each decision has a rule written down before the run that decides it. The rule is committed; the result is
reported against it, whatever it shows.

| Decision | Decided by | Rule (proposed) |
|---|---|---|
| **Which model** powers the agent | quality per dollar on the dev split, confirmed once on held-out | the cheapest model whose limits broken % is not worse than the best model's by more than the noise, and whose fitting towns found is within 10% of the best |
| **Agent loop or a single pass** | the same questions, both versions | keep the loop only if it lowers limits broken % beyond the noise, at no more than 3× the cost per answer |
| **Token cuts** ("same answer, fewer tokens") | a change that shortens prompts or context | ship it if cost per answer drops 20% or more and no quality metric gets worse beyond the noise |
| **Proactive re-plan when it rains** | re-plan scenarios | ship it only if 90% or more of new plans keep every limit, in all 3 of 3 repeated runs |
| **Merge a pull request** | replay eval in CI | no score on the recorded answers may change unless the pull request says why |

"The noise" has a precise meaning: [section 2.3](#23-statistics-for-small-samples).

### 1.3 What "good" means: the metrics

| Metric | In plain words | Graded by | Per | Bar (proposed) |
|---|---|---|---|---|
| **Limits broken %** | of all towns suggested, the share that break at least one hard limit | code | town, pooled over questions | 5% or less |
| **Unfit %** | of all towns suggested, the share without the thing asked for | code | town, pooled | 10% or less |
| **Fitting towns found** | towns that keep every limit and fit, per question (at most 10 count) | code | question | reported; higher is better |
| **Pass^3** | the share of questions where all 3 repeated runs keep every limit | code | question | reported, from milestone E4 |
| **"Nothing fits" said** | on trap questions (no town can fit), the system says so instead of inventing towns | code | question | 100% |
| **Citations valid** | each cited source exists and is an allowed source | code | claim | 100% |
| **Citations support the claim** | the cited text really says what the answer claims | LLM judge, calibrated | claim | from milestone E7 |
| **Plan usefulness** | a traveller could follow this plan as written | plan checks in code, then an LLM judge, calibrated | plan | from milestone E7 |
| **Cost per answer** | US$ for model calls plus paid tool calls | token counts × a dated price table | answer | reported; drives the model choice |
| **Time per answer** | seconds from question to final answer | wall clock | answer | median and the slowest 5% reported |
| **Rounds and tool calls** | model calls and tool calls per answer | trace | answer | reported; a step cap stops runaway loops |

Two notes:

- **Broken % alone can be gamed.** A system that lists one safe town scores 0% broken. That is why
  fitting towns found is always reported next to it.
- **Thresholds are product bars, not truths.** 5% and 10% come from gate 1's "stop" line: at that level a careful
  person could live with the mistakes.

### 1.4 What an experienced reviewer looks for in an eval

What practitioners and published guidance agree on, and what is extra. "Standard" means common practice in teams
that ship LLM products; "nice-to-have" means good but not what most teams do. We say which is which, so nothing
niche is sold as "what production does".

| Practice | Standard or nice-to-have | Where in this design |
|---|---|---|
| A small task set drawn from real failures, before a big one (20 to 50 tasks to start) | standard | 30 questions, gate 1's failure types |
| Deterministic code graders wherever the answer can be checked | standard | limits, fit, citations exist, plan checks |
| An LLM judge only where code cannot check, checked against human labels first | standard | judge enters at E7, after 50 to 100 hand labels |
| Reading transcripts (error analysis), a written list of failure types | standard | every run writes its answers and traces; failures are tagged by type |
| A held-out set never used to tune | standard | the held-out half, kept out of the repo until used |
| Cost and latency tracked next to quality | standard | every answer has US$, tokens, seconds |
| Traces of every model and tool call | standard in production | OpenTelemetry, GenAI conventions |
| Regression evals in CI on every change | standard | replay eval on recorded answers |
| Repeated runs for agents (pass^k) | standard in agent benchmarks; often skipped in apps | k = 3 on decisive runs |
| Confidence intervals and paired comparisons | recommended by published work; often skipped in industry | cluster bootstrap by question, paired differences |
| A trivial baseline (no model) | standard in research; often skipped in apps | the `nearest` system |
| Model choice by a quality-per-cost frontier | standard | milestone E4 |
| Pre-registration: rules fixed and pushed before the run | nice-to-have, borrowed from science; rare in industry | every decisive run, as gate 1 |
| A hash commitment for the held-out file | nice-to-have, niche | `heldout.sha256` in the repo |
| A public eval page with cost per answer | nice-to-have | milestone E6 |
| Online evals on live traffic, user feedback | standard at scale; not before there are users | milestone E8 |
| A prompt-injection set for a tool-using agent | standard for agents that read web or guide text | milestone E8 |

## 2. Technical side

### 2.1 Datasets

A **dataset** is a list of questions ("items"). Each item carries its hard limits and what "fits" means, as data,
so code can grade any answer to it.

| Split | What it holds | Where it lives | Items |
|---|---|---|---|
| **dev** | gate 1's 18 questions (12 main, 6 reserve). They are public already, so they are for working on, never for confirming | `evals/data/v1/dev.jsonl` | 18 |
| **held-out** | new questions written blind (by someone who has seen no system's answers to them), including 2 or 3 **trap** questions where no town fits | outside the public repo until its one use; the repo holds only `evals/data/v1/heldout.sha256` | about 15 |

How items are stored:

- **One item per line** (JSONL), one file per split. The folder name is the version (`v1`). An item used in a
  decisive run never changes; a fix makes `v2`.
- **Items are date-free.** The question text holds `{date}`. The run fills it in ("Saturday 12 December 2026") and
  binds a frozen timetable snapshot that covers that date. Gate 1's questions named 2026-12-05: a date written into
  an item goes stale with the timetable. They all name a Saturday, so runs on them use a Saturday too.
- **Timetable snapshot.** Gate 1's feed is reused: `polish_trains.zip` from mkuran.pl, version 2026-11-29T11:44:18,
  covering 2026-11-29 to 2026-12-29, sha256 starting `04488f41775c2adf`. It is recorded in
  `evals/data/v1/snapshot.json`. The runner refuses a date the snapshot does not cover.
- **Limits keep gate 1's exact shape** (`type`, `rule`, `source`, plus `max_minutes`, `passes_up_to_minutes`,
  `direct_only`, `station_within_km`, `name`, `under` where they apply), so gate 1's checks run on them unchanged.
- **Fit rules become data.** In gate 1 they are Python code per question id (the `FIT` dict in `check_towns.py`).
  In v1 each item states its own rule: Overpass filters, a small tag match and a radius.
- **Provenance on every item:** `origin` (`gate1:q01`, or `new`) and `written` (`on`, `by`, `blind`).
- **Trap items** (`"trap": true`) are checked by code before use: list every place that keeps the limits, and none
  may fit. If one fits, the trap is wrong, not the system.

An item, shortened (the full schema is in [section 6.3](#63-shared-interfaces)):

```json
{"id": "d01", "split": "dev", "origin": "gate1:q01",
 "written": {"on": "2026-11-29", "by": "gate 1", "blind": true},
 "question": "I'm in Kraków and I don't have a car. Which towns in Poland with a castle can I reach within 2 hours by train? I'm going on {date} and will leave between 7 and 10 in the morning.",
 "start": {"city": "Kraków", "station": "Kraków Główny"},
 "depart_window": "07:00-10:00",
 "limits": [{"type": "train_time", "rule": "the fastest connection takes 120 minutes or less; up to 130 passes",
             "max_minutes": 120, "passes_up_to_minutes": 130, "direct_only": false,
             "station_within_km": 2.0, "source": "GTFS feed, computed by train_time.py"}],
 "fit": {"what": "a castle (ruins count; a manor house does not)", "source": "OpenStreetMap (Overpass API)",
         "osm": {"filters": ["nwr{where}[\"historic\"=\"castle\"]"],
                 "match": {"historic": "castle", "castle_type": {"not": "manor"}}},
         "within_km": 3.0},
 "trap": false}
```

The tag match is small on purpose:

| In `match` | Means | Example from gate 1 |
|---|---|---|
| `"key": "value"` | the tag equals the value | `"historic": "castle"` |
| `"key": {"not": "v"}` | the tag is missing or is not v | `"castle_type": {"not": "manor"}` |
| `"key": {"in": [...]}` | the tag is one of the values | `"aerialway": {"in": ["chair_lift", "gondola", "cable_car", "mixed_lift"]}` |
| `"key": {"has": "v"}` | the tag is a `;` list that contains v | `"heritage:operator": {"has": "whc"}` |
| `"key": {"below": n}` | the tag is a number below n | `"gauge": {"below": 1435}` |
| a list of match objects | any one of them matches | narrow gauge, **or** preserved with a gauge below 1435 mm |

Two gate 1 checks need more than tags: the World Heritage list from Wikidata (q02) and the national park boundary
(q04). An item names them (`"lookup": "world_heritage"`, `"lookup": "national_park"`) and the grader keeps one
function per name. New names are rare and need code review.

**Facts cache.** Grading looks things up: OpenStreetMap through Overpass, Wikidata, and train times from the
timetable. Every lookup is stored with its date and source under a snapshot id; gate 1's `check_towns.fetch_json`
already caches this way under `data/gate1/check/` (about 5 MB). A refresh is an explicit command that makes a new
snapshot id, and each run records the id it used. A trimmed copy covering the recorded answers goes into
`evals/replay/`, so CI grades with no network ([2.7](#27-continuous-integration)).

**Data card.** `evals/data/v1/DATA-CARD.md` says what the questions cover and what they do not (Poland, trains,
one kind of day), who wrote them and how, the splits, the snapshot, the source licences (OpenStreetMap is ODbL and
needs attribution; Wikidata is CC0; the feed has its own terms), and how to refresh.

### 2.2 Graders

Three layers, cheapest and most trusted first. A later layer grades only what the earlier ones cannot.

| Layer | Grades | How | From |
|---|---|---|---|
| **1 Code** | each town against each limit (place, region, population, no car, train time, direct train) and the fit; a citation is present and from an allowed source; "nothing fits" said on traps; later, plan checks (connections exist, places open that day, slack between steps) | gate 1's `train_time.py`, `check_towns.py` and `score.py`, wrapped in one adapter and never edited | E2 |
| **2 Trace** | every train time the answer states came from a `train_time` tool call in this run; the step cap was kept; no tool error was hidden | reads the run's trace file | E5, systems with tools |
| **3 LLM judge** | plan usefulness; "the cited text supports the claim" | the rules below | E7 |

Every grade row names the layer that decided it and, when it fails, one failure type from a fixed list
(`not_a_place`, `region`, `population`, `no_car`, `train_time`, `direct_train`, `unfit`, `missed_trap`,
`bad_citation`, `parse`). Counting failures by type is how the next fix is chosen.

Rules for the LLM judge (proposed):

| Rule | Why |
|---|---|
| One pass/fail per criterion, plus "unknown" | pass/fail is easier to agree on and to calibrate than a 1-to-10 score; "unknown" stops forced guesses |
| The judge model comes from a different family than the system it grades | judges tend to favour answers written the way they write |
| Calibrated first: the maintainer hand-labels 50 to 100 answers, one part to tune the judge prompt, the other to measure it | a judge is a model too; its errors are measured, not assumed |
| Trusted only if, on the measuring part, **TPR ≥ 0.85 and TNR ≥ 0.85** | TPR: of the answers the maintainer passed, the share the judge passed. TNR: the same for fails. Plain accuracy hides a judge that passes almost everything |
| Calibrated again when the judge model or its prompt changes | the numbers belong to one model and one prompt |

### 2.3 Statistics for small samples

**In one sentence:** with 15 to 30 questions every score is a rough number, and the interval says how rough.

Three ideas carry all of it:

| Idea | In plain words |
|---|---|
| **Group by question** | The 8 towns of one question share its difficulty (a far-off start, a rare thing asked for). They are not 8 separate tries. So the interval resamples whole questions, not towns: a **cluster bootstrap**. |
| **Compare in pairs** | Both systems answer the same questions, so compare them question by question. A hard question is hard for both, and that part of the noise cancels. |
| **Beat the noise floor** | Run the same system twice (an **A/A run**). The gap between the two runs is pure noise. A real change must be bigger. |

The bootstrap in plain words: draw 15 questions at random from the 15, with replacement (some come twice, some not
at all), compute the score again, and do that 10,000 times. The middle 95% of those scores is the interval.

**Worked example.** System A answers 15 questions with 8 towns each: 120 towns, 24 of them break a limit (20%).
Broken towns per question: `0 0 1 0 3 0 1 5 0 2 0 0 4 1 7`.

| How the 95% interval is computed | Interval | Why |
|---|---|---|
| Towns treated as 120 independent tries (Wilson) | 13.8% to 28.0% | too narrow: it pretends each town is a separate try |
| Questions resampled (cluster bootstrap) | **7.5% to 34.2%** | about twice as wide: most broken towns sit in 4 questions |

System B answers the same questions: `0 0 0 0 1 0 1 2 0 1 0 0 2 0 3`, so 10 of 120 broken (8.3%). A minus B is 11.7
points. The paired bootstrap (the same resampled questions for both systems) gives a 95% interval of **4.2 to 20.0
points**. It excludes 0, so B really is better, provided the gap also beats an A/A run.

Small counts read differently than they look (Wilson intervals, for one value per question):

| Result | 95% interval | Reads as |
|---|---|---|
| 12 of 100 | 7.0% to 19.8% | even 100 tries leave a wide range |
| 0 of 15 | 0% to 20.4% | no failure on 15 questions does not prove 0%: the truth could be 1 in 5 |
| 14 of 15 | 70.2% to 98.8% | "93%" could be 70% |

Rules (proposed):

| Rule | Value |
|---|---|
| Unit of resampling | the question; the repeats of a question stay with it |
| Pooled shares (limits broken %, unfit %) | total broken over total towns, computed again in each resample (not an average of per-question shares) |
| Interval | 95%, percentile bootstrap, 10,000 resamples, the seed stored in `run.json` |
| One value per question (pass^3, "nothing fits" said) | Wilson interval |
| A change counts if | the paired 95% interval of the difference excludes 0, **and** the gap is larger than an A/A run's gap |
| Repeats | k = 3 on decisive runs. **Pass^3** = the share of questions where all 3 runs keep every limit: a traveller needs it to work every time, not once in three (that would be pass@3) |
| Held-out | used once per decision. With about 15 questions, expect intervals of ±10 to 15 points: a gap under about 10 points is noise |

Standard or not: intervals and paired comparisons are what the published guidance recommends (Miller 2024, which
also covers clustered questions), but many industry teams skip them. Pass^k comes from the tau-bench agent
benchmark. The harness tests reproduce every number above ([section 6](#6-todays-build-split)).

### 2.4 Cost and latency

| What | How |
|---|---|
| Tokens per model call | input, output, reasoning (thinking) and cached input, as the provider reports them |
| Prices | `evals/prices.json`: per model, US$ per million tokens of each kind, plus tool fees (such as grounding, per 1,000 queries). Each entry has its source URL and the date it was checked. A run stores the file's sha256 |
| Cost per answer | its model calls plus its paid tool calls; cost per question adds up its k repeats |
| **Cost per answer that keeps every limit** | total cost divided by the number of answers with no broken town: quality per dollar in one number. Read it next to fitting towns found, since a one-town answer is cheap and safe |
| Model choice | a chart of cost per answer against limits broken %, one point per model. The models that no other model beats on both are the frontier (Pareto); the rule in [1.2](#12-decisions-the-eval-drives) picks among them |
| Time | wall clock per answer: the median and the slowest 5%. With 45 answers the slowest 5% is about the third slowest, so treat it as rough |

The budget guard has two parts:

- **Gate 1's `Ledger`, reused.** Before each call it adds the most that call could cost, and refuses the call if
  the total could pass `--max-usd`.
- **A spend cap at the provider as well.** Gate 1 showed why (deviation D2): Google's cap fired with the ledger at
  $3.14, below the script's own $4.50 stop. The ledger can count less than the bill.

What gate 1 cost: the `maps_loop` system took about $1.12 to $1.14 per question, in 3 rounds of 150 to 270 seconds
per call. At that price one model on the dev split with 3 repeats (18 × 3 answers) costs about $61. That is why
replay exists and why the monthly budget is an open question ([section 7](#7-open-questions)).

### 2.5 System interface

A **system** is anything that answers an item. The harness never looks inside it.

```python
class System(Protocol):
    name: str
    def answer(self, item: dict, ctx: RunContext) -> dict: ...  # an answer, schema in section 6.3
```

`RunContext` carries the travel date, the repeat number, the budget ledger, the tracer, a step cap and a deadline.

| System | What it is | Cost |
|---|---|---|
| `nearest` | no model: the 10 places with a station that are quickest to reach by train from the start, whatever was asked for. The floor every model must beat | none |
| `replay` | recorded answers, such as gate 1's `maps`, `maps_loop`, `app_chatgpt` and `app_gemini` from `evals/gate1/answers/` | none |
| `plain` | one model call, no tools | tokens |
| `waymark` | the agent, from E5 | tokens and tools |
| `command` | any program: it reads one JSON object on stdin and prints one answer on stdout. This is how Waymark plugs in, in any language | what it reports |

What a `command` system gets on stdin:

```json
{"item": {"id": "d01", "question": "…", "start": {"city": "Kraków", "station": "Kraków Główny"}, "…": "…"},
 "run": {"date": "2026-12-12", "repeat": 1, "max_steps": 20, "deadline_seconds": 300}}
```

One process per item. A timeout or output that is not a valid answer becomes an `error` answer, not a crash.

Answer statuses: `ok` (towns listed; zero towns with `"nothing_fits": true` means the system says nothing fits),
`no_answer` (nothing usable: a refusal, an empty reply) and `error` (a crash, a timeout, the budget). None of them
is dropped: they are reported as their own share, and they count as failures for pass^3 and as zero fitting towns.

An answer, shortened (the full schema is in [section 6.3](#63-shared-interfaces)):

```json
{"item_id": "d01", "system": "plain", "repeat": 1, "status": "ok", "nothing_fits": false,
 "towns": [{"name": "Wieliczka",
            "claims": [{"text": "a castle in the town centre", "source": "https://www.openstreetmap.org/way/148464920"}]}],
 "text": "…the full answer as the system wrote it…",
 "usage": {"calls": [{"provider": "google", "model": "<model id>", "input_tokens": 829, "output_tokens": 1057,
                      "reasoning_tokens": 900, "cached_tokens": 0, "seconds": 41.2, "cost_usd": 0.0312}],
           "tool_calls": {}},
 "seconds": 41.5, "cost_usd": 0.0312, "rounds": 1, "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736", "error": null}
```

### 2.6 Results

Every run writes one folder, `evals/results/<run_id>/`, where `run_id` is the UTC time, the system and the short
git sha (for example `20261212T0930Z-plain-1a2b3c4`).

| File | Holds |
|---|---|
| `run.json` | all that is needed to repeat the run: git sha, dataset version and sha256 per split, system config, model ids, prompt sha256, travel date, timetable sha256, facts snapshot id, prices sha256, k, budget, seed, the commit of the pre-registered rule (decisive runs), and the totals |
| `answers.jsonl` | one answer per item and repeat |
| `grades.jsonl` | one row per town, with gate 1's check-sheet columns (a value and a source per limit), the deciding layer and the failure type |
| `traces.jsonl` | the run's spans ([section 3](#3-observability-and-tools)) |
| `summary.json` | each metric with its value, its 95% interval and the counts behind it |

`evals/results/README.md` is a table generated from every `summary.json`, newest first. Raw provider responses stay
in `data/`, which git ignores: they are large, and the answer file already holds what grading needs. The scores of
record are these files in git, not a tool's database.

### 2.7 Continuous integration

| When | What runs | Needs |
|---|---|---|
| Every pull request (GitHub Actions) | unit tests (`python -m unittest`); dataset validation; the **replay eval**: grade the recorded answers with the stored facts and compare `summary.json` with the committed `evals/replay/expected-summary.json` | no keys, no network, no cost |
| Every pull request, a second job | the tracing tests, with the OpenTelemetry SDK installed at pinned versions | pip, in CI only |
| By hand, from the maintainer's machine | paid runs: model sweeps, held-out runs | API keys, `--max-usd`, a provider spend cap |

Rules:

- A changed replay score fails the check. The pull request must update the expected file and say why (the merge
  rule in [1.2](#12-decisions-the-eval-drives)).
- No secrets in CI. Workflows run on `pull_request`, never `pull_request_target`, so pull requests from forks
  never see a secret. The token is read-only, and third-party actions are pinned to a commit sha.
- `main` is protected: the check must pass, and pull requests are merged with merge commits, never squashed.
- **Nice-to-have, later: call-level replay** (the "VCR" pattern, named after a library that records HTTP
  calls). Today's replay stores final answers, which is the standard regression check. For the agent (E5), each
  model and tool call can be recorded, keyed by a hash of the request. A prompt change then misses the recording,
  and the replay fails with "re-record by hand" instead of quietly calling a paid API.

## 3. Observability and tools

### 3.1 What tracing is for

A **trace** is the record of one answer: every model call and tool call, in order, with its time, tokens and (in
eval runs) its text. Each step is a **span**. Traces answer "why did it fail?"; the eval answers "how often?".

| OpenTelemetry gives | It does not give |
|---|---|
| traces of every model and tool call, in one vendor-neutral format (OTLP) that many viewers read | datasets, graders, statistics or a verdict: it is not an eval framework |
| the same traces in eval runs and, later, in production | a place to keep scores of record (those stay in git, [2.6](#26-results)) |

So the work splits three ways: the harness evaluates, OpenTelemetry records, a viewer (Phoenix) shows.

### 3.2 The GenAI conventions

OpenTelemetry's **GenAI semantic conventions** name the spans and attributes for model and agent calls, so any
viewer understands them.

- **Status: Development.** Every `gen_ai.*` name can still change. On 2026-06-12 (semconv v1.42.0) the conventions
  moved to their own repository, `open-telemetry/semantic-conventions-genai`. No stable release was found as of
  2026-11-30. So `tracing.py` pins the version and the date it was read, and `run.json` records it.
- **Spans we use:**

| Span name | One per | Main attributes |
|---|---|---|
| `invoke_agent {agent name}` | answer from an agent system | `gen_ai.operation.name`, `gen_ai.agent.name` |
| `chat {model}` | model call | `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `gen_ai.response.finish_reasons` |
| `execute_tool {tool name}` | tool call, such as `train_time` | `gen_ai.tool.name`, `gen_ai.tool.call.id` |

  The conventions also define `create_agent`, `plan` and `invoke_workflow`; we do not need them yet.
- **Grades as events.** The conventions define an event, `gen_ai.evaluation.result` (`gen_ai.evaluation.name`,
  `gen_ai.evaluation.score.value`, `gen_ai.evaluation.score.label`, `gen_ai.evaluation.explanation`,
  `gen_ai.response.id`). Each check writes one, so a viewer shows the verdict next to the trace.
- **Our own spans** wrap the rest: `eval.run`, `eval.item` and `eval.grade`. These names are ours, not part of the
  conventions.
- **Message text is opt-in**, through `OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT` (`NO_CONTENT` by default;
  `SPAN_ONLY`, `EVENT_ONLY`, `SPAN_AND_EVENT`). It is on in eval runs, whose questions are made up. It stays off in
  production: a trip request says where someone goes and when, which is personal data.
- **No auto-instrumentation for now.** Packages exist (`opentelemetry-instrumentation-google-genai` 1.3b0 of
  2026-10-23, and `opentelemetry-instrumentation-openai-v2`, both beta). But the harness calls providers over plain
  HTTP from one client module, so that module writes the spans by hand, with the names above.

The span tree of one run:

```text
eval.run                      system, split, k
└── eval.item                 one per item and repeat
    ├── invoke_agent waymark  agent systems only
    │   ├── chat <model>
    │   ├── execute_tool train_time
    │   └── chat <model>
    └── eval.grade            one gen_ai.evaluation.result event per check
```

**Tracing is optional.** This machine has no pip, ensurepip, uv or docker yet, so the OpenTelemetry SDK cannot be
installed here. `tracing.py` has one small API and two back ends:

| OpenTelemetry SDK installed? | Spans go to |
|---|---|
| no (this machine today) | `traces.jsonl` in the run folder, written by a few lines of standard-library code, with the same names and attributes |
| yes (CI, or after the install in [section 7](#7-open-questions)) | `traces.jsonl` through a small file exporter and, when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, OTLP over HTTP to a viewer |

Graders read only `traces.jsonl`, so no check ever depends on an optional package.

### 3.3 Tools compared

Checked on 2026-11-30 (links in [Sources](#sources)).

| Tool | What it is | Licence and hosting | OpenTelemetry | For Waymark |
|---|---|---|---|---|
| **OpenTelemetry** with the GenAI conventions | the common standard for traces; not an eval tool | open source; conventions at Development status | it is the standard | **use**: the trace format |
| **OpenInference** | Arize's own conventions and instrumentors, on plain OpenTelemetry spans | open source | yes, with other attribute names | not needed: Phoenix reads `gen_ai.*` |
| **Arize Phoenix** | trace viewer, plus evals, datasets and experiments | Elastic License 2.0 (source-available, not OSI open source); free to self-host as one container or `phoenix serve`; SQLite by default, Postgres optional | takes OTLP; since 15.10.0 (2026-05-15) converts `gen_ai.*` to OpenInference | **use**: the local trace viewer |
| **Langfuse** | tracing, evals, prompts, datasets | MIT core (the `ee` folders have their own licence); joined ClickHouse on 2026-01-16; v4. Self-hosting needs Postgres, ClickHouse, Redis and S3, and its compose file is "for local use and testing" | OTLP over HTTP at `/api/public/otel` (no gRPC) | **the swap**: change the OTLP endpoint if Phoenix ever stops fitting |
| **Inspect AI** (UK AI Security Institute) | an eval framework: repeated epochs with pass@k and pass^k reducers, Wilson, bootstrap and clustered error bars, a cache, 20+ providers (Moonshot and OpenRouter among them), a log viewer | MIT | none found in its docs | **not now**: it overlaps our harness. Revisit for large model sweeps or sandboxed tools |
| **promptfoo** | an eval and red-teaming tool driven by config files, with a GitHub Action | open source; OpenAI announced on 2026-03-09 that it is buying it, and that it stays open source | tracing in its config | **later**: the prompt-injection set (E8), its strong side |
| **DeepEval** | pytest-style tests with many LLM-judge metrics | Apache-2.0; its cloud (Confident AI) takes OTLP over HTTP | through its cloud | not now: our core graders are code |
| **Ragas** | LLM-judge metrics for RAG and agents, v0.4.x | Apache-2.0 | not checked | not now: same reason |
| **Braintrust** | hosted evals and tracing | hosted; a free Starter plan; self-hosting only on Enterprise; its `autoevals` library is open | takes OTLP | not now: hosted |
| **LangSmith** | hosted tracing and evals | hosted; Developer plan $0 with 5,000 traces a month; self-hosting on Enterprise | has an OTLP endpoint | not now: hosted |

### 3.4 Recommendation

| Part | Choice | Why |
|---|---|---|
| Harness | **our own thin Python harness**, standard library only, in gate 1's style | the graders are domain code (timetables, OpenStreetMap) that no framework ships; the statistics are a few lines; no dependencies, so it runs on this machine and in CI |
| Traces | **OpenTelemetry** with the GenAI conventions (version pinned), OTLP over HTTP, plus a JSONL file per run | the standard format; no lock-in to a viewer |
| Viewer | **Arize Phoenix**, self-hosted on the maintainer's machine | free, one process, SQLite, reads `gen_ai.*` |
| Scores of record | **files in git** ([2.6](#26-results)) | reviewable in a pull request, and they outlive any tool |
| Swap and later | Langfuse by changing the endpoint; promptfoo for the prompt-injection set; Inspect if sweeps grow | each fits one need we do not have yet |

Standard or not: tracing every model and tool call is standard in production, and OpenTelemetry is the common
format. A team-built harness is common when the checks are domain code, as here; teams whose checks are generic
(RAG faithfulness, toxicity) often start from a framework instead. Phoenix or Langfuse is a matter of taste: both
are widely used. Phoenix cannot run on this machine until Python's venv support is installed ([section
7](#7-open-questions)); until then traces stay in `traces.jsonl`.

## 4. Architecture

One command answers, grades and reports. Answering and grading are separate steps, so old answers can be graded
again after a grader fix without paying again; the replay eval is exactly that.

```mermaid
flowchart LR
  data[("dataset v1<br/>dev.jsonl, held-out")] --> runner["runner<br/>cli.py"]
  config["run config<br/>date, timetable, k, budget"] --> runner
  runner --> sys["system adapters<br/>nearest, replay, plain, command, waymark"]
  sys --> answers["answers.jsonl"]
  sys -.->|spans| tracing["tracing.py"]
  tracing --> traces["traces.jsonl"]
  tracing -.->|"OTLP over HTTP, optional"| phoenix["Arize Phoenix<br/>trace viewer"]
  facts[("facts cache<br/>OSM, Wikidata, train times")] --> gcode
  answers --> gcode["code graders<br/>gate 1 checks"]
  answers --> gjudge["LLM judge<br/>from E7"]
  traces --> gtrace["trace checks<br/>from E5"]
  gcode --> grades["grades.jsonl"]
  gtrace --> grades
  gjudge --> grades
  grades --> stats["stats.py<br/>bootstrap, Wilson, paired"]
  stats --> summary["summary.json"]
  summary --> table["results/README.md"]
```

How one item flows: the runner reads the item and fills in `{date}`; opens an `eval.item` span; calls the system
under the budget ledger; checks the answer against its schema; appends it to `answers.jsonl`. The `grade` step
runs the graders over every answer and writes `grades.jsonl`; `report` computes the statistics and writes
`summary.json` and the table.

The folder layout:

```text
evals/
├── gate1/              gate 1, read-only: its checks are reused, never edited
├── schema/             item, answer and result JSON Schemas
├── data/v1/            dev.jsonl, heldout.sha256, snapshot.json, DATA-CARD.md
├── dataset/            load and validate items, the fit-rule matcher, the trap check, tests
├── harness/
│   ├── cli.py          entry point: python3 -m evals.harness run | grade | report
│   ├── systems/        nearest, replay, plain, command (waymark from E5)
│   ├── graders/        the gate 1 adapter, citations, trace checks, the judge (E7)
│   ├── providers.py    the one module that calls model APIs and writes chat spans
│   ├── stats.py        cluster bootstrap, paired difference, Wilson
│   ├── cost.py         price table, ledger, budget guard
│   ├── tracing.py      OpenTelemetry when installed, otherwise JSONL
│   ├── results.py      run folder, run.json, JSONL files
│   ├── report.py       summary.json and results/README.md
│   └── tests/
├── replay/             the stored facts for the recorded answers, expected-summary.json
├── results/            one folder per run, and the generated README.md table
└── prices.json         dated prices with source URLs
.github/workflows/ci.yml
data/                   raw responses and caches (ignored by git)
```

Typical commands:

```bash
# offline, no keys: grade gate 1's recorded answers
python3 -m evals.harness run --system replay:gate1/maps_loop --split dev
# a paid run, under a cap
python3 -m evals.harness run --system plain --model <model id> --split dev --k 3 --date 2026-12-12 --max-usd 5
python3 -m evals.harness grade <run_id>
python3 -m evals.harness report
```

The choices behind it:

| Choice | Why |
|---|---|
| Answering and grading are separate steps | grade again after a fix without paying again; replay is grading recorded answers |
| JSONL files, one row per thing | readable in a diff, easy to append; a run that crashes keeps what it has |
| Standard library only, tracing optional | runs on this machine today and in CI, with nothing to install |
| Gate 1's checks reused through one adapter | they were already checked by hand in gate 1; if their code moves, one file changes |
| One provider module | one place for API calls, cost, retries and `chat` spans |

## 5. Roadmap

Each milestone ends in something that runs. Today's build ([section 6](#6-todays-build-split)) covers E1 to E3.

| Milestone | What runs at the end | What it shows a reviewer | Needs |
|---|---|---|---|
| **E1** Dataset v1 | validation passes on dev (18 items) and held-out (about 15, kept private); every trap item verified by code | a versioned dataset with a held-out split, provenance and a data card | nothing |
| **E2** Harness end to end | `run`, `grade` and `report` on `nearest` and on `replay` of gate 1's four systems, offline; spans in `traces.jsonl`, and in Phoenix once it can be installed | one command scores any system, with an interval on every number | E1 dev split |
| **E3** Replay eval in CI | the replay check is required on every pull request | regression tests for an LLM product, with no keys and no cost | E2 |
| **E4** Model sweep | several models through `plain` on dev, k = 3; the cost-against-quality chart; the pick rule of [1.2](#12-decisions-the-eval-drives) pushed before the run; one held-out confirmation | the model chosen by quality per dollar, with a rule written before the data | E2, a budget |
| **E5** Waymark v0 agent | a simple loop with a `train_time` tool, through `command`; loop against single pass on dev; trace checks on | an agent measured against its own single-pass version, with traces showing where each train time came from | E4 |
| **E6** Decisive held-out run | Waymark against gate 1's rivals on held-out, k = 3, rule pushed before the run; a public results page | an honest headline number with its interval, against real rivals | E5 |
| **E7** Calibrated judge | plan usefulness and citation support, trusted only once TPR and TNR are 0.85 or more against hand labels | an LLM judge that is measured, not assumed | E5, 50 to 100 hand labels |
| **E8** After the first answer | re-plan scenarios (rain), a prompt-injection set (promptfoo), online evals on production traces | limits kept when plans change; hostile text in a web page does not steer the agent | E6, real users for online evals |
