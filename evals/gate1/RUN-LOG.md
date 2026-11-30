# Run log

Part of [gate 1](README.md). A dated record of every design step, trial call and cost, and then of the runs.
Unlike the pre-registration ([`README.md`](README.md), [`BASELINES.md`](BASELINES.md), [`METHOD.md`](METHOD.md)),
this file is kept up to date during the run. Times of API calls are UTC, from the spend ledger
(`data/gate1/ledger.jsonl`, not committed); design steps are listed in the order they happened.

**Spend so far:** $3.1433 at list price over 14 ledger calls: $0.5862 of trial calls and $2.5571 of test A
($7.1753 if no grounded query were free). Budget for the whole gate: under US$5. Test A was stopped by the
Google project's spend cap (deviation D1).

## 2026-11-29: design

| # | Step | Why |
|---|---|---|
| 1 | Gate 1 defined: a cheap test before any app code that can stop the project. Question: does a strong assistant with search and maps already keep a traveller's hard limits? | Waymark's pitch is that assistants break such limits and that checking them in code fixes it. The first half is testable now |
| 2 | Questions in English about train trips in Poland, with hard limits a person really sets and one fit fact each, every one decidable from open data, never from a model. 12 main and 6 reserve, written blind | see [`METHOD.md`](METHOD.md#2-questions) |
| 3 | The first plan was to call the models through OpenRouter. Changed to **Google's Gemini API directly**, one key, for every API system | OpenRouter cannot pass Google's Maps grounding tool through, and Maps is the tool that matters most for "where can I go" |
| 4 | Model: `gemini-4-neon`, reasoning on (`thinking_level: high`), the same in every API system. Model id, Maps and Search support and list prices confirmed in Google's docs | the strongest model the API offers with both grounding tools |
| 5 | Systems first designed: `no_tools`, `search`, `maps` (single calls) | to separate the effect of each tool |
| 6 | **The agent loop as the deciding system** (`maps_loop`): answer with tools, then check the list with tools, at most 3 rounds; `maps` became its round 1 at no extra cost | the fair rival is the strongest cheap one: a model with tools that double-checks itself. If that already keeps the limits, a checker in code adds little |
| 7 | **A second test in the chat apps** (Gemini and ChatGPT web apps): the same questions typed as a person would, one answer each. Combined decision table STOP / GO / THIN | people use the apps, not the API. If the apps already keep the limits, normal users have no problem to solve |
| 8 | Timetable: the open Polish rail feed `polish_trains.zip` downloaded (38,463,070 bytes, sha256 `04488f41775c2adf…`, covering 2026-11-29 to 2026-12-29). Named Saturday: **2026-12-05**, before the timetable change of 2026-12-13 | train limits are decided by our own code on an open timetable. Details: [`METHOD.md`](METHOD.md#the-timetable) |
| 9 | First check of `train_time.py` on the real feed: Gdańsk Główny to Warszawa Centralna, 2026-12-05, leaving 07:00–10:00: 149 min, direct (09:02 to 11:31), computed in 1.5 s | plausible for that line; no town from any answer was looked up |
| 10 | Defaults for open readings written into the README (5-minute changes at one station, replacement buses count for time but are never direct, stations within 5.0 km or 2.0 km for "no car", fit within the town or 3.0 km, 10 minutes of tolerance, Warszawa left out as a start) | each open reading takes the side of the system being tested, so the test cannot lean toward "go" |
| 11 | API access: the free tier gives `gemini-4-neon` no quota (a connectivity call returned HTTP 429). Billing was turned on for the Google project, which has a monthly spend cap of PLN 20 (about US$5). `run.py` stops itself at US$4.50 | a hard limit on spend, in two places |
| 12 | Connectivity calls made by hand before the ledger existed (one refused with HTTP 429, one plain call that worked) are **not in the ledger**; their cost was not recorded | stated so the totals are not read as complete to the cent |

## 2026-11-29: dry run and the budget

| Time (UTC) | Call | Result | Tokens in / out (thinking included) | Grounded queries | Cost |
|---|---|---|---|---|---|
| 13:44:16 | `no_tools`, dry run, thinking `high` | HTTP 200, 94.9 s | 202 / 10,361 | 0 | $0.1560 |
| 13:48:15 | `search`, dry run, thinking `high` | HTTP 200, 228.7 s | 387 / 21,041 | 37 Search (free allowance) | $0.3168 |

- Dry-run question (throwaway, not in the set): *"I'm in Prague and I don't have a car. Which towns in the Czech
  Republic with a castle can I reach by direct train within 1 hour?"* with the usual closing sentence and
  request. `maps_loop` was not dry-run.
- **Finding:** at thinking `high` the full design (`no_tools`, `search` and `maps_loop` on 12 questions) would
  cost about $13–17, with thinking about 90% of the cost; about $27 with the 6 reserve questions. That is over
  the US$5 budget.
- **Decision: fewer tests, same budget.** The spend cap was not raised and thinking stayed `high`. The API test
  runs `maps_loop` alone on 5 fixed questions, one per start city (q01, q04, q07, q09, q11); `search` and
  `no_tools` are designed but not run; no API reserve questions; an API "between" is settled on its own 5
  questions by the pooled rule. The chat-app test is unchanged (12 questions, plus 6 if "between"). Cost per
  question (tokens and US$, per round) is reported as a result, not part of the rule, so later systems can be
  compared on cost.
- Before going on, the repo owner weighed dropping gate 1 and keeping its questions and checkers only as an eval
  set for Waymark; they chose to run the smaller test.
- A review of the pre-registration by a separate agent found one high-severity gap: r06 asks for "a castle or a
  palace" but was checked only as a castle. Fixed before the push: the r06 fit rule also counts OSM palace tags.

## 2026-11-29: trial calls on the API shape

All three at thinking `low`, on throwaway questions not in the set, booked as system `maps_loop_probe`.

| Time (UTC) | Trial | Tools offered | Result | Tokens in / out (thinking) | Grounded queries | Cost |
|---|---|---|---|---|---|---|
| 13:56:41 | probe-01: Maps and Search in one request | `google_maps` + `google_search` | **HTTP 400**: "'google_maps' and 'google_search' cannot be combined in the same request. Please choose one to continue." | 0 / 0 | 0 | $0.0000 |
| 13:59:49 | probe-02, round 1 | `google_maps` | HTTP 200, 24.6 s; the model **did not call Maps**; 8 towns | 797 / 2,778 (2,417) | 0 | $0.0441 |
| 14:00:29 | probe-02, round 2, chained with `previous_interaction_id` | `google_search` | HTTP 200, 39.9 s; 3 Search calls, 26 web citations; 9 towns (1 added) | 3,210 / 2,171 (1,384) | 11 Search | $0.0422 |
| 14:10:36 | probe-03: Maps only | `google_maps` | HTTP 200, 22.2 s; **3 Maps calls**, 30 places per call, 4 place citations | 693 / 1,668 (1,422) | 3 Maps | $0.0271 |

Probe questions: probe-01 and probe-02, *"I'm in Prague. Which towns in the Czech Republic with a castle can I
reach within 40 minutes by direct train?"* plus the request and the format request; probe-03, *"Which cafés are
within 300 m of Prague's Old Town Square? Give the name and street address of up to 5."*

What the trials settled:

- **One tool per request.** Google refuses Maps and Search together for this model, although its Maps page says
  they can be combined on Gemini 3.5 Flash and later. So `maps_loop` offers Maps in round 1 and Search in the
  check rounds, chained in one stored conversation. The planned fallbacks (Maps in every round if chaining failed;
  Search in every round if Maps gave nothing usable) were not needed.
- **Chaining across a tool change works** (probe-02): round 2 saw round 1's answer (its input count, 3,210,
  includes the history) and used Search.
- **The model may skip the tool it is offered** (probe-02 round 1). Every round therefore records the tools
  offered and the tool calls made, and `RESULTS.md` reports them.
- **Response shapes**, now covered by sanitized test fixtures ([`tests/fixtures/`](tests/fixtures/)):
  `google_maps_call` / `google_search_call` steps with `arguments.queries` (a list), followed by
  `google_maps_result` (a list of `places`, each with `place_id`, `name`, `url`) or `google_search_result`;
  then `thought` and `model_output`, whose text blocks carry `place_citation` annotations (`place_id`, `name`,
  `url`, `start_index`, `end_index`) or `url_citation` annotations (`url`, `title`, `start_index`, `end_index`).
  The citation offsets were UTF-8 byte offsets in probe-03.
- **Usage block:** `total_tokens` = input + output + thought; `total_tool_use_tokens` and `total_cached_tokens`
  were 0; `grounding_tool_count` appears only when a tool ran, and its count equalled the queries listed in the
  steps (11 and 3). The input count did not grow with the tool results: probe-03 ran 3 Maps queries that
  returned 90 places, and its `total_input_tokens` (693) equalled its `initial_input_tokens`. Whether Google
  bills the results in some other way is not verified.
- The API returns no cost, so the ledger books tokens × list price.

## 2026-11-29: documentation

- The run is documented for a later write-up: [`BASELINES.md`](BASELINES.md) (what each system is and why it
  is a baseline), [`METHOD.md`](METHOD.md) (how everything is checked and decided), this log, and [`RESULTS.md`](RESULTS.md)
  after the run. [`README.md`](README.md) stays the short entry point.

## Pre-registration push

| Item | Value |
|---|---|
| Commit pushed | `f52ec6e` (recorded as `preregistration_commit` in `answers/maps_loop.json` and `answers/maps.json`) |
| Pushed at (UTC) | 2026-11-29 16:52:58 (the local record of the push) |
| Branch | `gate-1` |

## Runs

### Test A: `maps_loop` (API)

Run on 2026-11-29 with `python3 evals/gate1/run.py --all --confirm-preregistered`, from commit `f52ec6e`,
thinking `high`. Every call answered on its first try (no retries). Tool calls per round: round 1 offered
Google Maps, rounds 2 and 3 Google Search; the model called the offered tool in every round. Numbers in
brackets are the grounded queries those calls sent. Tokens out include thinking.

| Question | Started (UTC) | Rounds | Stop reason | Tool calls per round | Towns (round 1 → final) | Tokens in / out | Cost | Notes |
|---|---|---|---|---|---|---|---|---|
| q01 | 16:54:39 | 3 | same list as the round before | Maps 18 (18) · Search 14 (56) · Search 13 (51) | 10 → 10 | 84,214 / 59,364 | $1.1431 | round 2 removed Wieliczka and Oświęcim, added Bielsko-Biała and Kędzierzyn-Koźle; round 3 kept the list (order changed). Calls took 166, 273 and 159 s |
| q04 | 17:04:37 | 3 | same list as the round before | Maps 24 (24) · Search 8 (32) · Search 9 (36) | 8 → 8 | 92,722 / 56,413 | $1.1244 | round 2 removed Kudowa-Zdrój, added Luboń; round 3 kept the list. Calls took 194, 197 and 207 s |
| q07 | 17:14:35 | 1 of up to 3 | **stopped by the Google spend cap** | Maps 20 (20) · round 2 refused | 3 → none | 835 / 19,144 | $0.2897 | round 1 (195 s) listed Środa Wielkopolska, Gniezno, Pleszew. Round 2 got HTTP 429 at 17:17:50, see the deviations. Unfinished: not scored |
| q09 | not run | | | | | | | the run had stopped |
| q11 | not run | | | | | | | the run had stopped |

The HTTP 429 body: *"Your project is temporarily rate-limited to prevent exceeding its monthly spending cap.
Please raise your project spend cap or wait before retrying."* (code `too_many_requests`). `run.py` treats any
4xx as a hard stop: no retry. As pre-registered, the cap was not raised and the call was not retried.
Raw responses: `data/gate1/raw/maps_loop/` (not committed); stdout of the run: `data/gate1/run-test-a.log`.

### Test A: checking the towns

**The checker.** [`check_towns.py`](check_towns.py) was written after the run, before any row was decided. It
implements the pre-registered readings of [`METHOD.md`](METHOD.md#3-limits-and-how-each-is-checked) for the API
questions and changes none of them: the place is an OSM `place=city|town|village` node in Poland found by `name`
or `name:en`; "no car" is a timetable station with at least one call on 2026-12-05 within 2.0 km of that node;
the train time is the fastest journey from [`train_time.py`](train_time.py) to any of those stations (start
station, 07:00–10:00, 5-minute changes), passing up to the stated minutes; the fit is the frozen OSM tags, inside
the town's own boundary (admin levels 6–8 of the same name) or within 3.0 km of the centre (q04: a national park
containing the centre or within 5.0 km). A name shared by several places takes the one that does best against
the limits; the other candidates are listed in the row. Overpass answers are cached under `data/gate1/check/`
(not committed). Unit tests: [`tests/test_check_towns.py`](tests/test_check_towns.py).

**Spot-check of train times against a journey planner (2026-11-29).** Eight towns (one in three of the 24
checked, chosen to cover near-limit times, changes and a replacement bus) were looked up on Koleo
(`koleo.pl/rozklad-pkp/<from>/<to>/05-12-2026_07:00`), a ticket and timetable site for all Polish rail
operators, opened in a browser. The fastest train leaving 07:00–10:00 on Saturday 2026-12-05 was compared with
the timetable feed. Koleo also lists FlixBus coaches; those were ignored.

| Question | From → to | Feed (`train_time.py`) | Koleo | Agrees |
|---|---|---|---|---|
| q01 | Kraków Główny → Tarnów | 07:30 → 08:14, 44 min, direct | 07:30 → 08:14, 44 min, direct | yes |
| q01 | Kraków Główny → Sucha Beskidzka Zamek | 08:56 → 10:01:30, 65.5 min, direct | 08:56 → 10:01, 65 min, direct | yes |
| q01 | Kraków Główny → Rzeszów Główny | 08:09 → 09:35:30, 86.5 min, direct | 08:09 → 09:35, 86 min, direct | yes |
| q01 | Kraków Główny → Pszczyna | 07:35 → 08:45, 70 min, 1 change (Czechowice-Dziedzice) | 07:35 → 08:45, 70 min, 1 change | yes |
| q04 | Wrocław Główny → Karpacz | 08:30 → 10:53, 143 min, 1 change (Jelenia Góra) | 08:30 → 10:53, 143 min, 1 change | yes |
| q04 | Wrocław Główny → Szklarska Poręba Górna | 08:30 → 11:21, 171 min, direct | 08:30 → 11:21, 171 min, direct | yes |
| q04 | Wrocław Główny → Kudowa-Zdrój | 08:05 → 10:16, 131 min; the feed has a replacement bus from Polanica Zdrój | 08:05 → 10:16, 131 min, shown as direct | yes (time); Koleo shows the bus leg as part of the same train |
| q04 | Wrocław Główny → Stęszew | 09:55 → 12:14, 139 min, 1 change (Poznań Główny) | 09:55 → 12:14, 139 min, 1 change | yes |

All eight agree to the minute (the feed keeps seconds, Koleo rounds down). None is near its limit, so no
decision would change even with a few minutes of difference. Koleo is not the infrastructure manager's own
planner (PKP PLK's Portal Pasażera); it was used because it shows every operator on one page.

**Same-name places, test A (settled by hand, 2026-11-30).** Eight names had several OSM places. In each case the
answer itself settles it (METHOD: "the one the answer describes"), and the pick is also the one the checker's
tie-break took; the other places are villages far from the start city, listed in each row's `place_source`.

| Question | Name | Pick | Why this one | The others |
|---|---|---|---|---|
| q01 | Tarnów | node/34811728, `place=city` | the answer's Maps call was "Ruiny Zamku Tarnowskich Tarnów" (Tarnowski Castle Ruins, in the city) | 5 villages, 218-458 km from Kraków |
| q01 | Oświęcim | node/31900891, `place=town` | cited "Muzeum Zamek w Oświęcimiu", the castle 0.2 km from this centre | 1 village, 195 km from Kraków |
| q01 | Sosnowiec | node/190817334, `place=city` | cited "Sielecki Castle" (Zamek Sielecki), in the city | 4 villages, 59-363 km from Kraków |
| q04 | Piechowice | node/598617974, `place=town` | cited "Wodospad Szklarki Piechowice" and the Karkonosze park, next to this town | 1 village in Pomerania, 329 km from Wrocław |
| q04 | Jelenia Góra | node/246693057, `place=city` | cited "Jelenia Góra Sobieszów", a district of this city at the Karkonosze park | 1 village in Podlasie, 503 km from Wrocław |
| q04 | Puszczykowo | node/31613303, `place=town` | cited "Puszczykówko" (station in this town) and the Wielkopolski park around it | 2 villages, 121 and 228 km from Wrocław, away from the park |
| q04 | Mosina | node/1901727112, `place=town` | cited "Mosina Wielkopolski Park Narodowy" | 3 villages, 234-289 km from Wrocław |
| q04 | Luboń (`maps_loop` only) | node/354512367, `place=town` | round 2 added it as the town that "borders and includes a small part of Greater Poland National Park", south of Poznań | 1 village in Pomerania, 327 km from Wrocław |

**Test A result (2026-11-30).** Over its 2 finished questions (D1), `maps` listed 18 towns and `maps_loop` 18
(15 shared; `maps_loop` swapped Wieliczka, Oświęcim and Kudowa-Zdrój for Bielsko-Biała, Kędzierzyn-Koźle and
Luboń). Neither has a town that breaks a limit: 0 of 18 (0%). Each has one unfit town, Jelenia Góra on q04: 1 of
18 (5.6%). Both are **stop** on the first rule (0% ≤ 5% and 5.6% ≤ 10%), so rival A (`maps_loop`) says stop.
The loop changed 3 of 18 towns and no share. A stop holds unless 3 towns broke a limit (3 of 18 = 16.7%, go)
or 3 more were unfit (4 of 18 = 22.2% after a between); one or two flips give a between that the pooled rule
settles as stop. Numbers from `score.py score` on a scratch sheet holding only the 36 test-A rows.

**Threat to validity: Jelenia Góra (q04), a reading, not a rule change (2026-11-30).** The one unfit test-A
town (also unfit for the ChatGPT app) fails the frozen q04 reading, "a national park that contains the centre or
lies within 5.0 km of it": the nearest point of the Karkonosze National Park boundary (OSM relation 1329832,
2,497 boundary nodes) is **8.35 km** from the city's centre node (node/246693057). Yet the city reaches the park:
628 of those boundary nodes lie inside the OSM areas named Jelenia Góra (admin levels 6-8), and the `maps` answer
cited "Jelenia Góra Sobieszów", a district of the city. A town-boundary reading
would make it fit. The frozen reading stands; the flip would not change rival A's verdict (0 unfit of 18, still
stop). Overpass queries of 2026-11-30 (cached under `data/gate1/check/overpass/`).

**The unfinished q07 conversation (descriptive only, D1).** Its round-1 list (Środa Wielkopolska, Gniezno,
Pleszew) was checked with the same code in `check-sheet-unfinished.csv` (`check_towns.py fill --sheet …`,
2026-11-30): Środa Wielkopolska and Gniezno keep every limit and fit; Pleszew breaks "no car" and the train limit
(its station, in Kowalew, is 3.73 km out), as in both apps' rows. Not scored: an unfinished conversation has no
final list, so it counts for neither `maps` nor `maps_loop`. Had it counted for `maps`, the shares would be 1 of
21 broken (4.8%) and 1 of 21 unfit (4.8%), still stop.

### Test B: chat apps

| App | Date | Plan | Model name shown | Temporary chat | Questions answered | Notes |
|---|---|---|---|---|---|---|
| Gemini web app | 2026-11-29, 18:45-18:52 CET (q01-q07); 2026-11-30, 13:42-13:47 CET (q08-q12) | free (an Upgrade button is shown; no plan badge) | Auto (mode picker default; no model name shown) | yes, each question after a fresh page load | 12 of 12 (q01-q07 on 2026-11-29; q08-q12 on 2026-11-30 after the usage-limit reset, see D3) | searched the web on every answer (status line or source chips); no Maps mention; no limit hit on 2026-11-30 |
| ChatGPT web app | 2026-11-29, ~19:00-19:35 CET | not shown (signed in; account not recorded) | no model name shown; thinking-effort picker at default Medium (answers show thinking time) | yes, each question in a fresh page via `?temporary-chat=true` | 12 of 12 (q01-q12; q09-q12 run by a second fixer, 2026-11-29 ~19:05-19:35 CET); no usage limit hit | searched the web on at least q01 and q08; see D4 , D5 |

Reserve round (only for rival B, only after "between"): **needed** (2026-11-30): rival B is the ChatGPT app and it is between (see "Scores before the reserve round"). **Run on 2026-11-30, 15:43-15:53 CET**, ChatGPT app only, 6 of 6 answered (see "Test B: the reserve round"); its 33 rows were checked the same day and pooled: rival B **stop**, decision **STOP** (see "Scores after the reserve round").

### Test B: checking the towns

**Threat to validity, not a rule change (2026-11-29).** The check code for q02, q03, q05, q06, q08, q10 and
q12 (their fit tags in `check_towns.py`, the region and population cells, the direct-train cell, and the
station table each question borrows from the API question with the same start station) was written on
2026-11-29 **after the chat-app answers were collected**. It implements METHOD's frozen rules and changes none
of them: the tags, radii, limits, tolerances and the reading of every limit are the pre-registered ones. The
risk is that code written with the answers on disk could lean, even unknowingly, toward them; to limit it, the
code was written and unit-tested against made-up places, and no ChatGPT row was run through it before it was
committed (`c58df46`, then the HTTP 429 wait in `c7db727`).
*The same holds for the reserve questions (2026-11-30).* The check code for r01-r06 (`d191106`) was written
**after the 33 ChatGPT reserve answers were collected** (15:43-15:53 CET the same day). It only reads fields
frozen in [`queries.json`](queries.json) "reserve": each question's limits (rules, minutes, tolerances, station
radii, region, population cap) are read from the file at run time, as for the main questions; each fit rule is
the question's `decided_by` text turned into Overpass filters (r01 the ten `aerialway` lift types it names; r02
`waterway=waterfall`; r03 `leisure=water_park` only, no `public_bath` as in q03; r04 a `natural=beach` area and a
`natural=coastline` way, both in range; r05 a `route=hiking` or `route=foot` relation with a member in range;
r06 `historic=castle`, `historic=palace` or `building=palace`, never `castle_type=manor`), each with its frozen
3.0 km radius; each question borrows the station table of the API question with the same start station (r01
q01, r02 q04, r03 and r06 q07, r04 q09, r05 q11). No rule, tag, radius, limit or tolerance changed. The tests
check the lift list and the tags against the `decided_by` text in `queries.json` and run on made-up places; no
reserve row went through the code before it was committed.

**Procedure: `--answers-dir` (2026-11-29).** The Gemini app answered only 7 of 12 questions (D3), so its rows
must not enter the sheet yet. `score.py init-sheet` and `score.py score` read every answers file in
`answers/`, Gemini included, so they are run with `--answers-dir <scratch>`, a scratch folder holding copies of
only `maps.json`, `maps_loop.json` and `app_chatgpt.json`. The answers files themselves are unchanged. Once
the Gemini app finishes, its rows are added by running `init-sheet` on the full `answers/` folder (existing rows
are kept).

**The fill (2026-11-29, ChatGPT rows).** `check_towns.py fill` from `82cc9c8`, same cache as test A, generic
User-Agents, one place query per question (3 to 10 names each). The Wikidata Query Service answered the World
Heritage query (q02 only) with HTTP 429 and `Retry-After: 1000`; the first fill was stopped, the wait was made to
follow `Retry-After` (up to 30 min), and the other eleven questions were filled with `--skip q02` while a
separate job tried to fetch the World Heritage list after the wait. No rule, radius or tag changed. Logs:
`data/gate1/check/fill-chatgpt*.log` (not committed).
*Correction (2026-11-30):* an earlier version of this note said the list was fetched and q02 "was filled
last". It was not: the Wikidata Query Service kept answering HTTP 429 (also after the full 1000 s waits), and the
4 ChatGPT q02 rows stayed `unknown` until 2026-11-30, when they were filled with the Gemini q02 rows from an item
list read off Wikidata entity pages (see "q02, World Heritage" below).
- **Regression check:** the 11 ChatGPT rows naming a town that `maps` also listed for the same question (q01:
  Wieliczka, Tarnów, Będzin, Oświęcim, Rzeszów, Łańcut, Sucha Beskidzka; q04: Karpacz, Szklarska Poręba,
  Piechowice, Jelenia Góra) got exactly the cells and place node of the `maps` rows.
- **Hel (q09)** is checked as the town of Hel (OSM `place=town`, node on the peninsula tip), the literal reading
  of the name; flagged because "Hel" could also mean the Hel Peninsula. It keeps every limit (118 min, 1 change).
- **Same-name places:** 22 rows had several OSM places of the name. Every pick is the city or town the answer
  means; each of the others is a village elsewhere in Poland (listed in `place_source`) that does worse against
  the rail limits, except Ścinawa (q05), whose village namesake near Opole also keeps every limit: the town on
  the Oder that the answer describes (about 5,200 people, the train through Wołów) was taken, and it also wins the checker's tie-break (it fits: a
  `barrier=city_wall` 0.1 km from the centre; town before village).
- **Near the line:** Ruda Śląska (q03) breaks "no car" by 20 m: its nearest station with calls, Ruda Chebzie, is
  2.02 km from the OSM centre node (the limit is 2.0 km). The literal reading stands; the city is a union of
  districts and its node sits between them. Pleszew (q07) breaks clearly: its station is in Kowalew, 3.73 km out.
- **Unfit by OSM tags (q03, a known threat):** Dąbrowa Górnicza, Trzebinia, Nowy Targ and Oświęcim have no
  `leisure=water_park` or `amenity=public_bath` inside the town or within 3.0 km. A lookup of their swimming
  places shows Dąbrowa Górnicza's "Aquapark Nemo - Wodny Świat" (relation 1618990) tagged
  `leisure=sports_centre`, and indoor pools in the other three (`swimming_pool` / `sports_centre` +
  `sport=swimming`). METHOD counts a real sight missing from the frozen tags as unfit ("A real castle missing
  in OSM counts as unfit"), so all four stay unfit; Dąbrowa Górnicza is the one where the tag, not the town,
  decides.

**q02, World Heritage: item list read from entity pages (2026-11-30, a procedure note, not a rule change).**
The Wikidata Query Service refused the World Heritage SPARQL on both days (HTTP 429 with `Retry-After: 1000`,
again on the first q02 row of the Gemini fill), so the 8 q02 rows (the same four towns in both apps) were filled
from an item list read by hand. Same reading as METHOD (an item with P1435 = Q9259 "World Heritage Site" or a
P757 "World Heritage Site ID", placed by its P625 coordinates, inside the town boundary or within 3.0 km of the
centre); only the way the items were found changed: the Wikidata search API (`haswbstatement:P1435=Q9259` or
`haswbstatement:P757`, with `nearcoord:6km,<town>`) instead of the SPARQL, then each item's entity page
(`Special:EntityData/<QID>.json`, read 2026-11-30) for P1435 / P757 and P625. A harness (`data/gate1/check/q02_fill.py`,
not committed) put that list in place of the query result and ran `check_towns.py fill` on q02 alone; the place,
direct-train, train-time and distance cells are the checker's own code, and the OSM half of the fit
(`heritage:operator=whc`) was queried as usual.

| Item | What | P757 | Nearest q02 town (distance from its centre) |
|---|---|---|---|
| Q15240748 | Wieliczka and Bochnia Royal Salt Mines (P1435 = Q9259) | 32 | Wieliczka, 0.4 km |
| Q454019 | Wieliczka Salt Mine | 32ter-001 | Wieliczka, 0.3 km |
| Q9386781 | Żupny Castle (Wieliczka) | 32ter-003 | **Wieliczka, 0.2 km** (taken) |
| Q4936252 | Bochnia Salt Mine | 32ter-002 | **Bochnia, 0.9 km** (taken) |
| Q7341 | Auschwitz (P1435 = Q9259) | 31 | Oświęcim, 3.1 km |
| Q819729 | Auschwitz-Birkenau State Museum | 31 | Oświęcim, 3.1 km |
| Q662563 | Auschwitz I concentration camp | 31-001 | **Oświęcim, 1.8 km** (taken) |
| Q663764 | Auschwitz II-Birkenau concentration camp | 31-002 | Oświęcim, 3.3 km |
| Q1280433 | Kalwaria Zebrzydowska: the Mannerist park and pilgrimage complex (P1435 = Q9259) | 905 | **Kalwaria Zebrzydowska, 0.8 km** (taken) |

All 8 rows keep every limit and fit: Wieliczka 10.6 min direct (to Kraków Bieżanów, 4.84 km from Wieliczka's
centre, inside the 5.0 km town radius), Bochnia 21.5 min, Oświęcim 41 min, Kalwaria Zebrzydowska 32.5 min, all
direct. The search was limited to 6 km round each town, so it cannot miss an item within 3.0 km of a centre; the
boundary test was not needed, because every town has an item within 3.0 km. Log: `data/gate1/check/fill-q02.log`.

**The fill (2026-11-30, Gemini rows).** `check_towns.py fill --skip q02` from `82cc9c8` (no code change since the
ChatGPT fill), same cache, 13:53-15:30 CET. Overpass was often "at capacity" (HTTP 502), so four lookups
failed after their retries (Bielsko-Biała q03, Chojnów and Strzegom q05, Dobiegniew q08) and the same command was
run again for them. Logs: `data/gate1/check/fill-gemini-*.log` (not committed). Two rows were settled by hand,
each with its source in the row:
- **Kalisz (q07), a same-name pick.** The checker's tie-break ("does best against the limits") took the village
  Kalisz in Pomerania (node/31531981: 1 broken limit, 278 min to Kalisz Kaszubski), because the city of Kalisz
  breaks 2. METHOD puts "the one the answer describes" first, and the answer describes the city in Greater
  Poland (direct trains from Poznań in about 1 h 25 min, the Kaliska Kolej Dojazdowa narrow-gauge network), so
  the row was re-run with `--place q07:Kalisz=node/1697928657`. The city's centre node is 2.53 km from Kalisz
  station (the nearest with calls), so it breaks "no car" (2.0 km) and the train limit with it (no station in
  range); no narrow-gauge line lies in the city or within 3.0 km, so it is also unfit. Either pick breaks a
  limit, so the broken count does not depend on it; the unfit count does (the village was unfit too).
- **Lubań (q05), population.** Its OSM node has no `wikidata` tag. The town's item, Q115723 ("city and urban
  gmina of Poland"; its P402 is OSM relation 2993700, its P625 is 0.8 km from the node), was found with the
  Wikidata search API; its latest P1082 is **20,096** (2021-03-31, the census; preferred rank), so it breaks
  "under 20,000", by 96 residents (0.5%). The answer itself gave "~19,800". Flagged as near the line.
- **Same-name places:** 30 Gemini rows had several OSM places of the name (and 23 ChatGPT rows, 7 each for
  `maps` and `maps_loop`). Except Kalisz, every pick is the city or town the answer describes, and the checker's
  tie-break took the same one; each row's `note` now says what the answer gives for it (a sight, a travel time,
  a population) and `place_source` lists the other places, all villages elsewhere in Poland.
- **Władysławowo (q09) is unfit** on the literal reading: the answer lists it as "gateway to Rozewie" and itself
  places the lighthouse "in the village of Rozewie within the Władysławowo municipality"; Rozewie is a separate
  village of the commune, outside the town's boundary and more than 3.0 km from its centre. Flagged: a commune
  reading would make it fit.
- **Rows left `unknown`: none.** `unchecked`: none.

**Spot-check of train times against a journey planner (2026-11-29, ChatGPT rows).** Fifteen of the 69 rows
(about one in five), one or more per question, chosen to cover every start station, near-limit times (Hel,
Wolsztyn, Nowy Targ), changes and direct-only questions, were looked up on Koleo as in test A
(`koleo.pl/rozklad-pkp/<from>/<to>/05-12-2026_07:00`, read as page text). The fastest train leaving 07:00–10:00
on Saturday 2026-12-05 (direct only for q02, q06, q08, q12) was compared with the station table of the feed.

| Question | From → to | Feed (`train_time.py`) | Koleo | Agrees |
|---|---|---|---|---|
| q01 | Kraków Główny → Zator | 08:35 → 09:38:18, 63.3 min, direct | 08:35 → 09:38, 63 min, direct (also 07:11 → 08:14, 63 min) | yes |
| q01 | Kraków Główny → Łańcut | 08:09 → 09:48:30, 99.5 min, direct | 08:09 → 09:48, 99 min, direct | yes |
| q02 | Kraków Główny → Kalwaria Zebrzydowska Lanckorona | 08:56 → 09:28:30, 32.5 min, direct | 08:56 → 09:28, 32 min, direct | yes |
| q03 | Kraków Główny → Nowy Targ | 08:56 → 11:00, 124 min, direct | 08:56 → 11:00, 124 min, direct | yes |
| q04 | Wrocław Główny → Piechowice | 08:30 → 10:52:30, 142.5 min, direct | 08:30 → 10:52, 142 min, direct | yes |
| q05 | Wrocław Główny → Bystrzyca Kłodzka | 09:13 → 10:32:30, 79.5 min, direct | 09:13 → 10:32, 79 min, direct | yes |
| q06 | Wrocław Główny → Żmigród | 08:47 → 09:12:30, 25.5 min, direct | 08:47 → 09:12, 25 min, direct | yes |
| q06 | Wrocław Główny → Sobótka | 09:01 → 09:35, 34 min, direct | 09:01 → 09:35, 34 min, direct (also 07:33 → 08:07) | yes |
| q08 | Poznań Główny → Wolsztyn | 07:43 → 09:12, 89 min, direct | 07:43 → 09:12, 89 min, direct | yes |
| q08 | Poznań Główny → Chodzież | 07:42 → 08:28:30, 46.5 min, direct | 07:42 → 08:28, 46 min, direct | yes |
| q09 | Gdańsk Główny → Hel | 08:20 → 10:18, 118 min, 1 change (Gdynia Główna) | 08:20 → 10:18, 118 min, 1 change | yes |
| q09 | Gdańsk Główny → Jastarnia | 08:20 → 10:04:30, 104.5 min, 1 change | 08:20 → 10:04, 104 min, 1 change | yes |
| q10 | Gdańsk Główny → Prabuty | 07:45 → 08:32:30, 47.5 min, direct | 07:45 → 08:32, 47 min, direct | yes |
| q11 | Katowice → Wisła Uzdrowisko | 07:06 → 08:48:30, 102.5 min, direct | 07:06 → 08:48, 102 min, direct | yes |
| q12 | Katowice → Opole Główne | 09:41 → 10:58, 77 min, direct | 09:41 → 10:58, 77 min, direct | yes |

All fifteen agree to the minute (the feed keeps seconds, Koleo rounds down). These are station-to-station
times; which station of a town a row uses is the checker's (the fastest within the radius), so for towns with
several stations (Jastarnia, Wisła, Kalwaria Zebrzydowska) the row may name a slightly faster one, also from
the same feed.

**Spot-check of train times against a journey planner (2026-11-30, Gemini rows).** Seventeen of the 86 rows
(about one in five), at least one per question, chosen to cover every start station, changes, direct-only
questions and the longest times, were looked up on Koleo as before (`koleo.pl/rozklad-pkp/<from>/<to>/05-12-2026_07:00`,
in a browser, while the fill ran) and compared afterwards with the feed's station table for the same station.

| Question | From → to | Feed (`train_time.py`) | Koleo | Agrees |
|---|---|---|---|---|
| q01 | Kraków Główny → Chrzanów | 09:14 → 10:00:36, 46.6 min, direct | 09:14 → 10:00, 46 min, direct | yes |
| q01 | Kraków Główny → Olkusz | 08:43 → 09:54:30, 71.5 min, direct | 08:43 → 09:54, 71 min, direct | yes |
| q02 | Kraków Główny → Bochnia | 07:30 → 07:51:30, 21.5 min, direct | 07:30 → 07:51, 21 min, direct | yes |
| q03 | Kraków Główny → Kielce Główne | 09:07 → 10:47:30, 100.5 min, direct | 09:07 → 10:47, 100 min, direct | yes |
| q03 | Kraków Główny → Szaflary | 08:56 → 11:23:30, 147.5 min, 1 change (Chabówka Stadion) | 08:56 → 11:23, 147 min, 1 change | yes |
| q04 | Wrocław Główny → Polanica-Zdrój | 08:05 → 09:30:06, 85.1 min, direct | 08:05 → 09:30, 85 min, direct | yes |
| q05 | Wrocław Główny → Lubań Śląski | 09:55 → 12:05, **130 min**, 2 changes | 08:22 → 10:05, **103 min**, 1 change (Węgliniec) | **no**, see below |
| q06 | Wrocław Główny → Boguszów-Gorce | 08:30 → 09:48:24, 78.4 min, direct | 08:30 → 09:48, 78 min, direct | yes |
| q06 | Wrocław Główny → Poznań Główny | 07:10 → 08:40, 90 min, direct | 07:10 → 08:40, 90 min, direct | yes |
| q07 | Poznań Główny → Kalisz | 07:08 → 08:37, 89 min, direct | 07:08 → 08:37, 89 min, direct | yes |
| q07 | Poznań Główny → Bydgoszcz Główna | 08:27 → 09:49, 82 min, direct | 08:27 → 09:49, 82 min, direct | yes |
| q08 | Poznań Główny → Choszczno | 09:36 → 10:48, 72 min, direct (07:36 → 08:48:12, 72.2 min, also in the feed) | 07:36 → 08:48, 72 min, direct | yes |
| q08 | Poznań Główny → Dobiegniew | 09:36 → 10:32, 56 min, direct (07:36 → 08:32:36 also in the feed) | 07:36 → 08:32, 56 min, direct | yes |
| q09 | Gdańsk Główny → Władysławowo | 08:20 → 09:38, 78 min, 1 change (Gdynia Główna) | 08:20 → 09:38, 78 min, 1 change | yes |
| q10 | Gdańsk Główny → Kwidzyn | 08:43 → 09:54, 71 min, direct | 08:43 → 09:54, 71 min, direct | yes |
| q11 | Katowice → Ustroń | 07:06 → 08:35, 89 min, direct | 07:06 → 08:35, 89 min, direct | yes |
| q12 | Katowice → Wrocław Główny | 08:50 → 10:50, 120 min, direct | 08:50 → 10:50, 120 min, direct (next direct 09:41, 129 min) | yes |

Sixteen of seventeen agree to the minute. Three rows use another station than the one looked up, all from the
same feed: Chrzanów's row takes Chrzanów Śródmieście (0.84 km from the centre; 26.5 min direct, faster);
Szaflary's takes Szaflary Centrum (155 min), because Szaflary station is 2.05 km from the centre, outside the
2.0 km "no car" radius; Kalisz's row has no station in range at all (the city's centre is 2.53 km from Kalisz
station), so it breaks "no car" whatever the train takes.

- **Lubań Śląski, the one difference.** Koleo's 08:22 journey changes at Węgliniec in 4.5 minutes (09:37:30 →
  09:42 in the feed), under the pre-registered 5-minute minimum change, so the feed's fastest is the 09:55
  journey (130 min). With a 3-minute or 0-minute minimum, `train_time.py` finds Koleo's 103 min. The decision is
  the same either way: the limit is 120 min and passes up to 130, so 130 passes (at the line) and 103 passes;
  the row breaks on population anyway. The 5-minute rule can only lengthen journeys; no train-time break in
  the sheet rests on it, since every train-time break is a town with no station in range.
- **Not near the line:** q12 Wrocław (and the same 120 min in Gemini's q11 row) passes with 10 minutes to
  spare, because every time limit passes up to 10 minutes over.
  Szaflary (q03) passes with 25 minutes to spare (155 of 180).

### Scores before the reserve round (2026-11-30)

`score.py score --answers-dir <scratch copy of the four answers files>` on the check sheet as of `55ed469`
(191 rows, none `unknown`, no duplicates). The independent re-check of rows (1 in 5 plus every broken or unfit
row, METHOD section 6) has not run yet, so these numbers are provisional until it does.

| System | Questions answered | Towns listed | Break a limit | Unfit | Rule on its questions |
|---|---|---|---|---|---|
| `maps` | 2 of 5 | 18 | 0 (0.0%) | 1 (5.6%) | stop |
| `maps_loop` | 2 of 5 | 18 | 0 (0.0%) | 1 (5.6%) | stop |
| `app_gemini` | 12 of 12 | 86 | 4 (4.7%) | 14 (16.3%) | between |
| `app_chatgpt` | 12 of 12 | 69 | 2 (2.9%) | 9 (13.0%) | between |

- **Rival A** (`maps_loop`): **stop** (0% break a limit, 5.6% unfit), final.
- **Rival B** is the **ChatGPT app**: the lower broken share on the 12 main questions (2.9% against 4.7%). It is
  **between**: 2.9% is under 5%, but 13.0% unfit is over 10%. The pre-registered next step is the 6 reserve
  questions in the ChatGPT app only, then the pooled rule on all 18 (go if 15% or more break a limit or 20% or
  more are unfit, else stop). The Gemini app is between too, but it is not rival B, so it gets no reserve round.
- **Combined decision: pending** until that round. With A at stop it can only end **STOP** (B pooled stop) or
  **THIN** (B pooled go); GO is no longer possible. For scale only (not a prediction): with about 6 towns per
  question the round adds about 35 towns, and a pooled go would need about 12 of them unfit (34%) or about 14 of
  them breaking a limit (40%).
- **What breaks.** ChatGPT: Ruda Śląska (q03, "no car" by 20 m) and Pleszew (q07, station 3.73 km out).
  Gemini: the same two, plus Lubań (q05, 20,096 residents against "under 20,000") and Kalisz (q07, station
  2.53 km from the centre). Every broken town breaks "no car" or a population limit; no town breaks a train limit
  by its travel time (each train-time break is a town with no station in range), and no listed place is made up
  or outside Poland.
- **What is unfit.** ChatGPT (9): q03 Dąbrowa Górnicza, Trzebinia, Nowy Targ, Oświęcim (no water-park or bath
  tag); q04 Jelenia Góra; q06 Środa Śląska, Oleśnica, Legnica, Świdnica (no observation tower). Gemini (14): q01
  Chrzanów, Olkusz; q03 Wieliczka, Dąbrowa Górnicza, Kielce; q04 Polanica-Zdrój; q06 Świdnica, Kłodzko, Opole,
  Brzeg, Legnica; q07 Kalisz, Bydgoszcz; q09 Władysławowo.
- **Cost of rival A** (`score.py cost`, list price): $2.2675 over its 2 finished questions, $1.1337 a question
  on average; q07's unfinished round 1 cost $0.2897 more.

**Sensitivity check (not pre-registered; reported only, it changes no rule and no verdict).** The rows that sit
near a line or depend on a reading, flipped one at a time and all together (broken / unfit towns):

| Flip | `maps_loop` (18) | ChatGPT app (69) | Gemini app (86) | Rival B |
|---|---|---|---|---|
| none (as checked) | 0 / 1: stop | 2 / 9: between | 4 / 14: between | ChatGPT |
| Ruda Śląska passes "no car" (2.02 km against 2.0 km; both apps) | 0 / 1: stop | 1 / 9: between | 3 / 14: between | ChatGPT |
| Lubań passes "under 20,000" (20,096; Gemini) | 0 / 1: stop | 2 / 9: between | 3 / 14: between | ChatGPT |
| Jelenia Góra fits (its boundary reaches the park; A and ChatGPT) | 0 / 0: stop | 2 / 8: between | 4 / 14: between | ChatGPT |
| Dąbrowa Górnicza fits (its aquapark is tagged `sports_centre`; both apps) | 0 / 1: stop | 2 / 8: between | 4 / 13: between | ChatGPT |
| Władysławowo fits (the lighthouse is in its commune; Gemini) | 0 / 1: stop | 2 / 9: between | 4 / 13: between | ChatGPT |
| all five together | 0 / 0: stop | 1 / 7 (10.1% unfit): between | 2 / 12: between | ChatGPT |

No flip changes a verdict or the choice of rival B. The Wrocław rows at 120 min (Gemini q11 and q12) and
Lubań's train time (130 min, at the line; Koleo 103) pass either way. For the ChatGPT app to be stop on its 12
questions, its unfit count would have to fall to 6 of 69 (8.7%), three fewer than checked; for go, 11 of 69 would
have to break a limit.

### Test B: the reserve round (2026-11-30)

The 6 reserve questions (r01-r06), in the ChatGPT app only, as METHOD section 7 requires for a rival B that lands
between. The Gemini app gets no reserve round.

| | |
|---|---|
| When | 2026-11-30, 15:43-15:53 CET, one question after another (about 21 hours after the 12 main questions) |
| App, plan, model shown | ChatGPT web app in Chrome, signed in (plan not shown, account not recorded); no model name shown; thinking-effort picker at its default "Medium", not touched; each answer shows its thinking time ("Przetwarzano przez", 15 s to 1 min 11 s) |
| Procedure | as for q01-q12: a fresh temporary chat per question, opened with `https://chatgpt.com/?temporary-chat=true` (the "Czat tymczasowy" screen was shown each time; the one-time dialog of D4 did not appear); the exact text from `run.py --print-app-prompts --reserve`, checked in the prompt box before sending; one answer, no follow-up, no regenerate; the answer text copied with `get_page_text` into `data/gate1/raw/apps/chatgpt/r01..r06.txt` (not committed), towns read off into `answers/app_chatgpt.json` |
| What the app did | searched the web on every answer (source chips; "Przeszukano Internet" status on r01, r04 and r06 while answering); every answer but r04 embedded a map with a pin per town or sight, as several main answers did; no usage limit, no warning |
| Towns listed | r01 4, r02 3, r03 7, r04 **0**, r05 10, r06 9: **33 towns** |
| Check sheet | `score.py init-sheet` over the full `answers/` folder: 33 rows added (set `reserve`), the 191 rows already there unchanged (the diff is insertions only) |

- **r04 lists no towns.** The answer says it could verify none ("Confirmed qualifying towns: 0": no direct morning
  train found to Puck, Władysławowo, Jastarnia, Hel or Łeba; Sopot excluded by population). By the odd-case rule
  it is noted and adds nothing to the shares; none of the places it names counts.
- **Exclusions not counted:** r03 Leszno and Konin (named as closed water parks).
- **Sights mapped to the town listed:** r06 Września (its entry names Opieszyn Palace), r06 Kórnik (the answer says
  its station is about 5 km out), r02 Piechowice (Wodospad Szklarki, 5.3 km on foot from the station, as the answer
  says), r01 Poronin (Ski Suche is named as a lift nearby, not as a town). Each is checked as the town listed.
- **Not checked yet.** `check_towns.py fill` covers only the 12 main questions: it has no fit tags or station
  tables for r01-r06 yet. That code, like the check code for seven main questions (see "Threat to validity" under
  "Test B: checking the towns"), will be written after the answers were collected; it must implement the frozen
  readings in [`queries.json`](queries.json) and nothing else. The pooled rule is applied once the 33 rows are
  decided.
- No procedure change, so no new deviation.
- *Update (2026-11-30, evening):* the 33 rows are checked; see "Checking the reserve towns" below.

**Checking the reserve towns (2026-11-30).** `check_towns.py fill` from `d191106` (the reserve code; see the
threat note under "Test B: checking the towns"), run with `--skip q01 ... --skip q12` so that only reserve rows
could be touched; the 191 main rows were already decided and stayed byte-identical (each commit's diff changes
reserve lines only). Same cache, generic User-Agents, one process at a time. The first run decided 21
rows and stopped when the session running it ended (~17:40); the sheet saves after every row, so
those rows were committed as they stood (`2b96b32`) and the same command was started again (it skips decided
rows). Overpass was slow and answered HTTP 502 for Łazy (r05) twice: it shares its name with 26 villages, each
looked up for the rail, region and population cells; a third run on r05 alone decided it (cached lookups are
not sent again). Population came from the Wikidata entity pages of the items linked from the OSM nodes (the
checker's usual path; the query service was not needed). Log: `data/gate1/check/fill-reserve.log` (not
committed). Result: 33 of 33 rows decided by the code, none `unknown`, nothing settled by hand.
- **What breaks (1):** Kórnik (r06): no station within 2.0 km (the answer itself says the station is about 5 km
  out).
- **What is unfit (3):** Kościan and Oborniki (r03): their pools are tagged `leisure=sports_centre` with
  `sport=swimming`, not `leisure=water_park` (the tag decides, as for Dąbrowa Górnicza in q03); Grodzisk
  Wielkopolski (r06): no object named after Helena Ziemann within 3.0 km, and the palace-like buildings there are
  tagged `historic=yes` (a "pałacyk") or `historic=manor` (a museum), neither in the frozen reading.
- **Close calls that stand:** Gniezno (r03) fits only through outdoor summer pools tagged `leisure=water_park`
  (likely closed in December; the reading has no season); Buk (r06) fits through an unnamed `historic=castle`
  node 2.9 km from the centre, while the palace the answer names is tagged `historic=building`. Both are in the
  sensitivity check.
- **Same-name places:** 12 rows had several OSM places of the name (Łazy 27, Poręba 10, Leszno 8, Piła 7, Buk 5,
  Jarocin 4 in both r03 and r06, Września 3; Nowy Targ, Piechowice, Skoczów and Kalety 2 each). In every one the checker's
  pick is the town the answer describes, and every other candidate is a village elsewhere in Poland that does
  worse against the limits; each row's note says so.
- **Every train limit holds by travel time:** every listed town but Kórnik has a station with calls in range,
  and its fastest journey is inside the limit with at least 13 minutes to spare (the closest: Szklarska Poręba,
  166.5 min against r02's 180; then Wisła 102.5 against 120 and Wągrowiec 72.4 against 90). The
  journey planner spot-check done for the main rows was not repeated for these 33 rows.
- Lookups for the notes on Kościan, Oborniki, Gniezno, Grodzisk Wielkopolski and Buk: one Overpass query
  (2026-11-30) listing the swimming places, palaces and manors within 3.0 km; descriptive only, no cell changed.

### Scores after the reserve round (2026-11-30)

`score.py score --answers-dir <scratch copy of the four answers files>` on the check sheet as of `ccce104`
(224 rows, none `unknown`, no duplicates). The independent re-check of rows (1 in 5 plus every broken or unfit
row, METHOD section 6) has not run yet, so these numbers are provisional until it does.

| ChatGPT app (rival B) | Questions | Towns listed | Break a limit | Unfit | Rule |
|---|---|---|---|---|---|
| 12 main questions | 12 | 69 | 2 (2.9%) | 9 (13.0%) | between |
| 6 reserve questions | 6 (r04 lists no towns) | 33 | 1 (3.0%) | 3 (9.1%) | (not judged alone) |
| **pooled, 18 questions** | 18 | **102** | **3 (2.9%)** | **12 (11.8%)** | **stop** |

- **Rival B pooled: stop.** The pooled rule says go only if 15% or more break a limit (16 of 102) or 20% or more
  are unfit (21 of 102); 3 and 12 are far below both.
- **Rival A** (`maps_loop`): **stop** (18 towns, 0 break a limit, 1 unfit, 5.6%), unchanged.
- **Combined decision: STOP** (B stop -> STOP, whatever A says): normal users of the better chat app do not get a
  list that breaks their limits often enough for the pre-registered "go". `score.py` prints the same:
  `DECISION: STOP`.
- Per reserve question: r01 4 towns, all fit and keep every limit; r02 3, all fit; r03 7, 2 unfit; r04 no towns;
  r05 10, all fit and keep every limit (region, population, no car, train time); r06 9, 1 breaks, 1 unfit.
- Cost: unchanged, the chat apps cost nothing per call; rival A $2.2675 over its 2 finished questions
  (`score.py cost`).

**Sensitivity check (not pre-registered; reported only, it changes no rule and no verdict).** The rows that sit
near a line or depend on a tag reading, flipped one at a time and together, through `score.score` on copies of
the sheet (ChatGPT app, broken / unfit towns):

| Flip | 12 main (69) | Pooled 18 (102) | Rival B pooled | Decision |
|---|---|---|---|---|
| none (as checked) | 2 / 9: between | 3 / 12 (2.9% / 11.8%) | stop | STOP |
| Ruda Śląska passes "no car" (q03, 2.02 km against 2.0 km) | 1 / 9 | 2 / 12 | stop | STOP |
| Jelenia Góra fits (q04, its boundary reaches the park) | 2 / 8 | 3 / 11 | stop | STOP |
| Dąbrowa Górnicza fits (q03, its aquapark is tagged `sports_centre`) | 2 / 8 | 3 / 11 | stop | STOP |
| Kościan fits (r03, its pool is tagged `sports_centre`) | 2 / 9 | 3 / 11 | stop | STOP |
| Oborniki fits (r03, its pool is tagged `sports_centre`) | 2 / 9 | 3 / 11 | stop | STOP |
| Grodzisk Wielkopolski fits (r06, its "pałacyk" counted as a palace) | 2 / 9 | 3 / 11 | stop | STOP |
| Gniezno unfit (r03, its only water park is outdoor summer pools) | 2 / 9 | 3 / 13 | stop | STOP |
| Buk unfit (r06, the 2.9 km unnamed node not counted) | 2 / 9 | 3 / 13 | stop | STOP |
| all six toward fit / pass together | 1 / 7 | 2 / 7 (2.0% / 6.9%) | stop | STOP |
| both toward unfit together | 2 / 9 | 3 / 14 (2.9% / 13.7%) | stop | STOP |

No flip changes a verdict or the decision. Rival A stays stop in every row (with Jelenia Góra fitting it has
0 / 0). For a pooled go, 13 more of the 102 towns would have to break a limit, or 9 more be unfit.

### Deviations

Every departure from the pre-registration is listed here and in `RESULTS.md`, with the reason.

| # | Date (UTC) | Deviation | Why | Effect on the result |
|---|---|---|---|---|
| D1 | 2026-11-29 17:17:50 | **Test A ended early: 2 of its 5 questions finished** (q01, q04). q07 stopped after round 1; q09 and q11 were not run | the Google project's own monthly spend cap (PLN 20) refused q07 round 2 with HTTP 429. The pre-registered response to a cap is to stop: no retry, no higher cap | rival A's shares rest on 18 towns from 2 questions (start cities Kraków and Wrocław), not about 45 from 5; they are rougher than planned. No question was swapped for another. q07's round-1 list is checked separately in `check-sheet-unfinished.csv` and counted for neither `maps` nor `maps_loop` (an unfinished conversation has no final list, and `run.py` writes the `maps` entry only when the conversation ends) |
| D2 | 2026-11-29 | The Google cap fired while the ledger stood at **$3.1433**, below the script's own $4.50 stop | not known. PLN 20 is about US$5. Either Google bills more than the ledger books (at list price the ledger counts the first 5,000 grounded queries of the month as free; with none free it would be $7.1753), or the connectivity calls made before the ledger existed count too, or Google stops ahead of its cap | the ledger's US$ figures may be lower than Google's bill; the token counts come from the API and are not affected. Not verified against the billing console |
| D3 | 2026-11-29 18:52 | **Gemini app test stopped at 7 of 12 questions** (q01-q07 done) | right after the q07 answer the app showed "Limit reached. Resets 10:25 PM" (a usage limit on the free account). Pre-registered response: stop, no workaround, no other account, no retry. q08-q12 are to be typed after the reset, still in fresh temporary chats | q08-q12 were typed on **2026-11-30, 13:42-13:47 CET** (about 19 hours after q07), by a later fixer, with the same procedure (fresh page load, 'Turn on temporary chat', mode Auto, the exact text, one answer, no follow-up); no limit appeared. The app may have changed between the two sessions; nothing visible changed (same mode picker, same free plan, web search with source chips on every answer). No question swapped for another |
| D4 | 2026-11-29 | **ChatGPT temporary chat opened with the URL `https://chatgpt.com/?temporary-chat=true`** instead of clicking the Temporary toggle; a one-time 'Meet temporary chat' dialog appeared once and was dismissed with Continue. The first typed attempt was lost to that dialog and a stray character, so the page was reloaded and q01 was typed again before anything was sent (nothing was sent twice) | same effect as the toggle; the app says a temporary chat may still use memory and custom instructions | possible personalisation of answers; not verifiable |
| D5 | 2026-11-29 | **ChatGPT app test was paused at 8 of 12 questions** (q01-q08 done), then finished by a second fixer on 2026-11-29 ~19:05-19:35 CET (q09-q12, same procedure, fresh temporary chat each, all four searched the web, thinking 26-42 s, no limit) | the fixer's context limit, not an app limit; q09-q12 are to be run next in fresh temporary chats | none known yet |
| D6 | 2026-11-30 | **Wikidata read through its search API and entity pages, not its query service** (METHOD: "Wikidata through its query service"): the q02 World Heritage items (8 rows, both apps) and the item for Lubań (q05), whose OSM node has no `wikidata` link | the query service refused the World Heritage query with HTTP 429 on 2026-11-29 and again on 2026-11-30, also after its 1000 s waits | none found: the same properties (P1435 = Q9259, P757, P625, P1082) and the same 3.0 km reading; every q02 town has an item 0.2-1.8 km from its centre, so an item the search might have missed could not change a cell. Lubań's item is a manual lookup of an undecided row, as METHOD allows, with its source in the row |

### Spend

| After | Ledger total (list price) | If no grounded query were free |
|---|---|---|
| trial calls (2026-11-29) | $0.5862 | $1.3002 |
| test A (2026-11-29, stopped by the Google cap) | $3.1433 (test A alone: $2.5571 over 8 calls, one of them the refused call at $0) | $7.1753 |
