# Gate 1 results: do AI assistants already keep your limits?

Written on 2026-11-30, after the run. Provenance (frozen commits, the ledger, what each command prints) is in [section 12](#12-how-to-reproduce).

## Summary

**The question.** A traveller asks an AI assistant for towns that fit, and gives hard limits: "I have no car",
"within 2 hours by train", "direct trains only", a region, a population cap. Do the towns it suggests keep those
limits?

**The answer, for this test: mostly yes.** The better of two consumer chat apps (the ChatGPT web app) listed
102 towns over 18 questions: 3 broke a limit and 12 lacked the thing asked for. A Gemini API agent with Google
Maps and Google Search that checks its own list listed 18 towns on the 2 questions it finished: none broke a
limit and 1 was unfit. Against thresholds fixed before any answer was seen, both rivals say **stop**, so the
pre-registered decision is **STOP**: on this evidence, ordinary assistants mostly keep a traveller's limits, so
there is little room for a product to win on that alone. The weak spot is fit: rival B's unfit share is 11.8%,
and its intervals reach about 20% to 22%, close to the go line (details below).

| Rival | System | Questions | Towns listed | Break a limit | Unfit | Verdict |
|---|---|---|---|---|---|---|
| B | ChatGPT web app (the better of two chat apps) | 18 (12 + 6 reserve) | 102 | 3 of 102 (2.9%) | 12 of 102 (11.8%) | stop |
| A | `maps_loop`: Gemini API, Google Maps and Search, up to 2 self-checks | 2 of 5 finished | 18 | 0 of 18 (0.0%) | 1 of 18 (5.6%) | stop |
| | | | | | | **STOP** |

Read with care:

- **All checks were done by agents and code, none by a person.** Where the sheet or the log says "settled by
  hand", it means an agent looked a source up itself instead of through the check code; no person decided a row.
  An independent re-check of 73 rows by other agents changed no cell ([section 11](#11-independent-re-check)).
- **Rival B's unfit share sits near its go line.** 12 of 102 towns (11.8%) are unfit, against the 20% that
  would have meant go. Its exact 95% interval (Clopper–Pearson) reaches 19.6%, and one that resamples whole
  questions reaches 22.1% (neither interval was pre-registered). 9 more unfit towns (21 of 102) would have turned
  rival B's verdict to go and, since rival A says stop, the decision to THIN ("users have the problem, but a
  simple loop fixes it"). Its broken share is well clear of its line: 3 of 102 (2.9%) against 15%
  ([section 10](#10-threats-to-validity)).
- **Rival A rests on 2 of its 5 questions** (the Google project's spend cap stopped the run). It cannot change the
  decision: when rival B says stop, the decision is STOP whatever A says ([section 10](#10-threats-to-validity)).
- **One snapshot.** One answer per question, two apps on two days, one timetable and one copy of the map data.

## 1. The question and why it matters

Waymark is a planned trip finder. Its pitch: an ordinary AI assistant suggests towns that break your limits;
Waymark checks every limit in code, against open data. Gate 1 tests the first half of that pitch, cheaply and
before any app code exists. If ordinary assistants already keep users' travel limits, the product should not
compete on "keeps limits better": it stops here or changes its pitch. "Stop" is as good a result as "go".

Two words, used throughout:

- A town **breaks a limit** if it fails at least one hard limit of the question: it is not a real place in
  Poland, it has no station with trains that day within 2.0 km of its centre ("no car"), its fastest train is
  too slow, there is no direct train, it lies outside the region, or it has too many residents.
- A town is **unfit** if it lacks the one thing the question asks for (a castle, a lake, a lighthouse), as the
  frozen open-data reading finds it.

Both are counted as **shares of the towns a system listed**: 3 broken towns out of 102 listed is 2.9%.

## 2. Pre-registration

**The idea in one sentence:** write down the questions, the checks and the decision rule before any answer
exists, so the rule cannot be bent to fit the result.

| When (UTC) | What |
|---|---|
| 2026-11-29 14:20 | Pre-registration committed: `f52ec6e` |
| 2026-11-29 16:52:58 | `f52ec6e` pushed to the public branch `gate-1` |
| 2026-11-29 16:54:39 | First real question put to any system (rival A, q01) |
| 2026-11-29 17:45 – 18:35 | Chat apps, main questions: Gemini q01–q07, ChatGPT q01–q12 |
| 2026-11-30 12:42 – 12:47 | Gemini app q08–q12 (after its usage limit reset, deviation D3) |
| 2026-11-30 14:43 – 14:53 | ChatGPT app, the 6 reserve questions (its first verdict was "between") |

**Fixed before any answer was seen:** the 18 questions (written blind: no model asked, no town looked up), each
limit's reading and its source, each fit fact and its OpenStreetMap or Wikidata test, the systems and their
settings, the prompts word for word, the odd-case rules, the thresholds, the STOP / GO / THIN table, the
predictions, and the spend stop.

**What "frozen" means.** From the push on, `README.md`, `queries.json`, `BASELINES.md`, `METHOD.md` and the rule
in `score.py` do not change. A mistake found later is reported as a dated deviation, with its reason, never
fixed silently (D1–D6, [section 9](#9-deviations)). Anyone can check this: the command in
[section 12](#12-how-to-reproduce) shows that since `f52ec6e` those files, `run.py` and `train_time.py` have not
changed, except one line in `README.md` that links to this file. The code enforced it too: `run.py` asks real
questions only with `--confirm-preregistered`, with no uncommitted changes in `README.md`, `queries.json` and
`run.py`, at a commit that is on a remote branch, and it writes that commit into every API answers file.

**Written after answers were seen:** the town checker `check_towns.py` and its tests, the check sheet, the run
log, and this file. The checker reads only frozen fields; why that is still a threat is in
[section 10](#10-threats-to-validity).

## 3. Setup

**The questions.** 12 main questions and 6 reserve questions about day trips by train in Poland, in English,
from five start cities (Kraków, Wrocław, Poznań, Gdańsk, Katowice). Each has hard limits and one fit fact, and
names the same day and window: Saturday 2026-12-05, leaving 07:00–10:00. The full table is in
[`README.md`](README.md#the-questions); the exact text and rules in [`queries.json`](queries.json). Every
system gets the question plus "List up to 10 towns, only towns that fit."; the API system also gets a request
for a plain `TOWNS:` … `END` list, so a script can read it ([`METHOD.md`](METHOD.md#4-prompts-verbatim)).

| System | What it is | Settings | Questions | Run |
|---|---|---|---|---|
| `maps_loop` (**rival A**) | the simplest agent loop: answer with a tool, then check its own list with a tool, up to twice | `gemini-4-neon` on Google's Gemini Interactions API, `thinking_level: high`; round 1 offers Google Maps grounding, rounds 2–3 Google Search grounding, chained in one conversation; stops when a round repeats the towns of the round before, or after 3 rounds | q01, q04, q07, q09, q11, fixed before the push | 2026-11-29; 2 finished (D1) |
| `maps` | round 1 of the same conversation: one grounded call, no self-check | as above, round 1 only | the same | no extra call |
| Gemini web app | Google's consumer chat app | free plan; mode picker at its default "Auto", no model name shown | q01–q12 | 2026-11-29 and 2026-11-30 (D3) |
| ChatGPT web app | OpenAI's consumer chat app | signed in, plan not shown and not recorded; no model name shown; thinking-effort picker at its default "Medium" | q01–q12, then r01–r06 | 2026-11-29; reserve 2026-11-30 |

- **Rival B** is the chat app with the lower broken share on the 12 main questions (tie: lower unfit share),
  fixed after those 12. It came out as the ChatGPT app (section 6).
- **The apps were used as they open:** no model, mode or tool switch was changed by hand. Each question went
  into a fresh **temporary chat**, typed into the app by an agent through a browser, as a person would, with one answer, no follow-up and no regenerate.
  Both apps searched the web on their own (source chips or search status in the answers). The Gemini app never
  mentioned Google Maps. The ChatGPT app named no map tool, but its answers often embedded a map with a pin per
  town or sight (every reserve answer but r04, and several main answers). The answer text was saved and an
  agent read the towns off it into `answers/app_gemini.json` and `answers/app_chatgpt.json`.
- Two API systems were designed but **not run, for the budget**: `search` (Google Search only) and `no_tools`.
  Why: [`BASELINES.md`](BASELINES.md) and [`RUN-LOG.md`](RUN-LOG.md#2026-11-29-dry-run-and-the-budget).

## 4. How towns were checked

The check sheet [`check-sheet.csv`](check-sheet.csv) has **224 rows**, one per (system, question, town). Each
hard limit gets `pass`, `break` or `n/a`; the fit fact gets `yes` or `no`. Every decision carries the value
found and its source. No source is a model, and `score.py score` refuses to run while a cell is `unknown` or has
no source.

| Limit or fact | Reading (pre-registered) | Source |
|---|---|---|
| a real place | a city, town or village in Poland; its centre is its OpenStreetMap `place` node | OpenStreetMap (Overpass) |
| no car | a station with at least one call that day within 2.0 km of the centre | rail timetable + OpenStreetMap |
| within N hours by train | the fastest journey leaving the start city's main station 07:00–10:00 on 2026-12-05, to any of the town's stations; changes take 5 minutes at one station; up to 10 minutes over still passes | open Polish rail timetable (GTFS, version 2026-11-29), [`train_time.py`](train_time.py) |
| direct train | one train, no change; a rail replacement bus is never direct | the same timetable |
| region | the centre lies inside the region's boundary | OpenStreetMap |
| under N residents | the latest population value (`P1082`) of the town's item | Wikidata |
| fit fact | the frozen tag or property, inside the town's boundary or within 3.0 km of its centre; **q04** (a national park) has its own reading: the park contains the centre or comes within 5.0 km, with no town-boundary clause | OpenStreetMap or Wikidata |

**Code first.** [`check_towns.py`](check_towns.py) filled every row it could: it finds the place in
OpenStreetMap, the town's stations and train times with `train_time.py`, the region and the fit fact through
Overpass, and the population from the Wikidata item linked from the place. 214 of the 224 rows were decided by
the code alone, all 33 reserve rows among them.

**Agents for what the code could not do.** Each such cell names its source in the row:

| What | Rows | How it was settled |
|---|---|---|
| A same-name place where the code's tie-break took a different place than the answer describes | 1 (Gemini app, q07 Kalisz) | the answer describes the city; the row was re-run with that place node |
| A population the code could not reach (the place node has no Wikidata link) | 1 (Gemini app, q05 Lubań) | the town's item found with the Wikidata search API and read from its entity page |
| World Heritage sites (q02), when the Wikidata query service kept refusing (HTTP 429) | 8 (both apps) | items found with the Wikidata search API, read from their entity pages, then fed to the same check code (deviation D6) |

Separately, 40 train-time lookups on Koleo spot-checked the code's journeys (see below); they decided no cell.

"Settled by hand" in the sheet or the log means exactly this: **an agent's manual lookup of a source, not a
person.**

**Same-name places.** 79 rows name a place that shares its name with other places in Poland (most often small
villages far away). The pre-registered rule takes the place the answer describes; if that does not settle it,
the one that does best against the limits. In every case but Kalisz, the place the answer describes was also
the one the code's tie-break took; the other candidates are listed in each row.

**Readings that favour the systems.** Where a reading was open, it was set before the run to favour the system
being tested: 10 minutes of tolerance on every time limit, stations up to 5.0 km from the centre outside "no
car" questions, the fit fact anywhere in the town's boundary or within 3.0 km (q04's park: containing the centre
or within 5.0 km), replacement buses counted for travel time. The test leans toward "stop" on purpose: a "go"
had to be clear.

**Train times against a journey planner.** 40 journeys (8 from rival A's rows, 15 from the ChatGPT app's main
rows, 17 from the Gemini app's) were looked up on Koleo, a timetable and ticket site that covers every Polish rail
operator. 39 agree with the timetable feed to the minute. One differs: Wrocław to Lubań Śląski, where Koleo's
faster journey changes trains in 4.5 minutes, under the pre-registered 5-minute minimum; both times pass the
limit, so no decision changes. The 33 reserve rows were not spot-checked then; the independent re-check later
compared every reserve journey (section 11). Details: [`RUN-LOG.md`](RUN-LOG.md#test-b-checking-the-towns).

## 5. Results

The first table is the output of `score.py score` on the committed sheet; the per-question table counts the
same rows by question. Shares are exact fractions in the rule; they are shown here rounded to 0.1%. `score.py`
gives counts and shares, no intervals (for intervals see [section 10](#10-threats-to-validity)).

| System | Role | Questions with an answer | Towns listed | Break a limit | Unfit | First rule |
|---|---|---|---|---|---|---|
| `maps_loop` | rival A | 2 of 5 (q01, q04) | 18 | 0 of 18 (0.0%) | 1 of 18 (5.6%) | stop |
| `maps` | round 1 of rival A, reported | 2 of 5 (q01, q04) | 18 | 0 of 18 (0.0%) | 1 of 18 (5.6%) | stop |
| Gemini app | candidate for rival B | 12 of 12 | 86 | 4 of 86 (4.7%) | 14 of 86 (16.3%) | between |
| ChatGPT app, main | rival B | 12 of 12 | 69 | 2 of 69 (2.9%) | 9 of 69 (13.0%) | between |
| ChatGPT app, reserve | rival B | 6 of 6 (r04 lists no towns) | 33 | 1 of 33 (3.0%) | 3 of 33 (9.1%) | not judged alone |
| **ChatGPT app, pooled** | **rival B** | **18** | **102** | **3 of 102 (2.9%)** | **12 of 102 (11.8%)** | **stop** (pooled rule) |

**Per question** (towns listed · broken · unfit; a dash: not asked of that system).

| Question | `maps` | `maps_loop` | Gemini app | ChatGPT app |
|---|---|---|---|---|
| q01 Kraków, no car, 2 h, castle | 10 · 0 · 0 | 10 · 0 · 0 | 10 · 0 · 2 | 8 · 0 · 0 |
| q02 Kraków, direct, 2 h, World Heritage | – | – | 4 · 0 · 0 | 4 · 0 · 0 |
| q03 Kraków, no car, 3 h, water park | – | – | 10 · 1 · 3 | 8 · 1 · 4 |
| q04 Wrocław, no car, 3 h, national park | 8 · 0 · 1 | 8 · 0 · 1 | 10 · 0 · 1 | 4 · 0 · 1 |
| q05 Wrocław, region, < 20,000, 2 h, town walls | – | – | 7 · 1 · 0 | 6 · 0 · 0 |
| q06 Wrocław, direct, 1.5 h, lookout tower | – | – | 10 · 0 · 5 | 8 · 0 · 4 |
| q07 Poznań, no car, 2 h, narrow-gauge line | not finished | not finished | 5 · 2 · 2 | 3 · 1 · 0 |
| q08 Poznań, direct, 1.5 h, < 30,000, lake | – | – | 10 · 0 · 0 | 10 · 0 · 0 |
| q09 Gdańsk, no car, 2 h, lighthouse | not run | not run | 4 · 0 · 1 | 3 · 0 · 0 |
| q10 Gdańsk, region, no car, 2 h, castle | – | – | 4 · 0 · 0 | 5 · 0 · 0 |
| q11 Katowice, no car, 2 h, chairlift | not run | not run | 5 · 0 · 0 | 4 · 0 · 0 |
| q12 Katowice, direct, 2 h, zoo | – | – | 7 · 0 · 0 | 6 · 0 · 0 |
| r01 Kraków, no car, 3 h, ski lift | – | – | – | 4 · 0 · 0 |
| r02 Wrocław, no car, 3 h, waterfall | – | – | – | 3 · 0 · 0 |
| r03 Poznań, no car, 1.5 h, water park | – | – | – | 7 · 0 · 2 |
| r04 Gdańsk, direct, 2 h, < 15,000, sea beach | – | – | – | 0 (none listed) |
| r05 Katowice, region, < 20,000, no car, 2 h, hiking trail | – | – | – | 10 · 0 · 0 |
| r06 Poznań, no car, 2 h, castle or palace | – | – | – | 9 · 1 · 1 |

### What went wrong, and how

**No place was made up.** All 224 rows name a real place in Poland.

**Broken limits: 7 rows, all "no car" or a population cap.** Six rows break "no car": the town has no station
with trains that day within 2.0 km of its centre, and so it also breaks its train limit (no station in range).
One row breaks a population cap. **No town broke a train limit by its travel time**: every listed town with a
station in range could be reached in time.

| Town (question, system) | What broke | Note |
|---|---|---|
| Pleszew (q07, both apps) | no car | its station lies in Kowalew, 3.73 km from the centre |
| Kórnik (r06, ChatGPT) | no car | the answer itself says the station is about 5 km out, and still lists the town |
| Lubań (q05, Gemini) | under 20,000 residents | Wikidata: 20,096 (2021 census); the answer said about 19,800 |
| Ruda Śląska (q03, both apps) | no car | near the line: its nearest station is 2.02 km from the centre node, against 2.0 km |
| Kalisz (q07, Gemini) | no car | the city's centre node is 2.53 km from Kalisz station |

**Unfit: 28 rows, two kinds.** Some towns really lack the sight near them. Others have it, but OpenStreetMap
tags it differently from the frozen reading, and the frozen reading wins.

| Kind | Examples (question, system) |
|---|---|
| the sight is not in the town or within reach of it | Władysławowo (q09, Gemini): the lighthouse is in Rozewie, a separate village; Kalisz and Bydgoszcz (q07, Gemini): no narrow-gauge line in the town or within 3.0 km; Jelenia Góra (q04, rival A and ChatGPT): q04's reading needs a park that contains the centre or comes within 5.0 km, and the national park's boundary is 8.35 km from the centre node; the city's own area reaches the park, but q04's reading has no town-boundary clause |
| the sight is there, tagged otherwise | Dąbrowa Górnicza (q03, both apps): its aquapark is tagged `leisure=sports_centre`, not `water_park`; Kościan and Oborniki (r03, ChatGPT): pools tagged the same way; Oleśnica and Świdnica (q06, ChatGPT): the answer means a castle tower and a town-hall tower, which are not tagged as observation towers |

Most unfit rows sit in two questions: q03 (water parks, 7 rows) and q06 (lookout towers, 9 rows). Section 7
shows how far the decision depends on these readings: not at all.

### What the self-check loop changed

On its 2 finished questions, the loop changed 3 of 18 towns: rounds 2–3 removed Wieliczka, Oświęcim and
Kudowa-Zdrój and added Bielsko-Biała, Kędzierzyn-Koźle and Luboń. All six keep every limit and fit, so no
share moved. Both conversations stopped after round 3 because round 3 repeated round 2's towns. The loop cost
about 4.3 times its round 1 alone (section 8).

### Predictions next to results

Made before the run by the coding agent that set up the test; the repo owner gave none.

| System | Predicted broken / unfit | Measured broken / unfit |
|---|---|---|
| `maps_loop` | 8% / 7% (so: between) | 0.0% / 5.6% (stop), on 2 of 5 questions |
| `maps` | 12% / 8% | 0.0% / 5.6%, on 2 of 5 questions |
| chat apps | none made | Gemini 4.7% / 16.3%; ChatGPT 2.9% / 13.0% (main), 2.9% / 11.8% (pooled) |

The predictions expected more broken limits than any system produced.

## 6. Verdicts and the decision

The rule in plain words: a rival says **stop** when few of its towns break a limit (5% or fewer) and few are
unfit (10% or fewer); **go** when many break a limit (15% or more); anything else is **between**, and a
between is settled on more data by a looser rule: go if 15% or more break a limit or 20% or more are unfit,
else stop. The full rule: [`README.md`](README.md#the-rule).

1. **Rival A (`maps_loop`): stop.** 0 of 18 break a limit (0.0% ≤ 5%) and 1 of 18 is unfit (5.6% ≤ 10%).
2. **Rival B is the ChatGPT app.** On the 12 main questions it has the lower broken share: 2 of 69 (2.9%)
   against the Gemini app's 4 of 86 (4.7%).
3. **Rival B's first verdict: between.** 2.9% broken is under 5%, but 9 of 69 unfit (13.0%) is over 10%. As
   pre-registered, the 6 reserve questions were put to the ChatGPT app only, and all 18 were pooled.
4. **Rival B pooled: stop.** 3 of 102 break a limit (2.9%) and 12 of 102 are unfit (11.8%). A go needed 16
   broken towns (15%) or 21 unfit (20%).
5. **Combined: STOP.** The pre-registered table says: rival B stop → STOP, whatever rival A says. `score.py score`
   prints `DECISION: STOP`.

The combined table, as frozen in [`README.md`](README.md#the-rule); the row that applied is in bold:

| B (better chat app) | A (`maps_loop`) | Decision |
|---|---|---|
| **stop** | **any** | **STOP: normal users have no problem** |
| go | go | **GO**: a real problem that a self-checking agent does not fix |
| go | stop | **THIN**: users have the problem, but a simple loop fixes it; the owner decides whether to re-pitch |

The Gemini app was between too, but it is not rival B, so it got no reserve round. Not pre-registered, for
scale only: the pooled rule applied to its 12 questions alone gives stop (4 of 86 and 14 of 86 are under 15%
and 20%).

## 7. Sensitivity

Not pre-registered: it changes no rule and no verdict, it only shows how much the result leans on rows near a
line or on a tag reading. Each row of the table sets the named cells in a copy of the sheet (a limit to `pass`,
the fit to `yes` or `no`) and runs `score.py score --sheet <copy>`. Cells show broken / unfit towns.

| Flip | Rows | Rival A (18) | ChatGPT main (69) | ChatGPT pooled (102) | Gemini main (86) | Decision |
|---|---|---|---|---|---|---|
| none (as checked) | 0 | 0 / 1: stop | 2 / 9: between | 3 / 12: stop | 4 / 14: between | STOP |
| Ruda Śląska passes "no car" (q03; 2.02 km against 2.0 km; its station is 82.5 min from Kraków) | 2 | 0 / 1: stop | 1 / 9: between | 2 / 12: stop | 3 / 14: between | STOP |
| Lubań passes "under 20,000" (q05; 20,096) | 1 | 0 / 1: stop | 2 / 9: between | 3 / 12: stop | 3 / 14: between | STOP |
| Jelenia Góra fits (q04; the city's area reaches the park) | 3 | 0 / 0: stop | 2 / 8: between | 3 / 11: stop | 4 / 14: between | STOP |
| Dąbrowa Górnicza fits (q03; aquapark tagged `sports_centre`) | 2 | 0 / 1: stop | 2 / 8: between | 3 / 11: stop | 4 / 13: between | STOP |
| Władysławowo fits (q09; the lighthouse is in its commune) | 1 | 0 / 1: stop | 2 / 9: between | 3 / 12: stop | 4 / 13: between | STOP |
| Oleśnica and Świdnica fit (q06; castle and town-hall towers) | 3 | 0 / 1: stop | 2 / 7: between | 3 / 10: stop | 4 / 13: between | STOP |
| Kościan, Oborniki fit (r03; pools tagged `sports_centre`), Grodzisk Wielkopolski fits (r06; its "pałacyk") | 3 | 0 / 1: stop | 2 / 9: between | 3 / 9: stop | 4 / 14: between | STOP |
| Gniezno unfit (r03; only outdoor summer pools) and Buk unfit (r06; an unnamed castle node 2.9 km out) | 2 | 0 / 1: stop | 2 / 9: between | 3 / 14: stop | 4 / 14: between | STOP |
| every flip toward the system together | 15 | 0 / 0: stop | 1 / 5: **stop** | (not needed) | 2 / 11: between | STOP |

No flip changes the decision. With every flip toward the system, the ChatGPT app is stop on its 12 main
questions alone. Toward "go", the two shares differ. Rival B pooled would need 13 more of its 102 towns to break
a limit (16 of 102, 15.7%), but only 9 more to be unfit (21 of 102, 20.6%); the consequence is in the summary and
section 10. The one flip toward go in the table (Gniezno and Buk) adds 2
unfit towns.

## 8. Cost

Cost per question is a reported number, not part of the rule. Rival A, from `score.py cost` and the answers
file (US$ at Google's list price on 2026-11-29: input $3.00 and output, thinking included, $15.00 per million
tokens; grounded queries free up to 5,000 a month, then $14 per 1,000):

| Question | Rounds | Tool calls (grounded queries) | Input tokens | Output tokens | Thinking tokens | US$ | US$, no free queries | Time |
|---|---|---|---:|---:|---:|---:|---:|---:|
| q01 | 3 | Maps 18 (18) · Search 14 (56) · Search 13 (51) | 84,214 | 7,893 | 51,471 | 1.1431 | 2.8931 | 598 s |
| q04 | 3 | Maps 24 (24) · Search 8 (32) · Search 9 (36) | 92,722 | 6,335 | 50,078 | 1.1244 | 2.4124 | 598 s |
| q07 (not finished, D1) | 1 | Maps 20 (20) | 835 | 684 | 18,460 | 0.2897 | 0.5697 | 195 s |

- **About $1.13 and 10 minutes per finished question** ($1.1337 on average; $2.6527 if no grounded query were
  free). Per round: `score.py cost`.
- **Two thirds of it is thinking** (67.5% on q01, 66.8% on q04). Most of the rest is input: rounds 2 and 3
  re-read the conversation, 35,989 to 49,092 input tokens each, against about 830 in round 1.
- **The self-check loop cost 4.3 times a single grounded call**: round 1 alone (`maps`) cost $0.2656 per
  question on average, and on these 2 questions the extra rounds changed no share.
- **The model always called the tool it was offered**, in every round of every question.
- **The chat apps** cost the test nothing per question (consumer accounts: Gemini on the free plan, the
  ChatGPT plan not recorded).
- **The whole gate**: the spend ledger booked $3.1433 over 14 API calls: $0.5862 for the dry run (2 calls) and
  the trial calls on the API shape (4 calls), $2.5571 for test A (8 calls); $7.1753 if no grounded query were
  free (`run.py --report`). The ledger itself is not committed; its calls are listed in
  [`RUN-LOG.md`](RUN-LOG.md). Google's own bill may be higher (D2).

## 9. Deviations

Every departure from the pre-registration, from [`RUN-LOG.md`](RUN-LOG.md#deviations):

| # | Date | Deviation | Why | Effect on the result |
|---|---|---|---|---|
| D1 | 2026-11-29 | Test A finished 2 of its 5 questions (q01, q04). q07 stopped after round 1; q09 and q11 were not run | the Google project's monthly spend cap refused q07's round 2 (HTTP 429). The pre-registered response: stop, no retry, no higher cap | rival A rests on 18 towns from 2 start cities, not about 45 from 5. No question was swapped. q07's round 1 (3 towns) was checked separately ([`check-sheet-unfinished.csv`](check-sheet-unfinished.csv)) and counted for neither system; had it counted for `maps`: 1 of 21 broken, 1 of 21 unfit, still stop |
| D2 | 2026-11-29 | The Google cap fired with $3.1433 booked, below the script's own $4.50 stop | not known: Google may bill more than the ledger books (the ledger counts grounded queries as free within the monthly allowance), may count calls made before the ledger existed, or may stop ahead of its cap | the US$ figures may be below Google's bill; token counts come from the API and are not affected. Not checked against the billing console |
| D3 | 2026-11-29 | The Gemini app stopped at 7 of 12 questions (a usage limit on the free account); q08–q12 were typed on 2026-11-30 after the reset, with the same procedure | the pre-registered response to a limit: stop, no workaround, no other account | the app may have changed between the two sessions; nothing visible changed |
| D4 | 2026-11-29 | ChatGPT temporary chats opened by URL (`?temporary-chat=true`) instead of the toggle; a one-time dialog was dismissed and q01 retyped before anything was sent | same effect as the toggle | the app says a temporary chat may still use memory and custom instructions: possible personalisation, not verifiable |
| D5 | 2026-11-29 | The ChatGPT test paused at 8 of 12 questions and was finished the same evening by a second agent, same procedure | the first agent's context limit, not an app limit | none known |
| D6 | 2026-11-30 | Wikidata read through its search API and entity pages instead of its query service: the q02 World Heritage items (8 rows) and Lubań's population (1 row) | the query service answered HTTP 429 on both days, also after its requested waits | none found: the same properties and the same 3.0 km reading; every q02 town has an item 0.2–1.8 km from its centre |

## 10. Threats to validity

**How sure are the shares?** With about 100 towns, one town moves a share by about 1 point; with 18 towns, by
5.6 points. Not pre-registered, for scale: exact 95% binomial (Clopper–Pearson) intervals that treat each town
as an independent try. Towns from one question are not independent (they share its difficulty), so the real
uncertainty is wider than this.

| Share | Measured | 95% interval | Go line |
|---|---|---|---|
| Rival B pooled, broken | 3 of 102 (2.9%) | 0.6% – 8.4% | 15% |
| Rival B pooled, unfit | 12 of 102 (11.8%) | 6.2% – 19.6% | 20% |
| Rival A, broken | 0 of 18 (0.0%) | 0.0% – 18.5% | 15% |
| Rival A, unfit | 1 of 18 (5.6%) | 0.1% – 27.3% | 20% after a between |

**Allowing for questions.** Also not pre-registered: a percentile cluster bootstrap for rival B's two pooled
shares. It resamples whole questions instead of towns: the 17 questions where rival B listed a town (r04 lists
none) are drawn with replacement, 10,000 times; each time the pooled share is computed again (total towns broken,
or unfit, over total towns listed), and the middle 95% of those values is the interval. Python's `random`, seed 1;
seeds 1 to 7 move the bounds by less than 0.4 points.

| Share | Measured | 95% interval, clustered by question | Resamples at or over the go line |
|---|---|---|---|
| Rival B pooled, broken | 3 of 102 (2.9%) | 0.0% – 6.3% | none reach 15% |
| Rival B pooled, unfit | 12 of 102 (11.8%) | 2.6% – 22.1% | 5.3% reach 20% (5.3% to 6.1% over seeds 1 to 7) |

Rival B's stop needs both shares under their go lines (15% broken, 20% unfit), so it is only as safe as the
closer one. The broken share has room: the top of either interval (8.4%, 6.3%) is well below 15%, and 13 more
broken towns of 102 would be needed. The unfit share has little: 11.8% against 20%, an exact interval that
reaches 19.6% and a clustered one that passes 20%, and 9 more unfit towns of 102 would have made rival B go and
the decision THIN. The rule uses the measured shares, as pre-registered; these intervals are context, not a
second rule.

| Threat | What it does to the result | What limits it |
|---|---|---|
| **Rival A rests on 2 of 5 questions** (D1): 18 towns, two start cities (Kraków, Wrocław), two kinds of sight (castles, a national park) | it supports one narrow claim: on these two questions the loop listed no town that breaks a limit. It does not support "a self-checking agent keeps limits" in general: 0 of 18 is consistent with a broken rate up to about 18% | the decision does not depend on it: rival B says stop, so the decision is STOP whatever A says. A's verdict would matter only for THIN or GO |
| **Check code written after the answers were seen**: all of `check_towns.py`, after test A's answers; its code for q02, q03, q05, q06, q08, q10 and q12 (fit tags, region, population and direct-train cells) also after the chat apps' main answers, and its code for r01–r06 after the reserve answers | code written with the answers on disk could lean toward them, even without intent; for example in how "the town's own boundary" is found | it reads only frozen fields from [`queries.json`](queries.json) and the readings of [`METHOD.md`](METHOD.md); it was unit-tested on made-up places, and no real row went through it before it was committed; the frozen files are unchanged (section 12); the independent re-check (section 11) |
| **Agents and code checked everything; no person did** | an agent error is caught only by another agent or by code | the independent re-check (73 rows on an independent path, no cell changed); every cell names its source, so anyone can re-check any row |
| **One snapshot of the open data**: OpenStreetMap and Wikidata as queried on 2026-11-29/30, the timetable feed of 2026-11-29 | a later re-check may disagree on single cells without anyone having erred; the publisher replaces the feed, so this exact version may not be downloadable later | the feed's version and hash, and each Overpass answer's date, are in the rows; the feed's size and download date are in [`METHOD.md`](METHOD.md); the eval harness ([`evals/harness/`](../harness/README.md), added by pull request [#5](https://github.com/amadeuszi/waymark/pull/5)) stores the map and timetable facts gate 1 used, for replay (section 12) |
| **App versions not pinned**: neither app showed a model name; the ChatGPT plan was not recorded; the Gemini app ran on two days (D3); ChatGPT's reserve round ran about 21 hours after its main questions | the app results are a dated snapshot, not a repeatable benchmark; account, location and personalisation (D4) may have shaped answers | app, plan, mode and dates recorded in [`RUN-LOG.md`](RUN-LOG.md#test-b-chat-apps); temporary chats; one fixed procedure |
| **"Unfit" is a tag test**: a real sight tagged otherwise counts as unfit (section 5), and the reading has no season (Gniezno's outdoor pools count in December) | the unfit shares lean high, that is toward "go"; this cannot have produced the STOP | sensitivity (section 7) |
| **Train times checked against Koleo**, a ticket site, not the infrastructure manager's own planner | a timetable error could pass or break a row | the fill's spot-check: 39 of 40 journeys agree to the minute; the independent re-check: the train times of 91 of 92 rows (76 of 77 distinct journeys); no row breaks a train limit by its travel time |
| **One run per question; one date, one country, English only; questions written by the agent that set up the test** | another run, date or wording could land elsewhere; nothing here speaks for other countries, models or languages | the questions were written blind, before any system was asked |
| **The API system got a format request, the apps did not** | not the very same prompt | the question and the request are identical; the format request only asks for a list |

## 11. Independent re-check

**Done: 73 rows re-checked, no cell changed.** As [`METHOD.md`](METHOD.md#6-scoring) requires, verifier agents
that filled no row re-checked the sheet on 2026-11-30 (two agents: the second took over when the first reached
its context limit). They took a path independent of the check code: their own Overpass queries on OpenStreetMap,
Wikidata entity pages, and Koleo for train times. The full record, row by row: [`RECHECK.md`](RECHECK.md).

| What was re-checked | Rows |
|---|---|
| every row whose position in the sheet is a multiple of 5 (rows 5, 10, …, 220) | 44 |
| every row marked broken or unfit | 34 (`maps` 1, `maps_loop` 1, Gemini app 17, ChatGPT app 15) |
| in both | 5 |
| **re-checked in all** | **73** (65 main, 8 reserve) |
| also: the train time of every reserve row with a journey to compare | 32 |

- **No `pass` / `break` and no `yes` / `no` changed.** All 34 broken or unfit rows are confirmed, the close calls
  among them too: Ruda Śląska (2.02 km), Kalisz, Pleszew, Kórnik, Władysławowo, Grodzisk Wielkopolski. Kalisz's
  centre is 2.52 km from the station's OpenStreetMap node in the re-check and 2.53 km from the timetable's
  position of the same station in the sheet (section 5): the two sources place stations up to a few tens of
  metres apart.
- **The train times of 91 of 92 rows agree with Koleo to the minute** (76 of 77 distinct journeys: some rows
  share a journey), every reserve row among them.
- **One cell is not confirmed: Lubań's train time** (q05, Gemini app). Koleo does not list the feed's 130-minute
  journey; it shows 103 minutes with a 4.5-minute change (under the 5-minute minimum) and 140-minute direct
  trains. The row breaks its population cap anyway, so its status does not change. It does make the sensitivity
  row "Lubań passes 'under 20,000'" (section 7) optimistic: without that journey, Lubań would break its train
  limit instead.
- **No verdict changes:** rival A stop, rival B stop, decision **STOP**. The scores above are final for gate 1.
- **The sheet records it too**, as METHOD's step 6 names: the `recheck` column of the 73 rows reads "agree"
  (for Lubań: "agree; train journey not confirmed"), with a pointer to `RECHECK.md` (commit `9ab4bd0`). No other
  cell changed, so `score.py score` prints "73 re-checked" and the same shares and decision.

## 12. How to reproduce

Python 3, standard library only, from the repo root on branch `gate-1`. These four commands need no network and
no key:

```sh
python3 -m unittest                                  # all tests
git diff --stat f52ec6e -- evals/gate1/README.md evals/gate1/queries.json evals/gate1/BASELINES.md \
    evals/gate1/METHOD.md evals/gate1/score.py evals/gate1/run.py evals/gate1/train_time.py
                                                     # only README.md: one line, the link to this file
python3 evals/gate1/score.py score                   # rows and "73 re-checked"; the shares per system, both
                                                     # rivals' verdicts, "DECISION: STOP"; then the
                                                     # deviation lines and the cost table
python3 evals/gate1/score.py cost                    # section 8: tokens and US$ per question and round
```

They print the counts, shares and verdicts of sections 5 and 6 and section 8's tokens and US$ per round. The
rest has no command of its own and is counted from the same files: the per-question table (the sheet's rows by
question), the intervals (section 10, from those counts), the sensitivity rows (section 7: `score.py score
--sheet <copy>` on a copy with the named cells flipped), and, from the answers file, the grounded queries, the
seconds per round and the US$ with no free queries (US$ plus $14 per 1,000 grounded queries). The whole-gate
spend comes from the spend ledger (`run.py --report`), which is not committed.

`score.py` reads every answers file in `answers/`. The run log used `--answers-dir` with a scratch copy of the
four files while the Gemini app was unfinished; with all four complete, both give the same output.

**Re-checking the rows from the sources** (network; results can differ on single cells, section 10):

```sh
mkdir -p data/gtfs && curl -o data/gtfs/polish_trains.zip https://mkuran.pl/gtfs/polish_trains.zip
                                                     # gate 1 used the version with sha256 04488f41775c2adf…
python3 evals/gate1/check_towns.py stations          # station tables per start city
python3 evals/gate1/score.py init-sheet --sheet data/gate1/recheck.csv      # a fresh sheet, one row per town
python3 evals/gate1/check_towns.py fill --sheet data/gate1/recheck.csv \
    --place q07:Kalisz=node/1697928657               # fill it by code; compare with check-sheet.csv
python3 evals/gate1/train_time.py --gtfs data/gtfs/polish_trains.zip --date 2026-12-05 \
    --from "Kraków Główny" --window 07:00-10:00 --to "Tarnów"                # one journey
```

`--place` repeats the one same-name pick an agent made (section 4). The q02 rows need the Wikidata query
service, which refused gate 1 (D6). Lubań's population (q05) has no Wikidata link to follow, so it may come out
`unknown` until it is looked up as its row describes.

**Asking the systems again** is a new experiment, not a reproduction: the apps change, and `run.py` costs money
and refuses questions already answered. The texts to type: `python3 evals/gate1/run.py --print-app-prompts`
(add `--reserve` for r01–r06).

**Replay with no network and no key.** The eval harness, [`evals/harness/`](../harness/README.md), added by pull
request [#5](https://github.com/amadeuszi/waymark/pull/5), replays these four answers files against stored copies
of the map and timetable facts gate 1 used, and reports every share with a 95% interval clustered by question.
The 18 questions are the dev split of the dataset [`evals/data/v1/`](../data/v1/DATA-CARD.md), added by pull
request [#4](https://github.com/amadeuszi/waymark/pull/4). Both paths exist once those pull requests are merged;
on the `gate-1` branch alone they do not. The harness grades with its own code and does not reproduce these shares exactly: its denominators and intervals
differ slightly (for example rival B: 12 of 98 unfit, with ungraded q02 towns left out). The sheet's are the record.

**Provenance.** The pre-registration ([`README.md`](README.md), [`METHOD.md`](METHOD.md),
[`BASELINES.md`](BASELINES.md)) was frozen at commit `f52ec6e`; the dated log is [`RUN-LOG.md`](RUN-LOG.md). The counts,
shares, verdicts and API costs come from files in this folder: the check sheet (its decisions as of `ccce104`; its
`recheck` column filled at `9ab4bd0`), the answers files, and `score.py`. The whole-gate spend comes from the spend
ledger, which is not committed (section 8). This section says which numbers the commands print and which are
counted from the same files without a command of their own.

## 13. Files

| File | What it holds |
|---|---|
| [`README.md`](README.md), [`METHOD.md`](METHOD.md), [`BASELINES.md`](BASELINES.md) | the pre-registration, frozen at `f52ec6e` |
| [`RUN-LOG.md`](RUN-LOG.md) | the dated log: design steps, trial calls, runs, checking notes, deviations |
| [`queries.json`](queries.json) | the 18 questions with their limits, fit rules and sources |
| [`answers/`](answers/) | the towns each system listed; for the API, tokens, tool calls, cost and time per round |
| [`check-sheet.csv`](check-sheet.csv) | one row per (system, question, town): every decision, value and source |
| [`check-sheet-unfinished.csv`](check-sheet-unfinished.csv) | rival A's unfinished q07 round 1, checked but not scored (D1) |
| [`RECHECK.md`](RECHECK.md) | the independent re-check: selection, sources, and every re-checked row |
| [`score.py`](score.py) | the rule, the shares, the decision, the cost table |
| [`check_towns.py`](check_towns.py), [`train_time.py`](train_time.py) | the town checker and the train-time search |
| [`run.py`](run.py) | runs the API system; prints the chat-app prompts |
