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
