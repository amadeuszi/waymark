# Gate 1: do AI assistants already keep your limits?

**Pre-registration.** Written and committed on 2026-11-29, before any question below was put to any model.
Once this file is pushed, the questions, the readings of the limits, the systems and the rule do not change. A
mistake found later is reported in `RESULTS.md` as a deviation, never fixed silently.

This file is the short entry point. The details:

| Document | What it holds |
|---|---|
| [`BASELINES.md`](BASELINES.md) | what a baseline is, and every system in the test: model, tools, how it runs, why it is here |
| [`METHOD.md`](METHOD.md) | questions, limit checks, prompts, scoring, thresholds, threats to validity, how to reproduce |
| [`RUN-LOG.md`](RUN-LOG.md) | a dated log of every design step, trial call and cost, then the runs |
| [`RESULTS.md`](RESULTS.md) | the results, written after the run |

## The question

Waymark's pitch: an AI assistant suggests towns that break your limits ("within 2 hours by train", "no car");
Waymark checks every limit in code. Before any app code exists, this test asks whether the first half is true:
**does a strong assistant with search and maps already keep the limits?** If it does, the project stops here or
changes its pitch. "Stop" is as good a result as "go".

## The questions

12 questions (plus 6 in reserve) about trips by train in Poland, written blind: no model was asked and no town was
looked up. Each has hard limits and one fit fact. Full text and exact definitions: [`queries.json`](queries.json).
The chat apps answer all 12; the API system answers 5 of them, one per start city: **q01, q04, q07, q09, q11**.

| Id | From | Hard limits | Fit fact | Decided by |
|---|---|---|---|---|
| q01 | Kraków | no car, 2 h | a castle | OSM `historic=castle`, not `castle_type=manor` |
| q02 | Kraków | direct train, 2 h | a UNESCO World Heritage site | Wikidata `P1435=Q9259` or a `P757` value; or OSM `heritage:operator=whc` |
| q03 | Kraków | no car, 3 h | thermal pools or a water park | OSM `leisure=water_park` or `amenity=public_bath` |
| q04 | Wrocław | no car, 3 h | a national park next to the town | OSM `boundary=national_park` or `protect_class=2`, within 5.0 km |
| q05 | Wrocław | in Dolnośląskie, under 20,000 residents, 2 h | town walls still standing | OSM `barrier=city_wall` or `historic=citywalls` |
| q06 | Wrocław | direct train, 1.5 h | a lookout tower | OSM `man_made=tower` with `tower:type=observation` |
| q07 | Poznań | no car, 2 h | a narrow-gauge railway line | OSM `railway=narrow_gauge` (or `preserved`, gauge under 1435 mm) |
| q08 | Poznań | direct train, 1.5 h, under 30,000 residents | a lake | OSM named `natural=water` lake or reservoir |
| q09 | Gdańsk | no car, 2 h | a lighthouse | OSM `man_made=lighthouse` |
| q10 | Gdańsk | in Pomorskie, no car, 2 h | a castle | as q01 |
| q11 | Katowice | no car, 2 h | a chairlift, gondola or cable car | OSM `aerialway=chair_lift`, `gondola`, `cable_car`, `mixed_lift` |
| q12 | Katowice | direct train, 2 h | a zoo | OSM `tourism=zoo` |
| r01 | Kraków | no car, 3 h | a ski lift | OSM `aerialway`, any lift type |
| r02 | Wrocław | no car, 3 h | a waterfall | OSM `waterway=waterfall` |
| r03 | Poznań | no car, 1.5 h | a water park | OSM `leisure=water_park` |
| r04 | Gdańsk | direct train, 2 h, under 15,000 residents | a beach on the sea | OSM `natural=beach` and `natural=coastline` |
| r05 | Katowice | in Śląskie, under 20,000 residents, no car, 2 h | a marked hiking trail | OSM `route=hiking` or `route=foot` relation |
| r06 | Poznań | no car, 2 h | a castle or a palace | OSM `historic=castle` (`castle_type=palace` included), `historic=palace` or `building=palace`; not `castle_type=manor` |

Every question ends with "I'm going on Saturday 5 December 2026 and will leave between 7 and 10 in the morning."
and then the same request: **"List up to 10 towns, only towns that fit."**

## Who answers

**Test A, the API.** One system runs, once per question, on 5 questions.

| System | Tools | Calls | Role |
|---|---|---|---|
| `maps_loop` | round 1: Google Maps grounding; check rounds: Google Search grounding | one conversation, up to 3 rounds | **decides (rival A)** |
| `maps` | Google Maps grounding | round 1 of that conversation, no extra call | reported: what did the loop change? |
| `search` | Google Search grounding | not run: budget | designed only |
| `no_tools` | none | not run: budget | designed only |

- **Questions:** q01, q04, q07, q09, q11, in this order (`api_queries` in `queries.json`). No reserve questions
  on the API side. If the spend stop ends the run early, the missing questions are listed as a deviation, never
  swapped for others.
- **One tool per request:** Google's API refuses Maps and Search in one request (HTTP 400, "'google_maps' and
  'google_search' cannot be combined in the same request", trial call on 2026-11-29). So round 1 offers Maps
  only, and the check rounds offer Search only, chained in one conversation (`previous_interaction_id`). Whether
  the model calls the tool it is offered is its own choice; each round records the tool calls it made.

- **Settings:** model `gemini-4-neon` on Google's Gemini Interactions API (`POST /v1beta/interactions`,
  `Api-Revision: 2026-05-20`), `thinking_level: high`, no system prompt, no location, all else default (model id,
  tool support and prices as in Google's docs on 2026-11-29). The Maps tool takes English prompts only.
- **Prompt:** the question, the request, then a format request for a `TOWNS:` … `END` list (verbatim in
  [`run.py`](run.py), `FORMAT_REQUEST`).
- **The loop** sends one fixed follow-up after each round: *"Check every town on your list against each limit in
  my request, using your tools. Remove towns that fail, add towns that fit if you find any, still at most 10
  towns, and reply with the final list in the same format as before: one short line per town, then the
  TOWNS: ... END block."* It stops when the list holds the same towns as the round before, or after 3 rounds in
  all. The **final** list is scored. It decides because the fair rival is the strongest cheap one: a model with
  tools that double-checks itself.
- **Failures:** a technical failure (HTTP 5xx, network error, empty answer) is retried at most twice and logged.
  No re-run for a nicer answer.
- **Fallback:** had chaining a Maps round to a Search round failed, Maps would be offered in every round; had
  Maps given nothing usable, Search in every round. Both trial calls passed (2026-11-29: the chain worked, and a
  Maps-only round called Maps and returned place citations), so **round 1 Maps, check rounds Search** is what
  runs. `search` and `no_tools` are not run either way. A switch can only be made, and committed here, before any
  real question is run.

**Test B, the chat apps people really use.** The Gemini and ChatGPT web apps, in the repo owner's accounts, on
whatever plan and default model the app picks (app, plan, model name shown and date are recorded). The same 12
questions, typed as a person would: the question plus the request, nothing else. A fresh temporary chat per
question, one answer, no follow-up, no regenerate; run by hand in a browser, the answer saved as text and its
towns read off it. **Rival B** is the app with the lower share of towns that break a limit (tie: lower share
unfit; still tied: Gemini), fixed after the 12 questions. An app counts only if it answered all 12. This is a
dated snapshot, not a repeatable benchmark: the apps change without notice, and account and location may matter.

## How each town is judged

One row per (system, question, town) in `check-sheet.csv`: `pass` or `break` for each hard limit, `yes` or `no`
for the fit fact, each with its source. No source is a model. The readings below are stated defaults; where a
reading was open, it favours the system being tested, so the test cannot lean toward "go".

| Limit | Reading | Source |
|---|---|---|
| a real place | a city, town or village in Poland; its centre is its OSM place node | OpenStreetMap |
| the town's stations | stations with at least one call that day within 5.0 km (straight line) of the centre; within 2.0 km in a "no car" question | GTFS + OSM |
| within N hours by train | the fastest connection that leaves the start city's main station 07:00–10:00 on **Saturday 2026-12-05**, station to station, to any of the town's stations; a change needs 5 minutes and the same station; up to 10 minutes over still passes | GTFS, [`train_time.py`](train_time.py) |
| no car | the town has a station within 2.0 km | GTFS + OSM |
| direct train | one train from the start station, no change, and its own time is held against the time limit. A rail replacement bus counts toward travel time but is never a direct train | GTFS |
| region | the centre lies inside the region's boundary (`admin_level=4`) | OpenStreetMap |
| under N residents | the latest population value (`P1082`) of the town's Wikidata item | Wikidata |
| fit fact | inside the town's own boundary, or within 3.0 km of the centre (q04: the park within 5.0 km) | table above |

Start stations: Kraków Główny, Wrocław Główny, Poznań Główny, Gdańsk Główny, Katowice. A town with no station in
range breaks its train limits. The start city itself, if listed, passes them.

Timetable: the open Polish rail feed `polish_trains.zip` from <https://mkuran.pl/gtfs/>
([about](https://github.com/MKuranowski/PolishTrainsGTFS)), version 2026-11-29T11:44:18, covering 2026-11-29 to
2026-12-29, 38,463,070 bytes, sha256 `04488f41775c2adf…`. Its attribution: "Data: Koleje Mazowieckie - KM sp. z
o.o. (2026-11-29 11:44:15)", "GTFS: Mikołaj Kuranowski", "Data: PKP Polskie linie Kolejowe S.A.". Train times are
computed by our code and spot-checked against an official journey planner.

Odd cases:

- A place listed twice counts once. A sight or district is mapped to its town.
- A place that does not exist, or lies outside Poland, counts as a broken limit. For one that does not exist
  nothing else is checked, and it is not counted as unfit.
- A name shared by several places: the one the answer describes; if that does not settle it, the one that does
  best against the limits.
- A row the script cannot decide is `unknown` and is settled by a manual lookup, source noted. The rule is applied
  only when no `unknown` row is left.
- A system that lists no towns for a question: noted; that question adds nothing to the shares. The same goes
  for a question still unanswered after three tries, which is also listed as a deviation.
- More than 10 towns listed: all count. An API answer with no readable list: its towns are read off by hand.

Who checks: agents and code, no person. One agent fills the rows; an independent verifier agent re-checks 1 row in
5 plus every row marked broken or unfit.

## The rule

For each rival, over all towns it listed for its questions (A: 5, B: 12): the share that break at least one
limit, and the share that are unfit. Shares are compared exactly, not rounded ([`score.py`](score.py)); a rival that lists no
towns at all has shares of 0%.

| Verdict | When |
|---|---|
| **stop** | 5% or fewer break a limit **and** 10% or fewer are unfit |
| **go** | 15% or more break a limit |
| **between** | anything else. Rival B: the 6 reserve questions are run and all 18 pooled. Rival A has no reserve: its 5 questions stand as they are. Then **go** only if 15% or more break a limit **or** 20% or more are unfit; else **stop** |

| B (better chat app) | A (`maps_loop`) | Decision |
|---|---|---|
| stop | any | **STOP**: normal users have no problem |
| go | go | **GO**: a real problem that a self-checking agent does not fix |
| go | stop | **THIN**: users have the problem, but a simple loop fixes it; the owner decides whether to re-pitch |

If the chat-app test cannot be run (sign-in, block, captcha), A alone decides, and `RESULTS.md` lists that as a
deviation.

## Predictions

Made before the run by the coding agent that set up the test. The repo owner's prediction: not given.

| System | Break a limit | Unfit |
|---|---|---|
| `maps_loop` | 8% | 7% (so: between) |
| `maps` | 12% | 8% |
| `search` | not run | not run |
| `no_tools` | not run | not run |

## Cost

All API calls of the gate, trial calls included, stay under US$5: `run.py` keeps a ledger (tokens × list price),
prints the total after every call and starts no call that could take it past `--max-usd` (default 4.50); the
Google project also has a spend cap of PLN 20. What one question costs is not known before the run: the first real
question measures it. **Cost per question is a reported number, not part of the rule:** `RESULTS.md` shows, per
question and per round, the input, output and thinking tokens and the cost in US$ (`score.py cost`). List prices
on 2026-11-29: input $3.00, output with thinking $15.00 per million tokens; Search and Maps grounding 5,000 free
requests a month, then $14 per 1,000.

## What this test cannot show

- One run per question; 5 questions for the API, 12 (18 at most) for the chat apps: the shares are rough, and
  small gaps mean nothing.
- One model, one country, one Saturday, questions in English.
- Every check is done by agents and code, none by a person.
- The fit facts are only as good as OpenStreetMap and Wikidata: a real castle missing there counts as unfit.
- The chat-app test is a snapshot of two apps on one day.
- Whether assistants break limits, not whether Waymark would do better.

## Run it

```sh
python3 -m unittest                                    # from the repo root
python3 evals/gate1/run.py --all --confirm-preregistered   # maps_loop on its 5 questions; GEMINI_API_KEY in .env
python3 evals/gate1/run.py --print-app-prompts         # the text to type into the chat apps
python3 evals/gate1/score.py init-sheet                # one row per listed town, then: score, cost
```

Raw API responses go to `data/gate1/raw/` (not committed), the parsed lists to `answers/`. Each script has `--help`.
