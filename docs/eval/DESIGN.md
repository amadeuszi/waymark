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

Three notes:

- **Every share says how many items it covers.** A replayed system is graded only on the items it answered.
  Gate 1's `maps` answered q01 and q04, `maps_loop` q01, q04 and q07, the two apps q01 to q12, and none of them
  the reserve questions (d13 to d18). An item with no recorded answer is skipped, never counted as a failure, and
  n answered is reported next to every share (for `maps`, 2 of 18). A paired comparison uses only the items both
  systems answered.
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
| `"key": {"below": n}` | the tag is a whole number below n; in a `;` or `,` list the smallest whole number counts | `"gauge": {"below": 1435}` |
| `"key": {"missing": true}` | the tag is not set (`false`: it is set and not empty) | `"water": {"missing": true}` (lake rule, q08) |
| `"key": {"starts": [...]}` | the tag starts with one of the values, ignoring case | `"name": {"starts": ["Jezioro", "Zalew"]}` |
| a list of match objects | any one of them matches | narrow gauge, **or** preserved with a gauge below 1435 mm |

A match looks at one object. When a question needs two kinds of object, each in range (gate 1's r04, item d16: a beach area
**and** a coastline way, so d16 follows gate 1), the item adds an optional `all_of` list next to `match`: each part has a `what` and its
own `match`, and the place fits only if every part is matched by some object in range. Items without `all_of` read
as before.

Two gate 1 checks need more than tags: the World Heritage list from Wikidata (q02) and the national park boundary
(q04). An item names them (`"lookup": "world_heritage"`, `"lookup": "national_park"`) and the grader keeps one
function per name. New names are rare and need code review.

**Facts cache.** Grading looks things up: OpenStreetMap through Overpass, Wikidata, and train times from the
timetable. Every lookup is stored with its date and source under a snapshot id; gate 1's `check_towns.fetch_json`
already caches this way under `data/gate1/check/` (about 5 MB; in a worktree, under `$WAYMARK_DATA_DIR`, see
step 0 in [section 6](#6-todays-build-split)). A refresh is an explicit command that makes a new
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

Two places where the built harness differs from gate 1, on purpose: a name that matches no place in Poland breaks
`place` (`not_a_place`), decided by code alone (gate 1 left such a row unknown and settled it by hand; `grade` prints
any row where the sheet's hand-settled value differs). Populations gate 1 settled by hand stay `unknown` in the
harness. Same-name places: the harness takes the candidate that does best against the limits, and cannot apply
METHOD's "the one the answer describes" clause, since the answer schema has no place id or region. That is
lenient and can understate the broken share (79 of the 224 check-sheet rows had more than one place with that name; code picked 78 and an agent settled 1 by a manual lookup (Kalisz)).
And a town whose facts are not stored is not graded when grading offline (`graded: false`): it is counted, left
out of the shares, and never guessed.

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

**No variation, no zero-width interval.** When every question gives the same value (none or all of its towns
broken, or only one question), every bootstrap resample is identical and the interval would collapse to a point.
A share then uses a Wilson interval over the q questions as the tries, marked †. This is the worst case: the towns
of one question may break together, so q questions are worth q tries (Kish's effective sample size). Example: 0 of 18
towns broken over 2 questions reads "0.0% [0.0–65.8]†", as the report prints it, not "0.0% [0.0–0.0]". Like "0 of 15" above, it does
not prove 0%. A mean with no variation (fitting towns found, say) shows "no variation" instead of an interval.

Rules (proposed):

| Rule | Value |
|---|---|
| Unit of resampling | the question; the repeats of a question stay with it |
| Pooled shares (limits broken %, unfit %) | total broken over total towns, computed again in each resample (not an average of per-question shares) |
| Interval | 95%, percentile bootstrap, 10,000 resamples, the seed stored in `run.json` |
| One value per question (pass^3, "nothing fits" said) | Wilson interval |
| Every question gives the same value | Wilson over the q questions, marked † (`method: wilson_questions` in `summary.json`); a mean shows "no variation" (`no_variation`) |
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
| `replay` | recorded answers, such as gate 1's `maps`, `maps_loop`, `app_chatgpt` and `app_gemini` from `evals/gate1/answers/`; an item with no recorded answer is skipped | none |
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

**Replay skips what was never recorded.** Gate 1's recorded systems did not all answer every question (`maps` has
q01 and q04, `maps_loop` q01, q04 and q07, the apps q01 to q12, and nothing answered d13 to d18). Replay writes no
answer for an item it has no recording of, so the item is skipped: it is not a `no_answer` and never counts as a
failure. A recorded refusal is different: it was an answer, so it stays a `no_answer`. Every share is reported
with n answered next to it ([1.3](#13-what-good-means-the-metrics)). Replay calls no model, so it writes `eval.run`
and `eval.item` spans but no `chat` spans, and its answers keep `trace_id` null.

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
| `summary.json` | each metric with its value, its 95% interval, its method and the counts behind it, including `n_questions` (the questions behind that metric); `n_answered` of `n_items`; and `answers`, the answers counted by status (`ok`, `no_answer`, `error`) |

`evals/results/README.md` is a table generated from every `summary.json`, newest first. Its Answered cell reads
"N of 18, k errors" (for example "3 of 18, 1 error"; with k > 1 repeats it adds "of 36 answers"). An error answer
counts as answered, and is shown separately. **A system that did not run is never read as a score:** when every
answer of a run is an error (a program that is not there, a missing key), `run` warns with the first error, and
`report` shows the run as it is ("18 of 18, 18 errors", n/a in every quality cell; cost per answer and median time stay), warns, and exits 1. Raw provider responses stay
in `data/`, which git ignores: they are large, and the answer file already holds what grading needs. The scores of
record are these files in git, not a tool's database.

### 2.7 Continuous integration

| When | What runs | Needs |
|---|---|---|
| Every pull request (GitHub Actions) | unit tests (`python -m unittest`); dataset validation; the **replay eval**: grade the recorded answers with the stored facts and compare `summary.json` with the committed `evals/replay/expected-summary.json` (`report --expect`, which exits 1 on a difference) | no keys, no network, no cost |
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
data/                   raw responses and caches (ignored by git; WAYMARK_DATA_DIR can point elsewhere)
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
| **E2** Harness end to end | `run`, `grade` and `report` on `nearest` and on `replay` of gate 1's four systems, offline; spans in `traces.jsonl` (a replay has no `chat` spans: it calls no model), and in Phoenix once it can be installed | one command scores any system, with an interval on every number | E1 dev split |
| **E3** Replay eval in CI | the replay check is required on every pull request | regression tests for an LLM product, with no keys and no cost | E2 |
| **E4** Model sweep | several models through `plain` on dev, k = 3; the cost-against-quality chart; the pick rule of [1.2](#12-decisions-the-eval-drives) pushed before the run; one held-out confirmation | the model chosen by quality per dollar, with a rule written before the data | E2, a budget |
| **E5** Waymark v0 agent | a simple loop with a `train_time` tool, through `command`; loop against single pass on dev; trace checks on | an agent measured against its own single-pass version, with traces showing where each train time came from | E4 |
| **E6** Decisive held-out run | Waymark against gate 1's rivals on held-out, k = 3, rule pushed before the run; a public results page | an honest headline number with its interval, against real rivals | E5 |
| **E7** Calibrated judge | plan usefulness and citation support, trusted only once TPR and TNR are 0.85 or more against hand labels | an LLM judge that is measured, not assumed | E5, 50 to 100 hand labels |
| **E8** After the first answer | re-plan scenarios (rain), a prompt-injection set (promptfoo), online evals on production traces | limits kept when plans change; hostile text in a web page does not steer the agent | E6, real users for online evals |

## 6. Today's build split

Today's build covers milestones E1 to E3 ([section 5](#5-roadmap)). Two agents build it at the same time, each in
its own git worktree, and no file belongs to both. They can start at once because the interfaces between them are
fixed first ([6.3](#63-shared-interfaces)). Agreeing the interface before the code ("contract first") is standard
practice when two people build in parallel.

| | Workstream A: dataset | Workstream B: harness |
|---|---|---|
| Branch | `eval/dataset-v1` | `eval/harness` |
| Milestone | E1 | E2 and E3 |
| Ends with | 18 dev items that pass validation and match gate 1; the held-out split written, only its hash in the repo | `run`, `grade` and `report` on `nearest` and on `replay` of gate 1's systems, offline; the replay check in CI |
| Steps | setup step 0, then 11 commits | setup step 0, then 16 commits |
| Needs the other | nothing | from step 10: A's steps 2 to 6 |

**Gate 1 is still moving.** This split was written against `origin/gate-1` as merged into `eval/design` on
2026-11-30. Gate 1's town checks and scoring are still being finished: on that day `check-sheet.csv` had 191 rows,
90 of them not yet decided (86 of the Gemini app's, added that day, and 4 of ChatGPT's), and `score.py` refuses to
score while any row is undecided. The sheet may still change and grow. So every check below that uses gate 1's rows
runs against the rows decided at the time the workstream last merged gate 1, and runs again once gate 1 is merged
into `main`.

**Rules for both:**

- Branch from `eval/design`. End in a pull request into `main`, merged with a merge commit, never squashed.
- Change only the files you own (the tables below). `evals/gate1/` is read-only: import it, never edit it.
  The root `.gitignore` stays as it is. One exception, added by A: `evals/.gitignore`. The root pattern `data/`
  (local downloads) also matched `evals/data/`, where the committed datasets live and which would have stayed
  hidden, so `evals/.gitignore` re-includes `/data/`. It also ignores `heldout*.jsonl` anywhere under `evals/`,
  so a copy of the private held-out split cannot be staged by mistake.
- Python 3.14, standard library only. Tracing (OpenTelemetry) is the one optional dependency, and only B has it.
- Tests run with `python3 -m unittest` from the repo root, with no network and no keys (each test folder has an
  `__init__.py`, so discovery finds it). Each step lands with its tests.
- One commit per step, with a short plain message. Push after every 2 commits. Before each push, check the outgoing
  diff for keys and personal data.
- A change to a shared interface is its own commit, and the other workstream hears about it before it lands.
- Newer gate 1 data comes in by merge only: merge `origin/gate-1` (or `main`, once gate 1 is merged into it) with
  a merge commit when you need it. No rebase, no squash, no files copied across.

**Step 0 for both: reach the local data (setup, no commit).** Gate 1's facts cache (`data/gate1/check/`, about
5 MB) and the timetable (`data/gtfs/polish_trains.zip`, about 37 MB) are ignored by git, so they live only in the
main checkout; a new worktree has no `data/` folder. New code finds them through one environment variable,
`WAYMARK_DATA_DIR` ([6.3](#63-shared-interfaces)): the folder that holds `gate1/check/` and `gtfs/`, by default
`data/` at the repo root. The maintainer's setup points it at the main checkout's `data/` (on the maintainer's
machine, `~/life/waymark/data`). From inside any worktree:

```bash
export WAYMARK_DATA_DIR="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")/data"
ls "$WAYMARK_DATA_DIR/gate1/check" "$WAYMARK_DATA_DIR/gtfs/polish_trains.zip"   # both must exist
export WAYMARK_HELDOUT_DIR=<private folder>   # A only, for step 10 (open question 3)
```

- An agent whose shell forgets variables between commands writes `WAYMARK_DATA_DIR=… ` in front of each command
  that needs the data. Unit tests never need it: they use small fake tables and feeds.
- No absolute path goes into code or committed config; the code only reads the variable.
- Gate 1's `check_towns` builds its paths from its own file (`CHECK_DIR`, `CACHE_DIR` = `CHECK_DIR / "overpass"`,
  `GTFS_PATH`), so in a worktree it would miss the cache and call Overpass again. Code that calls it (A's
  `trap_check.py`, B's `graders/gate1.py`) first sets those three module constants from `WAYMARK_DATA_DIR`. Gate 1
  reads them when a function runs, so its files stay unchanged.
- A symlink `data` → the main checkout's `data/` would also work, but `.gitignore`'s `data/` matches only a
  folder, not a symlink named `data`, so `git add -A` would commit it. It would need its own line in
  `.git/info/exclude` (`.gitignore` stays as it is), checked with `git check-ignore -v data`. The variable avoids
  that.

**Merge order.** The pull requests go into `main` one at a time, each after the one before it:

```text
gate-1  ──►  eval/design  ──►  eval/dataset-v1 (A)  ──►  eval/harness (B)
                  │
                  └── A and B both branch from here
```

B goes last because from step 10 it uses A's code. B gets that code early: once A has pushed step 6, B merges
`origin/eval/dataset-v1` into its own branch (a merge commit, no rebase). After A's pull request is in `main`, B's
pull request shows only B's own changes.

### 6.1 Workstream A: dataset v1

**Branch** `eval/dataset-v1`. **In scope:** the item schema; gate 1's 18 questions as v1 items; the loader, the
validator, the fit-rule matcher and the trap check; the snapshot record; the held-out split; the data card.
**Out of scope:** answering and grading (B); new `lookup` names beyond `world_heritage` and `national_park`; any
edit to `evals/gate1/`.

A's agent also writes the held-out questions (the default of [open question 3](#7-open-questions)), so it must stay
blind: it never opens gate 1's answers (`evals/gate1/answers/`, `check-sheet.csv`, `BASELINES.md`, `RUN-LOG.md`).

| A owns | What it is |
|---|---|
| `evals/schema/item.schema.json` | the item schema, copied from [6.3](#63-shared-interfaces) |
| `evals/data/v1/dev.jsonl` | the 18 dev items |
| `evals/data/v1/heldout.sha256` | the hash of the held-out file; the file itself stays outside the repo |
| `evals/data/v1/snapshot.json` | the timetable snapshot and the facts snapshot id |
| `evals/data/v1/DATA-CARD.md` | the data card ([2.1](#21-datasets)) |
| `evals/dataset/**` | `__init__.py`, `jsonschema_lite.py`, `fit_rule.py`, `convert_gate1.py`, `load.py`, `validate.py`, `trap_check.py`, `tests/` |

Step 0 is setup and makes no commit; steps 1 onward are one commit each, about 5 to 10 minutes:

| # | Step | Done when |
|---|---|---|
| 0 | Setup: step 0 of [section 6](#6-todays-build-split), `WAYMARK_DATA_DIR` and `WAYMARK_HELDOUT_DIR` set | the `ls` check passes; the held-out folder exists outside the repo |
| 1 | Copy [`schema/item.schema.json`](schema/item.schema.json) to `evals/schema/` | the two files are equal |
| 2 | `jsonschema_lite.py`: `validate(instance, schema) -> list[str]` for the subset the two schemas use: `type` (with `null` and lists of types), `required`, `properties`, `additionalProperties` (false or a schema), `enum`, `pattern`, `minLength`, `minItems`, `minProperties`, `minimum`, `exclusiveMinimum`, `items`, local `$ref`, `oneOf`, `anyOf` | each keyword has a passing and a failing test; the examples in 2.1, 2.5 and 6.3 pass their schemas |
| 3 | `fit_rule.py`: `fit_matches(match, tags) -> bool`, the tag-match grammar of [2.1](#21-datasets) | each form of `match` keeps one tag set and drops another in a test |
| 4 | `convert_gate1.py`: gate 1's `queries.json` to 18 items, `d01` to `d12` from `q01` to `q12`, then `d13` to `d18` from `r01` to `r06`. Limits copied unchanged; the date in each question replaced by `{date}`; the fit rule of each question taken from a hand-written table in the script; `origin` `gate1:qNN`; `written` 2026-11-29, by "gate 1", blind | the script prints 18 items |
| 5 | `snapshot.json`: the timetable file, its URL, version, first and last day covered and sha256 (from gate 1's `METHOD.md`), and the facts snapshot id | a test: a date inside the range passes, one outside fails |
| 6 | `dev.jsonl`, written by step 4; `load.py` with `load_split` and `load_snapshot` ([6.3](#63-shared-interfaces)) | `load_split("dev")` returns 18 valid items in file order; `load_snapshot()` returns the record of step 5 |
| 7 | Equivalence tests against gate 1, for all 18: the limits equal `queries.json`; the Overpass filters equal the strings in gate 1's `FIT` dict; `fit_matches` gives the same verdict as `FIT[...]["keep"]` on a keep set and a drop set of tags | the tests pass |
| 8 | `validate.py`, run as `python3 -m evals.dataset.validate <file.jsonl>`: the schema, plus what a schema cannot check: unique ids, the id prefix matches the split (`d` dev, `h` held-out), `{date}` exactly once, the fields each limit type needs (`max_minutes` for `train_time`, `under` for `population`, and so on) | exits 0 on `dev.jsonl`; on a copy with one broken field it exits 1 and prints `file:line: field: problem` |
| 9 | `trap_check.py`: for a trap item, list the places that keep every limit (starting from gate 1's `station_table` for the start station), run the fit check on each, print the ones that fit. Real runs read the timetable and the facts from `WAYMARK_DATA_DIR` (step 0) | a test on a small fake table: 0 fits passes, 1 fit fails |
| 10 | The held-out split: about 15 new items (`h01` onwards), 2 or 3 of them traps, the same kinds of request as dev with new starts and new things asked for. Written as `heldout.jsonl` to `$WAYMARK_HELDOUT_DIR`, the private folder the maintainer names, outside the repo; checked with `validate.py` and `trap_check.py` (on the data of step 0); only `heldout.sha256` committed. The longest step, about 30 minutes | 13 to 17 items; every trap fits 0 places; the hash matches the file; no held-out text in any commit |
| 11 | `DATA-CARD.md` | it covers scope, writers, splits, snapshot, licences and how to refresh ([2.1](#21-datasets)) |

**Acceptance criteria (A):**

- `python3 -m unittest` passes with the standard library only and no network.
- `validate.py` exits 0 on `dev.jsonl`. A copy with one broken field fails, naming the file, the line and the field.
- The 18 dev items match gate 1: the same limits, the same Overpass filters, the same keep and drop verdicts.
- Held-out: 13 to 17 items in the private folder, 2 or 3 traps that each fit 0 places on the snapshot, a committed
  hash that matches the file, and no held-out question in git history.
- The data card is complete.

**Depends on:** nothing to start. Step 10 needs the private folder, named by the maintainer, and runs with the
default of [open question 3](#7-open-questions) until it is answered.

### 6.2 Workstream B: harness

**Branch** `eval/harness`. **In scope:** the answer and result schemas; the command line (`run`, `grade`,
`report`); the systems `nearest`, `replay`, `plain` and `command`; the gate 1 grader adapter; citation and trap
grading; statistics; cost and the budget guard; tracing; the results folder; the replay eval in CI. **Out of
scope:** the dataset files and their loader (A); the `waymark` system and the trace checks (E5); the LLM judge
(E7); paid runs (by hand, once the budget is set: [open question 1](#7-open-questions)); any edit to
`evals/gate1/`.

| B owns | What it is |
|---|---|
| `evals/schema/answer.schema.json` | the answer schema, copied from [6.3](#63-shared-interfaces) |
| `evals/schema/result.schema.json` | the shapes of `run.json`, a `grades.jsonl` row and `summary.json` |
| `evals/harness/**` | `__init__.py`, `__main__.py`, `cli.py`, `systems/`, `graders/`, `providers.py`, `stats.py`, `cost.py`, `tracing.py`, `results.py`, `report.py`, `paths.py`, `requirements-tracing.txt`, `README.md`, `tests/` |
| `evals/replay/**` | the stored facts for the recorded answers, `expected-summary.json` |
| `evals/results/**` | the run folders and the generated `README.md` table |
| `evals/prices.json` | dated prices with source URLs ([2.4](#24-cost-and-latency)) |
| `.github/workflows/ci.yml` | the CI ([2.7](#27-continuous-integration)) |

Step 0 is setup and makes no commit; steps 1 onward are one commit each, about 5 to 10 minutes:

| # | Step | Done when |
|---|---|---|
| 0 | Setup: step 0 of [section 6](#6-todays-build-split), `WAYMARK_DATA_DIR` set | the `ls` check passes |
| 1 | Copy [`schema/answer.schema.json`](schema/answer.schema.json) to `evals/schema/`; write `result.schema.json` | a test loads both; the answer examples in 2.5 and 6.3 have every required field |
| 2 | The package: `__main__.py`, `cli.py` with `run`, `grade` and `report`; the `System` protocol and `RunContext` of [2.5](#25-system-interface). Until step 10, items come from `--items <file.jsonl>`, read line by line; a test fixture holds 3 items | `python3 -m evals.harness --help` lists the three commands |
| 3 | `results.py`: the run id, the run folder, `run.json`, appending JSONL rows | a test writes a run folder and reads it back; rows written before a crash are kept |
| 4 | `cost.py` and `prices.json`: tokens times dated prices, plus tool fees; gate 1's `Ledger` reused (imported, or wrapped if its prices are tied to one model) | a test: a call that could pass `--max-usd` is refused before it is made |
| 5 | `tracing.py`: one small API (a span as a context manager, an event) and two back ends ([3.2](#32-the-genai-conventions)) | tests pass on the JSONL back end; the OpenTelemetry tests are skipped when the package is missing |
| 6 | `stats.py`: Wilson, the cluster bootstrap, the paired bootstrap difference | tests reproduce [2.3](#23-statistics-for-small-samples): Wilson to 0.1 point, the bootstraps within 1 point (seed 1, 10,000 resamples) |
| 7 | The systems `replay` (gate 1's recorded answers in `evals/gate1/answers/`, mapped `q01` to `d01` and so on) and `nearest` (gate 1's `station_table`, the 10 quickest places) | `replay` turns every recorded answer of the 4 gate 1 systems (as of B's last gate 1 merge) into a valid answer with `trace_id` null, and skips the items with no recorded answer: on dev, `maps` gives 2 answers and 16 skipped, none of them a failure; `nearest` lists the reachable places quickest first, at most 10, on gate 1's small test feed |
| 8 | `providers.py` and the `plain` system: model calls over standard-library HTTP as gate 1 does, `chat` spans, usage turned into cost | tests pass with a fake provider; no test calls a paid API |
| 9 | The `command` system: one process per item, JSON on stdin, an answer on stdout | tests with a tiny script: a good answer, bad JSON, a timeout and a crash; the last three become `error` answers |
| 10 | Merge `origin/eval/dataset-v1` (after A's step 6). `--split dev` loads items with A's `load_split`; every answer is checked with A's `validate`, and an invalid one becomes an `error` answer | `run --system replay:gate1/maps_loop --split dev` writes valid answers |
| 11 | `graders/gate1.py`, the one adapter to gate 1's checks: it turns an item into the shapes gate 1's functions expect, grades the fit with the item's rule through A's `fit_matches`, and writes `grades.jsonl` rows with gate 1's check-sheet columns, the deciding layer and the failure type. For gate 1's items it builds the same Overpass query text as gate 1, so the stored facts in `$WAYMARK_DATA_DIR/gate1/check/` (step 0) are reused | the graded rows of gate 1's 4 systems match, on the verdict columns, every row of `check-sheet.csv` that was decided when B last merged gate 1 (gate 1 writes today's date into the source text, so sources are not compared); once `score.py` scores the sheet, the shares it reports match too. Checked again after gate 1 is merged into `main` |
| 12 | Citation and trap grading: a claim's source is present and on an allowed list (one constant, reviewed in the pull request); a trap item answered with towns is a `missed_trap`. Checking that each source resolves is left for later | each failure type of [2.2](#22-graders) that code can give has a test |
| 13 | `report.py`: `summary.json` (each metric with its value, 95% interval and counts, `n_questions` among them; `n_answered` and `answers` at the top) and `evals/results/README.md` | a report on the replay runs shows every code-graded metric of [1.3](#13-what-good-means-the-metrics) with an interval |
| 14 | `evals/replay/`: the facts trimmed to what the recorded answers need (copied from `$WAYMARK_DATA_DIR/gate1/check/`), and `expected-summary.json`; the four replay runs committed as the first results | with the network blocked, `run`, `grade` and `report` reproduce `expected-summary.json` exactly |
| 15 | `ci.yml`: on `pull_request` only, a read-only token, actions pinned to a commit sha. Job 1: unit tests, `validate.py` on dev, the replay eval against the expected summary. Job 2: installs `requirements-tracing.txt` (pinned versions, each released at least 2 weeks earlier and checked on OSV.dev) and runs the tracing tests | CI is green with no secrets; the replay check fails when one number in `expected-summary.json` is changed (tried locally, not pushed) |
| 16 | `evals/harness/README.md`: how to run, how to add a system, how to read the results | a reader can run the replay eval from it alone |

**Acceptance criteria (B):**

- `python3 -m unittest` passes with the standard library only, no network and no keys.
- `run`, `grade` and `report` on `replay` of each gate 1 system work offline and write the run folder of
  [2.6](#26-results), `traces.jsonl` included (`eval.run` and `eval.item` spans, no `chat` spans).
- Replay grades only the items a system answered: an item with no recorded answer is skipped, never a failure,
  and `summary.json` and the results table show n answered next to every share (on dev today: `maps` 2,
  `maps_loop` 3, each app 12, of 18 items).
- The grades of gate 1's 4 systems match every row of `check-sheet.csv` that was decided when B last merged
  gate 1, and the shares `score.py` reports once it scores the sheet (it refuses while any row is undecided). The
  check runs again once gate 1 is merged into `main`; a difference is fixed, or explained in B's pull request.
- `nearest` runs, grades and reports on dev, on the maintainer's machine (free; it needs the local timetable file
  through `WAYMARK_DATA_DIR`, and the network once for facts).
- The `--max-usd` refusal is tested, and no test calls a paid API.
- The statistics tests reproduce [2.3](#23-statistics-for-small-samples).
- CI is green with no secrets, fails when the replay summary changes, and its tracing job shows `gen_ai.*`
  attributes on the spans of a fake provider call. Making the replay check required (E3) is a repository setting
  the maintainer turns on once B is merged.

**Depends on:** nothing for steps 0 to 9. Steps 10 to 16 need A's steps 2 to 6 pushed (`validate`,
`fit_matches`, `snapshot.json`, `load_split`, `load_snapshot`, `dev.jsonl`). If B gets there first, it says so
and waits.

### 6.3 Shared interfaces

The two schemas are files next to this document, so both agents copy the same text at step 1. All the examples in
this document pass them. These copies are the design-time version of 2026-11-30; once the build is merged, the
files in `evals/schema/` are the ones in force.

| Interface | Where | Owner | Used by |
|---|---|---|---|
| Item schema | [`schema/item.schema.json`](schema/item.schema.json), copied to `evals/schema/` | A | B: reads items and grades against them |
| Answer schema | [`schema/answer.schema.json`](schema/answer.schema.json), copied to `evals/schema/` | B | every system; A's validator is tested on its examples |
| `load_split(name: str, root: Path = Path("evals/data/v1")) -> list[dict]` | `evals/dataset/load.py` | A | B from step 10. The items of one split, validated, in file order; raises `ValueError` naming the file and line. The held-out split loads with `root` set to the private folder |
| `load_snapshot(root: Path = Path("evals/data/v1")) -> dict` | `evals/dataset/load.py` | A | B from step 10: the runner refuses a date the snapshot does not cover |
| `validate(instance, schema: dict) -> list[str]` | `evals/dataset/jsonschema_lite.py` | A | B: checks every answer. Empty when valid; otherwise one message per problem, with its JSON path |
| `fit_matches(match: dict \| list, tags: dict[str, str]) -> bool` | `evals/dataset/fit_rule.py` | A | B: grades the fit |
| `WAYMARK_DATA_DIR`, an environment variable: the folder holding `gate1/check/` and `gtfs/`; unset means `data/` at the repo root | read by `data_dir()` in `evals/dataset/load.py` (A) and in `evals/harness/paths.py` (B), each its own copy of the same few lines | both | everything that reads the facts cache or the timetable ([step 0](#6-todays-build-split)) |

What the schemas cannot say on their own:

- **Item ids:** `d01` to `d18` for dev, in gate 1's order (`q01` to `q12`, then `r01` to `r06`); `h01` onwards for
  held-out.
- **`{date}`** appears exactly once in `question` (the schema checks that it is there; `validate.py` checks once).
- **`fit`** has `osm`, `lookup` or both. Each Overpass filter holds `{where}`, which the grader fills with a radius
  around the town or the town's own area, as gate 1 does.
- **`nothing_fits`** is true only with status `ok` and zero towns.
- **`seconds`, `cost_usd` and `trace_id`** may be `null` when nothing measured them: replayed chat-app answers
  recorded no cost; a replayed answer keeps `trace_id` null because the recorded system left no trace (the
  harness still writes `eval.run` and `eval.item` spans around it, with no `chat` spans); a crashed command
  reports nothing. A system that runs fills them in.
- **`repeat`** counts from 1.

An answer that failed, in full:

```json
{"item_id": "h04", "system": "command", "repeat": 2, "status": "error", "nothing_fits": false, "towns": [],
 "text": "", "usage": {"calls": [], "tool_calls": {}}, "seconds": 300.0, "cost_usd": null, "rounds": 0,
 "trace_id": null, "error": "timeout after 300 s"}
```

## 7. Open questions

Three questions for the maintainer. Each has a default, and the work follows the default until the question is
answered.

**1. What is the monthly budget for paid runs?**

Replay, `nearest` and CI cost nothing. Paid runs are the model sweep (E4), the agent (E5) and the held-out runs
(E6). Estimates at gate 1's measured prices ([2.4](#24-cost-and-latency)):

| Run | Answers | Cost per answer in gate 1 | Total |
|---|---|---|---|
| `plain`, one model, dev, k = 3 | 54 | about $0.16 (one call, no tools, high thinking; gate 1's dry run) | about $8 |
| `plain`, one model, held-out confirmation, k = 3 | about 45 | about $0.16 | about $7 |
| a model with tools in a 3-round loop (gate 1's `maps_loop`), dev, k = 3 | 54 | about $1.13 | about $61 |

The $0.16 comes from a single throwaway question, so read it as rough; cheaper models cost less.

**Proposed default: US$20 a month**, also set as the provider's spend cap (gate 1 showed the cap is needed as well
as the ledger). That covers one model on dev plus its held-out confirmation, or two models on dev. A sweep of four
models takes two months, and an agent loop at gate 1's prices needs a cheaper model or fewer questions. Until the
budget is confirmed: no paid runs, except smoke calls under $1 in total.

**2. Install Python's venv support so OpenTelemetry and Phoenix can run on this machine?**

The machine has no pip, ensurepip, uv or docker, so the OpenTelemetry SDK and Phoenix cannot be installed. The fix
is one package, `python3.14-venv`, from Ubuntu's own apt repository. It needs sudo, so the maintainer runs it after
a vulnerability check. The two packages then go into a project venv, at pinned versions. Phoenix is a local web
server, so it listens on a port: it should listen on localhost only.

**Proposed default: not yet.** Nothing in today's build needs it. Traces go to `traces.jsonl` in each run folder,
and the OpenTelemetry back end is tested in CI only ([2.7](#27-continuous-integration)). Install it before E5, when
traces of the agent's loop are worth looking at in a viewer.

**3. Who writes the held-out questions: the maintainer, or an agent that has seen no system's answers?**

| Writer | For | Against |
|---|---|---|
| The maintainer | knows what real trips need; natural wording | also builds the agent: will remember the questions while tuning it |
| A fresh agent | blind to every system's answers; quick | may write stiffer questions, or bunch them on the easy kinds |

**Proposed default: an agent**, workstream A's (step 10 of [6.1](#61-workstream-a-dataset-v1)), which never opens
gate 1's answers. To stay blind, the maintainer sees only a summary before the hash is committed (how many
questions of each kind, the start cities, the traps), not the questions themselves. Both splits are checked by
code anyway: `validate.py` for the shape, `trap_check.py` for the traps. Where it lives by default: one file,
`heldout.jsonl`, in `$WAYMARK_HELDOUT_DIR`, which the maintainer sets to a `heldout/v1/` folder in their private,
backed-up plans repository, outside this public one; if the variable is unset, step 10 stops and asks. Standard or
not: a held-out set is standard; hiding its questions from the person who tunes the system is what public
benchmarks with hidden test sets do, and rare in product teams. It is the stricter, nice-to-have choice.

## Sources

All checked on 2026-11-30, except where a line says otherwise.

**OpenTelemetry and the GenAI conventions** ([3.2](#32-the-genai-conventions))

- The conventions' own repository, where they live since semconv v1.42.0:
  <https://github.com/open-telemetry/semantic-conventions-genai>
- Agent spans:
  <https://raw.githubusercontent.com/open-telemetry/semantic-conventions-genai/main/docs/gen-ai/gen-ai-agent-spans.md>
- Model spans:
  <https://raw.githubusercontent.com/open-telemetry/semantic-conventions-genai/main/docs/gen-ai/gen-ai-spans.md>
- Events, including `gen_ai.evaluation.result`:
  <https://raw.githubusercontent.com/open-telemetry/semantic-conventions-genai/main/docs/gen-ai/gen-ai-events.md>
- The notice that the conventions moved: <https://opentelemetry.io/docs/specs/semconv/gen-ai/>
- Status explained (Dash0): <https://www.dash0.com/knowledge/opentelemetry-genai-semantic-conventions-explained>
- Instrumentation packages: <https://pypi.org/project/opentelemetry-instrumentation-google-genai/>,
  <https://pypi.org/project/opentelemetry-instrumentation-openai-v2>

**Tools** ([3.3](#33-tools-compared))

- Arize Phoenix: <https://raw.githubusercontent.com/Arize-ai/phoenix/HEAD/README.md>; licence:
  <https://arize.com/docs/phoenix/self-hosting/license>; `gen_ai.*` conversion (2026-05-15):
  <https://www.arize.com/docs/phoenix/release-notes/05-2026/05-15-2026-otel-semconv-conversion.md>
- OpenInference and the OpenTelemetry conventions:
  <https://arize.com/blog/arize-ax-opentelemetry-genai-semantic-conventions/>
- Langfuse: <https://langfuse.com/self-hosting.md>, <https://langfuse.com/integrations/native/opentelemetry>,
  <https://langfuse.com/blog/joining-clickhouse>, <https://langfuse.com/handbook/chapters/open-source.md>
- Inspect AI: <https://inspect.aisi.org.uk/>, <https://inspect.aisi.org.uk/llms-guide.txt>; licence:
  <https://raw.githubusercontent.com/UKGovernmentBEIS/inspect_ai/main/LICENSE>
- promptfoo: <https://openai.com/index/openai-to-acquire-promptfoo/>, <https://www.promptfoo.dev/docs/tracing/>,
  <https://promptfoo.dev/docs/integrations/ci-cd/>
- DeepEval: <https://github.com/confident-ai/deepeval>,
  <https://www.confident-ai.com/docs/integrations/opentelemetry>
- Ragas: <https://github.com/vibrantlabsai/ragas>
- Braintrust: <https://www.braintrust.dev/docs/plans-and-limits>
- LangSmith: <https://www.langchain.com/pricing>, <https://docs.langchain.com/langsmith/trace-with-opentelemetry>

**Eval practice and statistics** ([1.4](#14-what-an-experienced-reviewer-looks-for-in-an-eval),
[2.3](#23-statistics-for-small-samples))

- Anthropic, "Demystifying evals for AI agents" (2026-01-09):
  <https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents>
- Miller, "Adding Error Bars to Evals" (2024): intervals, clustered questions, paired comparisons.
  <https://arxiv.org/abs/2411.00640>
- τ-bench (Yao et al., 2024), where pass^k comes from: <https://arxiv.org/abs/2406.12045>
- Chen et al., "Evaluating Large Language Models Trained on Code" (2021), where pass@k comes from:
  <https://arxiv.org/abs/2107.03374>
- Background, not re-checked: Zheng et al., "Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena" (2023), on
  judges favouring answers like their own ([2.2](#22-graders)): <https://arxiv.org/abs/2306.05685>

**Gate 1, in this repo** (written and checked 2026-11-29)

- [`METHOD.md`](../../evals/gate1/METHOD.md): the timetable feed, its version and hash, the checks.
- [`BASELINES.md`](../../evals/gate1/BASELINES.md): list prices and the dry-run costs used in [section 7](#7-open-questions).
- [`RUN-LOG.md`](../../evals/gate1/RUN-LOG.md): the cost of every call, and deviation D2 (the provider's cap fired
  below the ledger).
- [`check_towns.py`](../../evals/gate1/check_towns.py) (the `FIT` dict) and
  [`check-sheet.csv`](../../evals/gate1/check-sheet.csv): what the dataset and the replay eval must match.

**Data** ([2.1](#21-datasets))

- The timetable: `polish_trains.zip` from <https://mkuran.pl/gtfs/>, checked in gate 1 on 2026-11-29.
- Licences, not re-checked: OpenStreetMap, <https://www.openstreetmap.org/copyright> (ODbL); Wikidata,
  <https://www.wikidata.org/wiki/Wikidata:Licensing> (CC0).
