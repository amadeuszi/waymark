<div align="center">

# Waymark

**A trip plan that stays alive.**

Say what you want to do and your limits. An agent builds the plan, keeps it current while you travel,
and speaks up first when something changes.

[![Status: gate 1 done, eval built](https://img.shields.io/badge/status-gate%201%20done%20%C2%B7%20eval%20built-1f6feb)](#roadmap)
[![Code: MIT](https://img.shields.io/badge/code-MIT-2ea44f)](LICENSE)
[![Guides: Wikivoyage CC BY-SA 4.0](https://img.shields.io/badge/guides-Wikivoyage%20CC%20BY--SA%204.0-0063bf)](https://www.wikivoyage.org/)
[![Maps: OpenStreetMap ODbL](https://img.shields.io/badge/maps-OpenStreetMap%20ODbL-7ebc6f)](https://www.openstreetmap.org/copyright)

</div>

> [!NOTE]
> **Where it stands.** The first test, [gate 1](#what-gate-1-found), is done, and the [eval](#evaluation) runs
> offline and in CI. The app is not built yet: the plan and the agent below are the design.

## The idea

A trip lasts days, and it keeps changing. Waymark is a trip agent on your phone that keeps the plan with you,
from the first idea to the train home. You type what you want to do, and your limits:

> *Castles and bike paths, quiet, within 2 hours of Kraków by train, no car, 2 days.*

Waymark will:

- **Build a day-by-day plan** that keeps every limit, with a source behind each stop.
- **Keep it alive.** Scroll it during the trip. Change it by talking to the agent: "swap the days", "slower".
- **Speak up first.** Rain on your bike day? It proposes a new plan before you ask. Nothing changes without
  your yes.

A sketch of the planned app (placeholders, not real results):

```text
2 days · castles + bike paths
from Kraków · ≤ 2 h by train · no car

Day 1 · Town A
  train 1 h 35 · station in town
  castle [1] · old town walk [2]

Day 2 · Town A
  bike loop 38 km (OSM)
  train back to Kraków

── Day 2, 07:00 ─────────────────
Rain in Town A from 10:00.
Swap the bike loop for the
castle museum [3]?
       [ Swap ]    [ Keep plan ]
```

## What gate 1 found

Waymark's first pitch was "a plain chatbot guesses, Waymark checks". Gate 1 tested it first, with no app code.
The questions, the check rules and the decision rule were pushed before any system was asked, and every suggested
town was checked against the rail timetable, OpenStreetMap and Wikidata. The assistants mostly kept the limits, so
the pre-registered decision is **STOP**: on this evidence, "more correct than ChatGPT" is not a product. The margin
on fit is narrow: ChatGPT's 11.8% unfit has a 95% interval that reaches 19.6%, near the 20% go line. Waymark now
leads with what a single answer is not, a plan that lives through the trip and an agent that acts first.
Code-checked limits stay, as a quiet guarantee.

| System | Towns listed | Break a limit | Unfit |
|---|---|---|---|
| ChatGPT web app (the better of two chat apps), 18 questions | 102 | 3 of 102 (2.9%) | 12 of 102 (11.8%) |
| Gemini API agent with Google Maps and Search, 2 of 5 questions finished | 18 | 0 of 18 (0.0%) | 1 of 18 (5.6%) |

"Unfit" means the town lacks the thing asked for (a castle, a lake). One snapshot, one run per question. Code
alone decided 214 of the 224 check rows, agents settled the other 10, and an independent re-check of 73 rows
changed no cell. Method, every row and the caveats: [`evals/gate1/RESULTS.md`](evals/gate1/RESULTS.md).

## How it will work

```mermaid
flowchart TD
    R["You: what to do,<br/>and your limits"] --> A
    E["You: change my plan"] --> A
    M["Each morning:<br/>weather check"] --> A
    A["Agent loop<br/>think · call a tool · read"] <--> T["Tools: train times,<br/>guides, maps, weather"]
    A --> C["Check every limit<br/>in code"]
    C -->|fails| A
    C -->|passes| P["Proposed plan"]
    P --> Y["You approve"]
    Y --> S["Your plan,<br/>day by day"]
```

- **A real agent loop:** think, call a tool, read the result, decide the next step. It stops when the plan passes
  every limit, or at a step cap or a cost cap. Every step is traced.
- **Tools:** `train_time` (gate 1's checker, on the open rail timetable), `guide_search` (hybrid search over
  Wikivoyage, every claim linked to its sentence), maps, weather, and `plan_read` / `plan_write`.
- **Hard limits in code:** "within 2 h by train", "no car", a region. Checked against the timetable and
  OpenStreetMap, never by a model's opinion.
- **You stay in charge:** the agent proposes; a plan changes only when you approve.
- **Measured, not assumed:** a single-pass version runs on the same eval. Proposed rules: the loop stays only if
  it beats it beyond the noise at no more than 3× the cost, and the model is picked by quality per dollar. The
  model sits behind one interface, so it can be swapped.
- **On your phone:** a web app you add to the home screen first, then the app stores.

## Evaluation

The eval came before the app. One harness scores any system (a plain model, a model with tools, the Waymark
agent) on the same questions with the same checks, and reports quality, cost and time, with a 95% interval
on each share and mean. The design and its reasons: [`docs/eval/DESIGN.md`](docs/eval/DESIGN.md).

| Metric | Means |
|---|---|
| Limits broken | of the towns suggested, the share that break a hard limit |
| Unfit | of the towns suggested, the share without the thing asked for |
| Fitting towns found | towns per answer that keep every limit and fit (broken % alone can be gamed) |
| Pass^k | the share of questions where all k repeated runs keep every limit |
| "Nothing fits" said | on trap questions, the system says so instead of inventing towns |
| Citations valid | of the claims made, the share citing an allowed source |
| Cost, time, rounds | US$ and seconds per answer, model calls and tool calls |

Coming next: plan checks, re-plan scenarios ("it rains": does the new plan still keep every limit?), and plan
usefulness by an LLM judge, trusted only once it agrees with hand labels.

How the numbers are kept honest:

- **Pre-registered.** Questions, check rules and the decision rule are pushed before the run they decide. A mistake
  found later is reported as a dated deviation, never fixed silently.
- **Held out.** [Dataset v1](evals/data/v1/DATA-CARD.md) has 18 public dev questions (gate 1's) and 15 held-out
  questions kept out of the repo. Only their SHA-256 hash is public, so the file cannot change quietly.
- **Code graders first.** Limits and fit are checked against the open rail timetable, OpenStreetMap and
  Wikidata. A model never grades a hard limit.
- **Intervals.** 95% intervals on shares and means: a cluster bootstrap over questions, Wilson for per-question
  shares (and when nothing varies); time per answer has none. Each share shows the questions behind it. A change
  counts only if its paired interval excludes zero and the gap beats an A/A run.
- **Traces.** Every run writes OpenTelemetry spans with the GenAI conventions, and one
  `gen_ai.evaluation.result` event per verdict, so a trace viewer shows each grade next to the calls.
- **CI, at no cost.** Every pull request runs the unit tests, validates the dev split and replays gate 1's
  recorded answers against stored map and timetable facts, with no keys and no network. A changed number fails.

Reproduce the published numbers (Python 3.14, standard library only, from the repo root):

```bash
python3 evals/gate1/score.py score     # prints gate 1's table and "DECISION: STOP"

R=$(mktemp -d)                         # the replay eval, offline, as CI runs it
for s in maps maps_loop app_chatgpt app_gemini; do
  python3 -m evals.harness run --system replay:gate1/$s --split dev --results-dir "$R"
done
for d in "$R"/*/; do
  python3 -m evals.harness grade "$d" --offline --facts evals/replay/facts --results-dir "$R"
done
python3 -m evals.harness report --results-dir "$R" --expect evals/replay/expected-summary.json
```

The last line starts with `replay check: the summaries match`. The replay grades with its own code and cannot
grade q02 yet, so ChatGPT reads 3 of 98 graded towns there, not 3 of 102. Scores of record:
[`evals/results/`](evals/results/README.md). How to plug in a system: [`evals/harness/`](evals/harness/README.md).

## Roadmap

- [x] **Gate 1: do assistants already keep travel limits?** A pre-registered test of the first pitch. Result:
  STOP, so the pitch changed ([results](evals/gate1/RESULTS.md)).
- [x] **Eval v1.** A dev set and a private held-out set, a harness that scores any system with intervals,
  OpenTelemetry traces, and a replay check in CI.
- [ ] **Model sweep.** Cheap models through the harness, 3 runs each; the pick rule is pushed before the run, and
  the model is chosen by quality per dollar.
- [ ] **First agent.** A simple loop with the `train_time` tool, a plain front end and back end, measured against
  its own single-pass version.
- [ ] **The held-out run.** Waymark against gate 1's rivals, 3 runs each, with the rule pushed before the run.
- [ ] **The living plan.** The phone web app: the agent builds a day-by-day plan, you change it by chat and
  approve each change, guide text with sources, a public eval page, a live URL.
- [ ] **The proactive agent.** A morning weather check for active trips, a proposed change, approve or decline,
  and re-plan scenarios in the eval.
- [ ] **A calibrated judge** for plan usefulness, trusted only once it agrees with hand labels.
- [ ] **Later:** voice, the app stores, bike routes, more countries.

## Development

```bash
cp .env.example .env                  # API keys, for paid runs only; .env is never committed
git config core.hooksPath .githooks   # turns on the secret check before each commit
python3 -m unittest                   # all tests: Python 3.14, standard library, no network, no keys
```

All changes go through pull requests, and CI runs on each one with no secrets. Paid eval runs are started by
hand, under a dollar cap in code and a spend cap at the provider.

## Data and licences

- **Code:** [MIT](LICENSE).
- **Map data:** [OpenStreetMap](https://www.openstreetmap.org/copyright), © OpenStreetMap contributors,
  [ODbL](https://opendatacommons.org/licenses/odbl/).
- **Facts:** [Wikidata](https://www.wikidata.org/), [CC0](https://creativecommons.org/publicdomain/zero/1.0/).
- **Rail timetable:** the Polish train timetable in GTFS by Mikołaj Kuranowski, from PKP PLK and Koleje
  Mazowieckie data, under the operators' public-sector data terms. Attribution in the
  [data card](evals/data/v1/DATA-CARD.md#sources-and-licences).
- **Travel guides** (planned): [Wikivoyage](https://www.wikivoyage.org/), © Wikivoyage contributors,
  [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

The timetable, the full map-data cache and the guide dump are not stored in this repo. The replay folder keeps
only what the CI check needs: the OpenStreetMap and Wikidata answers gate 1 used, and station tables cut from the
timetable.
