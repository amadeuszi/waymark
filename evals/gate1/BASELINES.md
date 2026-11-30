# Baselines: what gate 1 measures

Part of the [gate 1 pre-registration](README.md). Written on 2026-11-29, before any of the questions was put to
any system, and frozen with the pre-registration push. Method details: [`METHOD.md`](METHOD.md). Dated log:
[`RUN-LOG.md`](RUN-LOG.md).

**In short**

- Gate 1 measures how often today's AI assistants list towns that break a traveller's hard limits ("no car",
  "within 2 hours by train") or that lack the thing asked for (a castle, a lighthouse).
- Four systems are run: two chat apps a normal person uses (Gemini, ChatGPT) and two API set-ups of one model
  with Google's grounding tools (`maps_loop` and its first round, `maps`). Two more API set-ups (`search`,
  `no_tools`) are designed but not run, for the budget.
- These are the baselines. Waymark itself is not built and not tested here: gate 1 only asks whether the
  baselines already keep the limits. If they do, Waymark has nothing to fix.

## What a baseline is

**A baseline is the score of the simplest reasonable alternative, measured on the same questions in the same
way, so that a new system's score has something to be compared with.**

A small example. Say a chat app answers 4 questions and lists 20 towns in all; 4 of them break a limit. Its
share of broken towns is 4 / 20 = 20%. Later, a new system answers the same 4 questions, lists 20 towns, and 1
breaks a limit: 1 / 20 = 5%. The new system cut the share from 20% to 5%. Without the baseline, "5% broken"
says nothing: the questions might simply be easy, and every system might score 5%.

Gate 1 uses its baselines in a stricter way than "beat the baseline". It measures the baselines alone, before
Waymark exists. If the strong ones already break almost no limits, there is no gap for Waymark to close, and the
project stops or changes its pitch (the rule is in [`README.md`](README.md#the-rule)).

## The systems at a glance

| System | Kind | Model | Tools offered | Calls per question | Questions | Role | Status |
|---|---|---|---|---|---|---|---|
| Gemini app | chat app | as shown in the app on the day | the app's defaults | one answer | 12 (+6 reserve) | candidate for rival B | to run |
| ChatGPT app | chat app | as shown in the app on the day | the app's defaults | one answer | 12 (+6 reserve) | candidate for rival B | to run |
| `maps_loop` | API agent loop | `gemini-4-neon`, thinking `high` | round 1: Google Maps; check rounds: Google Search | 1 to 3 rounds | 5 | **rival A (decides)** | to run |
| `maps` | API, single call | `gemini-4-neon`, thinking `high` | Google Maps | round 1 of `maps_loop` | 5 | reported: what the loop changed | to run (no extra call) |
| `search` | API, single call | `gemini-4-neon`, thinking `high` | Google Search | 1 | 0 | reported only | designed, not run: budget |
| `no_tools` | API, single call | `gemini-4-neon`, thinking `high` | none | 1 | 0 | reported only | designed, not run: budget |

**Rival B** is the better of the two chat apps: the lower share of towns that break a limit (tie: the lower
share unfit; still tied: Gemini), fixed after the 12 main questions. An app counts only if it answered all 12.
**Rival A** is `maps_loop`. How the two verdicts combine into STOP / GO / THIN: [`METHOD.md`](METHOD.md#7-thresholds-and-the-decision).

## Rival B: the chat apps

The test a normal person would recognise: open a chat app, type the question, read the answer.

### Gemini web app

| | |
|---|---|
| What it is | Google's consumer chat app, used in a web browser |
| Model and version | whatever the app picks by default on the day of the run; the model name the app shows, the plan of the account and the date go into [`RUN-LOG.md`](RUN-LOG.md). Not known when this file was written |
| Tools | the app's defaults. The app may search the web or use maps on its own; that cannot be switched on, off or seen, except where the answer shows it |
| How it is run | the repo owner's account; a fresh temporary chat per question; the question plus "List up to 10 towns, only towns that fit." and nothing else; one answer, no follow-up, no regenerate; the answer is saved as text and its towns are read off it |
| Stands for | what most people would do: ask a well-known assistant, for free or on a consumer plan |
| Why it is in the test | if a normal user already gets answers that keep the limits, Waymark solves no real problem |
| Known limits | the app changes without notice; the account, its plan and its location may change answers; temporary chats are meant to keep account memory out, but this is not verified; one answer per question |

### ChatGPT web app

| | |
|---|---|
| What it is | OpenAI's consumer chat app, used in a web browser |
| Model and version | as for Gemini: the default model the app shows on the day, recorded in [`RUN-LOG.md`](RUN-LOG.md) with the plan and the date |
| Tools | the app's defaults (it may search the web on its own) |
| How it is run | exactly as for the Gemini app |
| Stands for | the other assistant most people would try |
| Why it is in the test | two apps from two companies make "the apps already do this" a broader claim than one app would |
| Known limits | as for the Gemini app |

"Defaults" here means that no model picker, mode or tool switch is changed by hand: the apps are used the way
they open.

## Rival A: the API systems

All API systems use the same model through Google's Gemini API directly, with one key (`GEMINI_API_KEY`):

| Setting | Value |
|---|---|
| Model | `gemini-4-neon` (Google's docs list it as supporting Grounding with Google Maps and with Google Search; the response echoes the same id and `"service_tier": "standard"`) |
| API | Gemini Interactions API, `POST https://generativelanguage.googleapis.com/v1beta/interactions`, header `Api-Revision: 2026-05-20` |
| Reasoning | `generation_config.thinking_level: "high"` (the trial calls used `"low"`) |
| Other settings | no system prompt, no user location (no latitude or longitude sent), all else at its default |
| Prompt | the chat-app text, a blank line, then a format request for a `TOWNS:` ... `END` list, so a script can read the towns. Verbatim in [`METHOD.md`](METHOD.md#4-prompts-verbatim) |
| List prices (Google's pricing page, 2026-11-29) | input $3.00 and output including thinking $15.00 per million tokens; Grounding with Google Search and with Google Maps: 5,000 free requests a month each, shared across Gemini 3 and newer models, then $14 per 1,000 queries. Not on the free tier |

Google refuses Maps and Search in one request for this model (HTTP 400, "'google_maps' and 'google_search'
cannot be combined in the same request. Please choose one to continue.", trial call on 2026-11-29), although its
Maps page says the two can be combined on Gemini 3.5 Flash and later. So each request offers one tool.

### `maps_loop` (rival A, decides)

| | |
|---|---|
| What it is | the simplest agent loop: the model answers with tools, then is asked to check its own list with tools, up to twice |
| Tools per round | round 1: Grounding with Google Maps only. Rounds 2 and 3: Grounding with Google Search only. One conversation, chained with `previous_interaction_id` (stored, stateful interactions; tools and settings are sent again each round) |
| How it is run | round 1 sends the common prompt. Each later round sends one fixed follow-up, the same for every question (verbatim in [`METHOD.md`](METHOD.md#4-prompts-verbatim)). It stops when a round lists the same towns as the round before, or after 3 rounds in all. The **final** list is scored. One run per question, on q01, q04, q07, q09, q11, in that order |
| Stands for | what a developer could build in an afternoon: a frontier model with Google's own map and search tools that double-checks itself |
| Why it is in the test | the fair rival is the strongest cheap one. If a loop this simple already keeps the limits, a checker in code (Waymark) adds little |
| Recorded per question | rounds used; towns removed and added per round; tools offered and tool calls made per round; input, output and thinking tokens; US$ at list price; seconds |
| Known limits | the model chooses whether to call the tool it is offered: in one trial at thinking `low` it answered round 1 without calling Maps, in another it called Maps 3 times. In the trial, the visible Maps result held only place names, place ids and Maps links (30 places per Maps query, no address or coordinates); what else the model sees is not shown. The check rounds can use Search but not Maps. Maps grounding supports English prompts and answers only, and "may not be available in all regions" (Google's docs). Each round's output varies from run to run, and only one run is made |

### `maps` (round 1 of the loop)

| | |
|---|---|
| What it is | the round-1 list of the same `maps_loop` conversation: one call with Maps grounding, no self-check |
| Tools | Grounding with Google Maps |
| How it is run | no extra call: it is read from round 1 |
| Stands for | a single grounded call, the way most apps call a model |
| Why it is in the test | a paired comparison at no extra cost: on the same questions and the same conversation, what did the self-check rounds change? |
| Known limits | as for `maps_loop` round 1. If the model does not call Maps, this is an ungrounded answer; each round records the calls it made |

### `search` (designed, not run: budget)

| | |
|---|---|
| What it is | one call with Grounding with Google Search, no Maps, no self-check |
| Stands for | a model with web search: what most assistants do by default |
| Why it was designed | to separate the effect of the tool (Search versus Maps) from the effect of the loop |
| Why it is not run | the dry run put the full API design (three systems on 12 questions) at about $13–17, over the $5 budget of the whole gate. Gate 1 runs `maps_loop` alone, on 5 questions. The code stays in [`run.py`](run.py); real questions are refused |
| Measured in the dry run | one throwaway question (not in the set), thinking `high`: 387 input and 21,041 output tokens, 37 grounded queries (within the free allowance), $0.3168, 228.7 s |

### `no_tools` (designed, not run: budget)

| | |
|---|---|
| What it is | one call with no tools: the model's own knowledge only |
| Stands for | the floor: a model with no way to look anything up |
| Why it was designed | to show how much the tools help at all |
| Why it is not run | as for `search` |
| Measured in the dry run | the same throwaway question: 202 input and 10,361 output tokens, $0.1560, 94.9 s |

## What is the same for every system

- The same question text, written blind (no model asked, no town looked up) and fixed before any run.
- The same request: "List up to 10 towns, only towns that fit." The API systems add only a format request.
- The same check sheet, the same sources (timetable, OpenStreetMap, Wikidata; never a model) and the same
  scoring code ([`score.py`](score.py)).
- One run per question. A technical failure (HTTP 5xx, network error, empty answer) may be retried at most
  twice; no re-run for a nicer answer.

What differs on purpose: the apps get no format request and are read by hand; the API systems answer 5
questions, the apps 12 (and the 6 reserve questions if their verdict is "between").

## What Waymark is (not tested here)

Waymark is a planned trip finder that checks its answers: you say what you want to do and your limits, and it
suggests places only after checking each limit in code, against open data, and shows why each place fits.
For questions like gate 1's, that means train times from an open timetable, and sights, regions and populations
from OpenStreetMap and Wikidata. None of it is built yet. Gate 1 tests only the premise: that the baselines
above break such limits often enough for this to matter.

## How Waymark will be measured against these baselines later

If gate 1 says GO (or the owner decides to go on after THIN), Waymark will answer the same questions and be
scored the same way, so that its numbers sit next to the baselines' in one table.

| Measure | Per | How |
|---|---|---|
| Towns that break a hard limit | share of the towns listed | the check sheet and `score.py`, as here |
| Towns that are unfit | share of the towns listed | the same |
| Tokens | question | input, output and thinking tokens, summed over every model call |
| Cost | question | US$ at list price, model calls plus paid tool or data calls |
| Time | question | seconds from the question to the final answer |
| Rounds | question | model calls (and tool calls) per answer |

Open points, to settle before that comparison is run (not decided here):

- The questions name Saturday 5 December 2026. A run after that date must move every system, baselines
  included, to a new date with a timetable that covers it; the chat apps would then be run again anyway.
- Waymark would check limits against the same kinds of sources the scorer uses, so a low broken share is partly
  built in. The spot-checks against an official journey planner, and new questions written blind after gate 1,
  keep that comparison honest. These 18 questions are public now, so they can no longer count as unseen.

## What was not researched

Only the four systems above are baselines. Product-level competitors beyond them (dedicated trip-planner apps,
other AI travel assistants, rail operators' journey planners used by hand) were not researched or tested.

## Sources

- Google, Gemini API docs, read 2026-11-29 (the `ai.google.dev/gemini-api/docs/...` addresses redirect to
  `aistudio.google.com/docs/...`): [Grounding with Google Maps](https://ai.google.dev/gemini-api/docs/maps-grounding)
  (limitations, supported models, tool combinations), [Grounding with Google Search](https://ai.google.dev/gemini-api/docs/google-search),
  [Interactions API](https://ai.google.dev/gemini-api/docs/interactions), [Thinking](https://ai.google.dev/gemini-api/docs/thinking),
  [Models](https://ai.google.dev/gemini-api/docs/models), [Pricing](https://ai.google.dev/gemini-api/docs/pricing).
- Trial calls and their costs: [`RUN-LOG.md`](RUN-LOG.md).
