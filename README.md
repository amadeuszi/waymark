<div align="center">

# Waymark

**A trip plan that stays alive.**

Say what you want to do and your limits. An agent builds the plan, keeps it current while you travel,
and speaks up first when something changes.

[![Status: gate 1 done, eval built](https://img.shields.io/badge/status-gate%201%20done%20%C2%B7%20eval%20built-1f6feb)](#roadmap)
[![Code: MIT](https://img.shields.io/badge/code-MIT-2ea44f)](LICENSE)
[![Guides: Wikivoyage CC BY-SA 4.0](https://img.shields.io/badge/guides-Wikivoyage%20CC%20BY--SA%204.0-0063bf)](https://www.wikivoyage.org/)
[![Maps: OpenStreetMap ODbL](https://img.shields.io/badge/maps-OpenStreetMap%20ODbL-2e7d32)](https://www.openstreetmap.org/copyright)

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
- **Speak up first.** Rain on your bike day? It proposes a new plan before you ask, and waits for your yes.

## What gate 1 found

Waymark's first pitch was "a plain chatbot guesses, Waymark checks". Gate 1 tested it first, with no app code.
The questions, the check rules and the decision rule were pushed before any system was asked, and every suggested
town was checked against the rail timetable, OpenStreetMap and Wikidata. The assistants mostly kept the limits, so
the pre-registered decision is **STOP**: on this evidence, there is little room for a product to win on keeping
limits alone. The assistants' weak spot is fit, not limits: 11.8% of ChatGPT's towns were unfit, and the 95%
intervals on that share reach 19.6% and 22.1% (neither pre-registered), close to the 20% go line. Waymark now
leads with what one chat answer can't do: a plan that lives through the trip, and an agent that speaks up first.
Code-checked limits stay, as a quiet guarantee.

| System | Break a limit | Unfit |
|---|---|---|
| ChatGPT app, 18 questions | 3 of 102 (2.9%) | 12 of 102 (11.8%) |
| Gemini + Maps agent, 2 of 5 questions | 0 of 18 (0.0%) | 1 of 18 (5.6%) |

ChatGPT is the web app, the better of two chat apps. The agent is the Gemini API with Google Maps and Search and
up to 2 self-checks; it finished 2 of 5 questions (the run hit its spend cap). Shares are of the towns listed;
"unfit" means the town lacks the thing asked for (a castle, a lake). One snapshot, one answer per question. Code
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
    C -->|passes| P["Proposed plan"] --> Y["You approve"] --> S["Your plan,<br/>day by day"]
```

- **A real agent loop:** think, call a tool, read the result, decide the next step. It stops when the plan passes
  every limit, or at a step or cost cap. Every step is traced.
- **Tools:** `train_time` (gate 1's checker, on the open rail timetable), `guide_search` (hybrid search over
  Wikivoyage, every claim linked to its sentence), maps, weather, and `plan_read` / `plan_write`.
- **Hard limits in code:** "within 2 h by train", "no car" and a region are checked against the timetable and
  OpenStreetMap, never by a model's opinion. The agent proposes; a plan changes only when you approve.
- **Measured, not assumed:** a single-pass version runs on the same eval. Proposed rules: the loop stays only if
  it beats it beyond the noise at no more than 3× the cost, and the model is picked by quality per dollar.
- **On your phone:** a web app you add to the home screen first, then the app stores.

## Evaluation

The eval came before the app. One harness scores any system (a plain model, a model with tools, the Waymark
agent) on the same questions and checks: limits broken, unfit towns, fitting towns found, pass^k, "nothing fits"
on trap questions, valid citations, cost and time ([all metrics](evals/harness/README.md#reading-the-results)).
Plan checks, re-plan scenarios and an LLM judge come next. The design and its reasons:
[`docs/eval/DESIGN.md`](docs/eval/DESIGN.md). How the numbers are kept honest:

- **Pre-registered.** Questions, check rules and the decision rule are pushed before the run they decide. A mistake
  found later is reported as a dated deviation, never fixed silently.
- **Held out.** [Dataset v1](evals/data/v1/DATA-CARD.md) has 18 public dev questions (gate 1's) and 15 held-out
  questions kept out of the repo. Only their SHA-256 hash is public, so the file cannot change quietly.
- **Code graders.** Limits and fit are graded in code on the timetable, OpenStreetMap and Wikidata, not by a model.
- **Intervals.** 95% intervals on shares and means: a cluster bootstrap over questions, Wilson for per-question
  shares (and when nothing varies); time per answer has none. Each share shows the questions behind it. A change
  counts only if its paired interval excludes zero and the gap beats an A/A run.
- **Traces.** OpenTelemetry spans with the GenAI conventions, and a `gen_ai.evaluation.result` event per verdict.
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

- [x] **Gate 1.** Do assistants already keep travel limits? STOP: the pitch changed ([results](evals/gate1/RESULTS.md)).
- [x] **Eval v1.** Dev and held-out sets, a harness that scores any system with intervals, traces, a replay in CI.
- [ ] **Model sweep.** Cheap models, 3 runs each, picked by quality per dollar under a rule pushed before the run.
- [ ] **First agent.** A loop with the `train_time` tool, a plain front and back end, measured against a single pass.
- [ ] **The held-out run.** Waymark against gate 1's rivals, 3 runs each, with the rule pushed before the run.
- [ ] **The living plan.** The phone web app: a day-by-day plan you change by chat, a live URL, a public eval page.
- [ ] **The proactive agent.** A morning weather check that proposes a change; re-plan scenarios in the eval.
- [ ] **A calibrated judge** for plan usefulness, trusted only once it agrees with hand labels.
- [ ] **Later:** voice, the app stores, bike routes, more countries.

## Development

```bash
python3 -m unittest                   # every test: Python 3.14, standard library, no network, no keys
git config core.hooksPath .githooks   # the secret check before each commit
cp .env.example .env                  # keys for paid runs only: started by hand, under a dollar cap
```

## Data and licences

Code: [MIT](LICENSE). Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors,
[ODbL](https://opendatacommons.org/licenses/odbl/). Facts: [Wikidata](https://www.wikidata.org/),
[CC0](https://creativecommons.org/publicdomain/zero/1.0/). Rail timetable: the Polish GTFS by Mikołaj Kuranowski,
from PKP PLK and Koleje Mazowieckie data ([attribution and terms](evals/data/v1/DATA-CARD.md#sources-and-licences)).
Guides (planned): [Wikivoyage](https://www.wikivoyage.org/), © Wikivoyage contributors,
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The replay folder keeps only the facts CI needs.
