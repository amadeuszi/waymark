# Replay facts

What the CI replay check needs to grade gate 1's recorded answers with no network and no keys
([DESIGN.md 2.7](../../docs/eval/DESIGN.md#27-continuous-integration)).

| Path | Holds |
|---|---|
| `facts/overpass/*.json` | the OpenStreetMap (Overpass) and Wikidata answers the grades read, as gate 1 stored them, named by the hash of the query; businesses' contact tags are dropped |
| `facts/stations-qNN.csv` | gate 1's station table per start station (Saturday 5 December 2026, leaving 07:00 to 10:00), cut to the stations within 6 km of a place an answer named |
| `expected-summary.json` | the summary each of the four replayed systems must give, run id aside |

The check, as CI runs it:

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

A changed number fails the check. A pull request that changes a grader, the dataset or the
recorded answers rebuilds this folder and says why the numbers moved:

```bash
WAYMARK_DATA_DIR=<the main checkout's data/> python3 -m evals.harness.replay_facts
```

**Not graded yet.** Gate 1 was still checking the Gemini web app's towns when this folder was
built, and the World Heritage lookup of question q02 was never stored. Those towns are `graded:
false` (12 of the Gemini app's 86, and ChatGPT's 4 on q02): left out of the shares, counted in
`towns.ungraded`. Rebuild once gate 1's check sheet is complete.

**Sources and licences.** OpenStreetMap data © OpenStreetMap contributors, under the
[ODbL](https://opendatacommons.org/licenses/odbl/). Wikidata under
[CC0](https://creativecommons.org/publicdomain/zero/1.0/). Station tables computed from the public
Polish rail timetable feed (GTFS).
