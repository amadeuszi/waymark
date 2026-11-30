# Gate 1 results: do AI assistants already keep your limits?

> **Provisional.** An independent re-check of the check sheet is still running
> ([section 11](#11-independent-re-check)). Until it reports, every score below is provisional.

Written on 2026-11-30, after the run. The pre-registration ([`README.md`](README.md), [`METHOD.md`](METHOD.md),
[`BASELINES.md`](BASELINES.md)) was frozen at commit `f52ec6e`; the dated log is [`RUN-LOG.md`](RUN-LOG.md).
Every number here is computed from files in this folder: the check sheet as of `ccce104`, the answers files, and
`score.py`. The command for each number is in [section 12](#12-how-to-reproduce).

## Summary

**The question.** A traveller asks an AI assistant for towns that fit, and gives hard limits: "I have no car",
"within 2 hours by train", "direct trains only", a region, a population cap. Do the towns it suggests keep those
limits?

**The answer, for this test: mostly yes.** The better of two consumer chat apps (the ChatGPT web app) listed
102 towns over 18 questions: 3 broke a limit and 12 lacked the thing asked for. A Gemini API agent with Google
Maps and Google Search that checks its own list listed 18 towns on the 2 questions it finished: none broke a
limit and 1 was unfit. Against thresholds fixed before any answer was seen, both rivals say **stop**, so the
pre-registered decision is **STOP**: on this evidence, ordinary assistants do not leave a gap in keeping a
traveller's limits that a product could be built on.

| Rival | System | Questions | Towns listed | Break a limit | Unfit | Verdict |
|---|---|---|---|---|---|---|
| B | ChatGPT web app (the better of two chat apps) | 18 (12 + 6 reserve) | 102 | 3 of 102 (2.9%) | 12 of 102 (11.8%) | stop |
| A | `maps_loop`: Gemini API, Google Maps and Search, up to 2 self-checks | 2 of 5 finished | 18 | 0 of 18 (0.0%) | 1 of 18 (5.6%) | stop |
| | | | | | | **STOP** |

Read with care:

- **All checks were done by agents and code, none by a person.** Where the sheet or the log says "settled by
  hand", it means an agent looked a source up itself instead of through the check code; no person decided a row.
- **Rival A rests on 2 of its 5 questions** (the provider's spend cap stopped the run). It cannot change the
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
[section 12](#12-how-to-reproduce) shows no change to those files (nor to `run.py` or `train_time.py`) since
`f52ec6e`. The code enforced it too: `run.py` asks real questions only with `--confirm-preregistered`, on a clean
tree, at a commit that is on a remote branch, and it writes that commit into every API answers file.

**Written after answers were seen:** the town checker `check_towns.py` and its tests, the check sheet, the run
log, and this file. The checker reads only frozen fields; why that is still a threat is in
[section 10](#10-threats-to-validity).
