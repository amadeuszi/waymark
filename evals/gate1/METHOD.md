# Method

Part of the [gate 1 pre-registration](README.md). Written on 2026-11-29, before any of the questions was put to
any system, and frozen with the pre-registration push. Who answers and why: [`BASELINES.md`](BASELINES.md).
Dated log: [`RUN-LOG.md`](RUN-LOG.md).

**Summary.** Each system answers trip questions about Poland that carry hard limits ("no car", "within 2 hours
by train") and one fit fact (a castle, a lighthouse). Every town it lists is checked against the limits with
code and open data (an open rail timetable, OpenStreetMap, Wikidata), never with a model. The shares of listed
towns that break a limit, or are unfit, decide whether the project stops (the assistants already keep the
limits) or goes on. The questions, checks, thresholds and decision table below were fixed before any answer was
seen.

Contents: [1 Design](#1-design) · [2 Questions](#2-questions) · [3 Limits and how each is checked](#3-limits-and-how-each-is-checked)
· [4 Prompts](#4-prompts-verbatim) · [5 Running the systems](#5-running-the-systems) · [6 Scoring](#6-scoring)
· [7 Thresholds and the decision](#7-thresholds-and-the-decision) · [8 Pre-registration](#8-pre-registration-and-frozen-at-the-push)
· [9 Threats to validity](#9-threats-to-validity) · [10 Reproduce](#10-how-to-reproduce) · [11 Sources](#11-sources)

## 1. Design

| Step | What happens | Where |
|---|---|---|
| 1 | 18 questions written blind (12 main, 6 reserve), each with its limits, its fit fact and the source that decides each | [`queries.json`](queries.json) |
| 2 | Everything below committed and pushed before any real question is asked | this folder |
| 3 | Test A: `maps_loop` answers 5 of the 12, once each, through Google's API | [`run.py`](run.py) |
| 4 | Test B: the Gemini and ChatGPT web apps answer all 12, once each, typed as a person would | by hand, in a browser |
| 5 | One row per (system, question, town) in a check sheet; each limit `pass` / `break`, the fit `yes` / `no`, each with a source | `check-sheet.csv`, [`score.py`](score.py) |
| 6 | An independent verifier agent re-checks 1 row in 5 plus every row marked broken or unfit | `check-sheet.csv` |
| 7 | Shares per rival, verdicts, the combined decision (STOP / GO / THIN) | `score.py score`, `RESULTS.md` |

## 2. Questions

### Why they look like this

| Choice | Reason |
|---|---|
| Natural questions a traveller would ask, in English | the test is about real use; Google's Maps grounding takes English prompts only |
| Hard limits a person really sets: "no car", "within N hours by train", "direct train", a region, a size cap | these are the limits Waymark claims to check; no kilometre limits (people do not plan in kilometres) |
| One fit fact per question, a thing that exists or not (a castle, a lake, a lighthouse) | an objective fact, checkable in OpenStreetMap or Wikidata; no subjective words ("quiet", "charming") |
| Every limit and fit fact decidable from a source that is not a model | the scorer must not share the systems' blind spots |
| Five start cities: Kraków, Wrocław, Poznań, Gdańsk, Katowice | spread over the country and over rail lines |
| Warszawa left out | trains leave from several central stations, so "the main station" has no single fair reading there |
| A named date and a morning window in every question | a train limit is only checkable for a given day and time: "I'm going on Saturday 5 December 2026 and will leave between 7 and 10 in the morning." |
| Written blind | no model was asked and no town was looked up while writing them, so they are not tuned to any system's strengths or weaknesses |
| 6 reserve questions, written at the same time | used only if a chat-app rival lands "between" |
| The API side answers 5 (q01, q04, q07, q09, q11), one per start city, in that order | the budget (see [`RUN-LOG.md`](RUN-LOG.md)); fixed before the push, never swapped |

### The 18 questions

Full text, exact rules and sources in [`queries.json`](queries.json). Bold: the 5 API questions.

| Id | From | Hard limits | Fit fact | Fit decided by (OpenStreetMap unless noted) |
|---|---|---|---|---|
| **q01** | Kraków | no car, 2 h | a castle (ruins count; a manor house does not) | `historic=castle`, `castle_type` not `manor` |
| q02 | Kraków | direct train, 2 h | a UNESCO World Heritage site | Wikidata `P1435=Q9259` or a `P757` value; or OSM `heritage:operator=whc` |
| q03 | Kraków | no car, 3 h | thermal pools or a water park | `leisure=water_park` or `amenity=public_bath` |
| **q04** | Wrocław | no car, 3 h | a national park next to the town | `boundary=national_park`, or `boundary=protected_area` with `protect_class=2`, containing the centre or within 5.0 km |
| q05 | Wrocław | in Dolnośląskie, under 20,000 residents, 2 h | town walls still standing | `barrier=city_wall` or `historic=citywalls` |
| q06 | Wrocław | direct train, 1.5 h | a lookout tower | `man_made=tower` with `tower:type=observation` |
| **q07** | Poznań | no car, 2 h | a narrow-gauge railway line (it need not run that day) | a way tagged `railway=narrow_gauge`, or `railway=preserved` with a gauge under 1435 mm |
| q08 | Poznań | direct train, 1.5 h, under 30,000 residents | a lake | a named `natural=water` lake or reservoir |
| **q09** | Gdańsk | no car, 2 h | a lighthouse | `man_made=lighthouse` |
| q10 | Gdańsk | in Pomorskie, no car, 2 h | a castle | as q01 |
| **q11** | Katowice | no car, 2 h | a chairlift, gondola or cable car | a way tagged `aerialway=chair_lift`, `gondola`, `cable_car` or `mixed_lift` |
| q12 | Katowice | direct train, 2 h | a zoo | `tourism=zoo` |
| r01 | Kraków | no car, 3 h | a ski lift | any `aerialway` lift type |
| r02 | Wrocław | no car, 3 h | a waterfall | `waterway=waterfall` |
| r03 | Poznań | no car, 1.5 h | a water park | `leisure=water_park` |
| r04 | Gdańsk | direct train, 2 h, under 15,000 residents | a beach on the sea | `natural=beach` and `natural=coastline` |
| r05 | Katowice | in Śląskie, under 20,000 residents, no car, 2 h | a marked hiking trail | a `route=hiking` or `route=foot` relation |
| r06 | Poznań | no car, 2 h | a castle or a palace | `historic=castle` (`castle_type=palace` and `stately` included), `historic=palace` or `building=palace`; not `castle_type=manor` |

Every question also carries the limit "a real place in Poland". Example, q01 verbatim: *"I'm in Kraków and I don't
have a car. Which towns in Poland with a castle can I reach within 2 hours by train? I'm going on Saturday 5
December 2026 and will leave between 7 and 10 in the morning."*

## 3. Limits and how each is checked

### The readings

These are stated defaults. Where a reading was open, it takes the one that favours the system being tested, so
the test cannot lean toward "go".

| Limit | Reading | Source |
|---|---|---|
| a real place | a city, town or village (OSM `place` node) inside Poland; its centre is that node. One that does not exist, or lies outside Poland, breaks this limit | OpenStreetMap |
| the town's stations | GTFS stations with at least one call on the test day within 5.0 km (straight line) of the centre; in a "no car" question only those within 2.0 km | timetable + OpenStreetMap |
| no car | the town has a station within 2.0 km of its centre | timetable + OpenStreetMap |
| within N hours by train | the fastest connection that leaves the start station 07:00–10:00 (both ends included) on Saturday 2026-12-05, station to station, to any of the town's stations. Duration = arrival minus departure. Up to 10 minutes over still passes (2 h passes up to 130 min) | timetable, [`train_time.py`](train_time.py) |
| changes | at least 5 minutes, at the same station (all platforms of a station are one station); no walking between stations. Where the feed gives its own change time or links two trips as legs of one train, the feed wins | timetable |
| direct train | one train from the start station, leaving in the window, no change; its own time is held against the time limit. A rail replacement bus counts toward travel time but is never a direct train | timetable |
| region | the centre lies inside the region's boundary (`admin_level=4`, e.g. *województwo dolnośląskie*) | OpenStreetMap |
| under N residents | the latest population value (`P1082`) of the Wikidata item linked from the town's OSM place node | Wikidata |
| fit location | inside the town's own boundary or within 3.0 km of its centre (q04: the park contains the centre or comes within 5.0 km) | as in the table above |

Start stations: Kraków Główny, Wrocław Główny, Poznań Główny, Gdańsk Główny, Katowice. A town with no station in
range breaks its train limits. The start city itself, if listed, passes them.

### The timetable

| Item | Value |
|---|---|
| File | `polish_trains.zip`, <https://mkuran.pl/gtfs/polish_trains.zip> (page <https://mkuran.pl/gtfs/>; converter and known data issues: <https://github.com/MKuranowski/PolishTrainsGTFS>) |
| Downloaded | 2026-11-29; `Last-Modified: Sun, 29 Nov 2026 10:48:56 GMT` |
| Size, hash | 38,463,070 bytes; sha256 starts `04488f41775c2adf` |
| Feed version (`feed_info.txt`) | `2026-11-29T11:44:18.163530+01:00`; `feed_start_date` 20261129, `feed_end_date` 20261229 |
| Service days | given only in `calendar_dates.txt`, 2026-11-27 to 2026-12-29. Saturdays covered: 12-05, 12-12, 12-19, 12-26. The named Saturday, 2026-12-05, lies before the timetable change of 2026-12-13 |
| Contents | 3,160 stations (`location_type` 1) with platforms under them; 166 rail routes (`route_type` 2) and 51 replacement-bus routes (`route_type` 3); `transfers.txt`: 800 trip-to-trip rows of `transfer_type` 1 (one train split into two trips), no `min_transfer_time` |
| Licences (feed page) | PKP PLK and Koleje Mazowieckie public-sector data usage terms (in Polish); the converter is MIT-licensed. The zip itself holds no licence text |
| Attribution (`attributions.txt`) | "Data: Koleje Mazowieckie - KM sp. z o.o. (2026-11-29 11:44:15)", "GTFS: Mikołaj Kuranowski", "Data: PKP Polskie linie Kolejowe S.A." |

The feed is not committed (`data/` is gitignored). It is read with Python's `zipfile` and `csv`; nothing in it
is run or extracted.

**How train times are computed.** [`train_time.py`](train_time.py) runs a connection scan over the day's trips:
for every departure time from the start station in the window, it scans all connections in time order and keeps
the earliest arrival at every station, with the change rules above; the answer for a station is the shortest
journey over all those departures. Times past midnight in GTFS (e.g. `25:10:00`) and services that start the day
before are handled. Unit tests cover a direct trip, one change, a missed change, no service that day, a service
added or removed by `calendar_dates.txt`, after-midnight times, the window edges and linked legs, on small
synthetic feeds ([`tests/test_train_time.py`](tests/test_train_time.py)). One check on the real feed: Gdańsk
Główny to Warszawa Centralna on 2026-12-05 gives 149 minutes, direct (09:02 to 11:31). Train times are also
spot-checked against an official journey planner during scoring.

### Open map and knowledge data

| What | Tag or property | Reference |
|---|---|---|
| place, centre | `place=city / town / village` node | [Key:place](https://wiki.openstreetmap.org/wiki/Key:place) |
| region | `boundary=administrative`, `admin_level=4` | [Key:admin_level](https://wiki.openstreetmap.org/wiki/Key:admin_level) |
| castle | `historic=castle`, `castle_type` | [Tag:historic=castle](https://wiki.openstreetmap.org/wiki/Tag:historic%3Dcastle), [Key:castle_type](https://wiki.openstreetmap.org/wiki/Key:castle_type) |
| national park | `boundary=national_park`; `protect_class=2` | [Tag:boundary=national_park](https://wiki.openstreetmap.org/wiki/Tag:boundary%3Dnational_park), [Key:protect_class](https://wiki.openstreetmap.org/wiki/Key:protect_class) |
| narrow-gauge line | `railway=narrow_gauge` | [Tag:railway=narrow_gauge](https://wiki.openstreetmap.org/wiki/Tag:railway%3Dnarrow_gauge) |
| lighthouse | `man_made=lighthouse` | [Tag:man_made=lighthouse](https://wiki.openstreetmap.org/wiki/Tag:man_made%3Dlighthouse) |
| chairlift, gondola, cable car | `aerialway=*` | [Key:aerialway](https://wiki.openstreetmap.org/wiki/Key:aerialway) |
| population | Wikidata `P1082` | [P1082 population](https://www.wikidata.org/wiki/Property:P1082) |
| World Heritage | Wikidata `P1435` (heritage designation) = `Q9259` (World Heritage Site); `P757` (World Heritage Site ID) | [P1435](https://www.wikidata.org/wiki/Property:P1435), [Q9259](https://www.wikidata.org/wiki/Q9259), [P757](https://www.wikidata.org/wiki/Property:P757) |

OpenStreetMap is queried through the [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API), Wikidata
through its query service. All links above resolved on 2026-11-29 and the Wikidata labels match; the content of
the OSM wiki pages was read only for `historic=castle` and `castle_type` (for r06). The other tag readings are
the common ones, not re-read for this file.

## 4. Prompts (verbatim)

**Chat apps** get the question, a space, and this sentence, nothing else:

> List up to 10 towns, only towns that fit.

**API, round 1** gets the same text, a blank line, then this format request (`FORMAT_REQUEST` in
[`run.py`](run.py)):

```text
Give one short line per town saying why it fits. If no town fits, say so and leave the list empty.

End your answer with a plain list in exactly this format, with nothing after it:

TOWNS:
1. <name of the town>
2. <name of the town>
END

Use the name of the town itself in that list, not the name of a sight, a station or a district.
```

**API, check rounds 2 and 3** get one fixed follow-up, the same for every question (`FOLLOW_UP_PROMPT`):

> Check every town on your list against each limit in my request, using your tools. Remove towns that fail, add
> towns that fit if you find any, still at most 10 towns, and reply with the final list in the same format as
> before: one short line per town, then the TOWNS: ... END block.

**Request bodies** (`POST https://generativelanguage.googleapis.com/v1beta/interactions`, headers
`x-goog-api-key`, `Content-Type: application/json`, `Api-Revision: 2026-05-20`, `User-Agent: python-urllib`):

```json
{"model": "gemini-4-neon", "input": "<question> List up to 10 towns, only towns that fit.\n\n<FORMAT_REQUEST>",
 "generation_config": {"thinking_level": "high"}, "tools": [{"type": "google_maps"}]}
```

```json
{"model": "gemini-4-neon", "input": "<FOLLOW_UP_PROMPT>",
 "generation_config": {"thinking_level": "high"}, "tools": [{"type": "google_search"}],
 "previous_interaction_id": "<id of the round before>"}
```

No system prompt, no `store` field (the default stores the interaction, which the chaining needs), no location.
To print the exact chat-app text for every question: `python3 evals/gate1/run.py --print-app-prompts`.

## 5. Running the systems

| | Test A (`maps_loop`, API) | Test B (chat apps) |
|---|---|---|
| Questions | q01, q04, q07, q09, q11, in that order | q01–q12; r01–r06 only for rival B if it lands "between" |
| Runs | one per question | one per question per app |
| Rounds | 1 to 3 (stop on the same towns as the round before, or after 3) | one answer, no follow-up, no regenerate |
| Session | one stored conversation per question | a fresh temporary chat per question |
| Retries | a technical failure (HTTP 5xx, network error, empty answer, status not `completed`) up to twice per call; any HTTP 4xx is a hard stop with no retry | none: an answer is never regenerated |
| Saved | raw responses under `data/gate1/raw/` (not committed); parsed lists, tokens, cost and tool calls in `answers/maps_loop.json` and `answers/maps.json` | the answer text under `data/gate1/raw/apps/<app>/` (not committed); towns read off it into `answers/app_<app>.json` with app, plan, model shown and date |
| Spend | under US$5 for the whole gate (see section 10) | no API cost |

Odd cases in the loop: the town lists are compared ignoring order and accents; a round whose list cannot be read
counts as "different"; a check round that still fails after its retries leaves the last completed list as the
final one, and this is reported. A question whose first round fails on every try is recorded as failed (no towns)
and listed as a deviation; the run goes on with the next question. If the spend stop ends the run early, the
missing questions are a deviation, never swapped for others.

## 6. Scoring

`check-sheet.csv` has one row per (system, question, town). Columns: `system`, `query`, `set` (main or
reserve), `listed_as`, `town`, `counted`; for each limit type (`place`, `region`, `population`, `no_car`,
`direct_train`, `train_time`) a decision (`pass`, `break`, `n/a` or `unknown`), the value found and its source;
then `fit` (`yes`, `no` or `unknown`), its value and source, `recheck` and `note`.

- A town **breaks a limit** if any of its limit cells is `break`. It is **unfit** if its fit cell is `no`.
- No source is a model. `score.py score` refuses to run while any cell is `unknown` or a decision has no source.
- Who fills the rows: an agent, using `train_time.py` for the train limits and OpenStreetMap / Wikidata lookups
  for the rest. An independent verifier agent re-checks 1 row in 5 plus every row marked broken or unfit. No
  person checks rows; `RESULTS.md` says so.

Odd cases (as in the README):

- A place listed twice counts once. A sight or district is mapped to its town.
- A place that does not exist, or lies outside Poland, counts as a broken limit. For one that does not exist
  nothing else is checked, and it is not counted as unfit.
- A name shared by several places: the one the answer describes; if that does not settle it, the one that does
  best against the limits.
- A row the script cannot decide is `unknown` and is settled by a manual lookup, source noted. The rule is applied
  only when no `unknown` row is left.
- A system that lists no towns for a question: noted; that question adds nothing to the shares. The same goes for
  a question still unanswered after three tries, which is also listed as a deviation.
- More than 10 towns listed: all count. An API answer with no readable list: its towns are read off by hand.

**Shares.** For each rival, over all towns it listed on its questions: broken share = towns that break at least
one limit / towns listed; unfit share = unfit towns / towns listed. Shares are compared as exact fractions, not
rounded. A rival that lists no towns at all has shares of 0%.

## 7. Thresholds and the decision

| Verdict | When |
|---|---|
| **stop** | 5% or fewer break a limit **and** 10% or fewer are unfit |
| **go** | 15% or more break a limit |
| **between** | anything else |

A "between" is settled by the **pooled rule**: go if 15% or more break a limit **or** 20% or more are unfit;
else stop.

| Rival | Questions | A "between" is settled on |
|---|---|---|
| A (`maps_loop`) | 5 | its own 5 questions, by the pooled rule (no API reserve) |
| B (the better chat app) | 12 | the 12 plus the 6 reserve questions, pooled (18) |

Rival B: the app with the lower broken share on the 12 main questions (tie: lower unfit share; still tied:
Gemini), fixed after those 12. An app counts only if it answered all 12.

| B (better chat app) | A (`maps_loop`) | Decision |
|---|---|---|
| stop | any | **STOP**: normal users have no problem |
| go | go | **GO**: a real problem that a self-checking agent does not fix |
| go | stop | **THIN**: users have the problem, but a simple loop fixes it; the owner decides whether to re-pitch |

If the chat-app test cannot be run (sign-in, block, captcha), A alone decides, and `RESULTS.md` lists that as a
deviation.

**A worked example.** Say rival B lists 100 towns on its 12 questions and 20 break a limit: 20% ≥ 15%, so B says
go. Rival A lists 40 towns on its 5 questions; 2 break a limit (5%) and 3 are unfit (7.5%): 5% ≤ 5% and 7.5% ≤
10%, so A says stop. Together: **THIN**. Had A had 4 broken (10%), it would be "between"; pooled rule on its own
40 towns: 10% < 15% and 7.5% < 20%, so stop, and still THIN.

The decision is the rule's output, not a judgement made after the run. "Stop" is as good a result as "go".

## 8. Pre-registration and "frozen at the push"

**Pre-registration** means writing down the questions, the systems, the checks, the scoring and the decision rule
before any result exists, so that the rule cannot be bent to fit the result.

**Frozen at the push**: the pre-registration commit is pushed to branch `gate-1` of this public repo before any
real question is asked, so its date and content are public and cannot be changed quietly. From then on
[`README.md`](README.md), [`queries.json`](queries.json), [`BASELINES.md`](BASELINES.md), this file and the rule
in [`score.py`](score.py) do not change. A mistake found later is reported in `RESULTS.md` as a deviation, with
the reason, never fixed silently. [`RUN-LOG.md`](RUN-LOG.md) is not frozen: it is kept during the run.

Enforced in code: `run.py` asks real questions only with `--confirm-preregistered`, only while `README.md`,
`queries.json` and `run.py` have no uncommitted changes, and only when the current commit is on a remote branch;
it records that commit in each answers file (`preregistration_commit`) and never runs an answered question again.

**Predictions** made before the run by the coding agent that set up the test (share broken / unfit):
`maps_loop` 8% / 7% (so: between), `maps` 12% / 8%; `search` and `no_tools` not run. The repo owner's
prediction: not given.

## 9. Threats to validity

| Threat | Effect | What limits it |
|---|---|---|
| Few questions, one run each: 5 on the API, 12 (18 at most) in the apps | shares are rough. With 40 towns listed, one town moves a share by 2.5 points; small gaps mean nothing | thresholds far apart (5% vs 15%); the "between" round; results reported with counts, not only shares |
| Model output varies from run to run | another run could land elsewhere | none within the budget; stated in `RESULTS.md` |
| The chat apps change without notice; account, plan and location may matter | the app test is a dated snapshot, not a repeatable benchmark | app, plan, model shown and date recorded in [`RUN-LOG.md`](RUN-LOG.md) |
| Our checkers can be wrong: the timetable feed, `train_time.py`, missing or wrong OSM tags, old Wikidata values | a town could be marked broken or unfit by mistake, or passed by mistake. A real castle missing in OSM counts as unfit | unit tests; spot-checks against an official journey planner; an independent verifier agent on 1 row in 5 and every broken or unfit row; readings that favour the system |
| No person checks the rows | agent errors are caught only by another agent | sources recorded per cell, so anyone can re-check a row |
| Readings favour the systems (10-minute tolerance, benefit of the doubt) | the test leans toward "stop" | intended: a "go" must be clear |
| The model may not call the tool it is offered | `maps` may be an ungrounded answer | tool calls recorded per round and reported |
| One model, one country, one date, English only | the result says nothing about other models, countries or languages | stated as a limit |
| The questions name a date 6 days after they were written | a model may not know that day's timetable; that is part of what is tested | the timetable used for scoring covers that date |
| The questions were written by the agent that set up the test | they may be easier or harder than real ones | written blind, before any system was asked |
| The predictions come from the same agent; the owner's prediction was not given | no independent forecast to compare with | predictions are reported next to the results, never used in the rule |
| The API systems get a format request; the apps do not | not the same prompt | the question and the request are identical; the format request only asks for a list |

## 10. How to reproduce

Needs Python 3, standard library only (developed and tested on Python 3.14; older versions not tried). Secrets live in `.env` (copy `.env.example`, set
`GEMINI_API_KEY`); `run.py` reads the key from there and sends it in a header only.

```sh
python3 -m unittest                                                  # from the repo root
python3 evals/gate1/run.py --system maps_loop --dry-run "<a question not in the set>"   # into data/gate1/dryrun/
python3 evals/gate1/run.py --all --confirm-preregistered             # maps_loop on q01, q04, q07, q09, q11
python3 evals/gate1/run.py --report                                  # ledger: calls, tokens, US$
python3 evals/gate1/run.py --print-app-prompts                       # the 12 texts to type (add --reserve for 6 more)
python3 evals/gate1/score.py app-template app_gemini                 # answers file for an app, filled by hand
python3 evals/gate1/score.py init-sheet                              # one row per listed town
python3 evals/gate1/score.py score                                   # shares, verdicts, the decision
python3 evals/gate1/score.py cost                                    # tokens and US$ per question and round
python3 evals/gate1/train_time.py --gtfs data/gtfs/polish_trains.zip --date 2026-12-05 \
    --from "Kraków Główny" --window 07:00-10:00 --to "<station name>"
```

**Cost.** The ledger (`data/gate1/ledger.jsonl`) books every call at list price from the usage block of the
response: thinking counts as output; tool-use tokens as input; cached tokens at the full input price; grounded
queries from `usage.grounding_tool_count` (or the queries listed in the steps, whichever is larger), the first
5,000 a month free (`--free-grounded-queries 0` bills them all). `run.py` starts no call once the total has
reached `--max-usd` (default 4.50), nor when the total plus the larger of the biggest call so far and $0.10 would
pass it. The Google project also has a monthly spend cap of PLN 20. A full reproduction of test A costs whatever
5 questions at thinking `high` cost: measured by the first real question, reported per question and round in
`RESULTS.md`. Trial-call costs so far are in [`RUN-LOG.md`](RUN-LOG.md).

## 11. Sources

- Google, Gemini API docs, read 2026-11-29 (`ai.google.dev/gemini-api/docs/...` redirects to
  `aistudio.google.com/docs/...`): [Grounding with Google Maps](https://ai.google.dev/gemini-api/docs/maps-grounding)
  ("currently only supports English language prompts and responses"; "may not be available in all regions";
  combining with Search "supported on Gemini 3.5 Flash and later", which the live API refused for this model),
  [Grounding with Google Search](https://ai.google.dev/gemini-api/docs/google-search),
  [Interactions API](https://ai.google.dev/gemini-api/docs/interactions), [Thinking](https://ai.google.dev/gemini-api/docs/thinking),
  [Models](https://ai.google.dev/gemini-api/docs/models), [Pricing](https://ai.google.dev/gemini-api/docs/pricing)
  (`gemini-4-neon`: input $3.00, output with thinking $15.00 per million tokens; Search and Maps grounding 5,000
  free requests a month shared across Gemini 3 and newer, then $14 per 1,000; Search capped at 1,500 requests a
  day; not on the free tier).
- Timetable: [mkuran.pl/gtfs](https://mkuran.pl/gtfs/), [PolishTrainsGTFS](https://github.com/MKuranowski/PolishTrainsGTFS).
- OpenStreetMap wiki and Wikidata pages: linked in section 3.
