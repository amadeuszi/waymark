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

Waymark's first pitch was "a plain chatbot guesses, Waymark checks". Gate 1 tested that before any app code: the
questions, the checks and the decision rule were pushed before any system was asked, and every suggested town was
checked by code against the rail timetable, OpenStreetMap and Wikidata. The assistants mostly kept the limits, so
the pre-registered decision is **STOP**: "more correct than ChatGPT" is not a product. Waymark now leads with what
a single answer is not, a plan that lives through the trip and an agent that acts first. Code-checked limits stay,
as a quiet guarantee.

| System | Towns listed | Break a limit | Unfit |
|---|---|---|---|
| ChatGPT web app, 18 questions | 102 | 3 of 102 (2.9%) | 12 of 102 (11.8%) |
| Gemini API with Google Maps and Search, 2 of 5 questions finished | 18 | 0 of 18 (0.0%) | 1 of 18 (5.6%) |

"Unfit" means the town lacks the thing asked for (a castle, a lake). One snapshot, one run per question; agents
and code checked every town, and an independent re-check of 73 rows changed no cell. Method, every row and the
caveats: [`evals/gate1/RESULTS.md`](evals/gate1/RESULTS.md).

## How it will work

```mermaid
flowchart TD
    R["You: what to do,<br/>and your limits"] --> A
    E["You: change my plan"] --> A
    M["Each morning:<br/>weather check"] --> A
    A["Agent loop<br/>think · call a tool · read"] <--> T["Tools: train times,<br/>guides, maps, weather"]
    A --> C{"Every limit<br/>checked by code"}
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
- **Measured, not assumed:** a single-pass version runs on the same eval, and the loop stays only if it beats it
  beyond the noise, at no more than 3× the cost. The eval picks the model by quality per dollar; it sits behind
  one interface, so it can be swapped.
- **On your phone:** a web app you add to the home screen first, then the app stores.

## Roadmap

- [ ] **Eval set and harness.** Activity queries over Poland with a graded answer key and a held-out half, plus a
  script that scores any system. No app code yet.
- [ ] **Smoke test.** Run plain models through the same eval: is there a real gap to close? If not, rethink.
- [ ] **Repo setup.** Fast CI, protected `main`, pull requests only.
- [ ] **Data.** Wikivoyage dump and train stations into one SQLite file.
- [ ] **Find and Ask for Poland.** Ranked, cited towns, and cited answers to questions.
- [ ] **The decisive test.** Plain models vs Waymark on the held-out queries, with a go / no-go rule set in advance.
- [ ] **Bike routes** from OpenStreetMap: length, surface and nearest station, computed by code.
- [ ] **Plan agent and checker**, then evals for the plans.
- [ ] **Web page** with a map and citation pop-ups.
- [ ] **Scale** to every Wikivoyage guide, then **deploy** with a public eval page.

## Development

```bash
cp .env.example .env                  # your API keys go here; .env is never committed
git config core.hooksPath .githooks   # turns on the secret check before each commit
```

All changes go through pull requests. The plan for CI: pull request checks run on recorded model responses and need
no API keys; the paid eval runs only when a maintainer approves it.

## Data and licences

- **Code:** [MIT](LICENSE).
- **Travel guides:** [Wikivoyage](https://www.wikivoyage.org/), © Wikivoyage contributors,
  [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- **Map data:** [OpenStreetMap](https://www.openstreetmap.org/copyright), © OpenStreetMap contributors,
  [ODbL](https://opendatacommons.org/licenses/odbl/).

The Wikivoyage dump, the map extracts and the search index are not stored in this repo: scripts download and
rebuild them.
