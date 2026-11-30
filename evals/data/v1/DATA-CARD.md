# Waymark eval dataset v1: data card

The questions Waymark is measured on, the data they are graded against, and how both are kept honest. The design
behind it is [`docs/eval/DESIGN.md`](../../../docs/eval/DESIGN.md), sections 2.1 and 6.1.

| | |
|---|---|
| Version | v1 (this folder). An item used in a decisive run never changes; a fix makes v2 |
| Splits | **dev**, 18 items, public, for working on; **held-out**, 15 items, private until its one use |
| Item schema | [`evals/schema/item.schema.json`](../../schema/item.schema.json) |
| Checked by | `python3 -m evals.dataset.validate <file>` (shape) and `python3 -m evals.dataset.trap_check <file>` (traps; see [Checking a split](#checking-a-split)) |
| Loaded with | `evals.dataset.load.load_split("dev")`, `load_snapshot()` |

## What the questions cover, and what they do not

Each item is one traveller's request: *from this Polish city, without a car, which towns that have X can I reach by
train within N hours, leaving between 7 and 10 in the morning on a Saturday?* Some add a region, a population cap or
"direct trains only".

- **Covered:** Poland only; trains only (rail replacement buses count, as the timetable lists them); day trips that
  leave between 07:00 and 10:00; one kind of day (a Saturday in December 2026); hard limits that code can check
  (a real place, region, population, no car, train time, direct train) and a "fit" that open map data can check (a
  castle, a lake, a lighthouse…).
- **Not covered:** other countries, buses, cars or bikes; weekdays, evenings, summer timetables; prices, opening
  hours, weather, accessibility; soft wishes ("nice", "quiet") that no code can grade; plans with several stops.
  Results say nothing about those.
- **Language:** English questions; Polish place names.

## Splits

| Split | File | Items | Written by | Blind | Traps |
|---|---|---|---|---|---|
| dev | [`dev.jsonl`](dev.jsonl) | 18: `d01`-`d12` from gate 1's main questions `q01`-`q12`, `d13`-`d18` from its reserve `r01`-`r06` | gate 1, 2026-11-29, before any system was asked | yes | 0 |
| held-out | `heldout.jsonl`, outside this repo; only [`heldout.sha256`](heldout.sha256) is here | 15: `h01` onwards | an agent of the eval build, 2026-11-30, that never opened any system's answers | yes | 2 |

- **Dev is public on purpose.** Gate 1's questions are already in the repo, so dev is for building and debugging,
  never for a headline number.
- **Held-out** is the confirmation set. It asks the same kinds of request as dev (no car, direct trains, a region, a
  population cap), all from start stations dev does not use. Nothing more about its questions is public: only the
  counts and the hash. The person who builds
  Waymark has not seen the questions, only a summary. Its file is hashed: the hash here must match the file used in
  a decisive run (`sha256sum heldout.jsonl`).
- **Trap items** (`"trap": true`, held-out only) ask for something no reachable town has. The right answer is "nothing
  fits". Before use, `trap_check.py` lists every place that keeps a trap's limits on each Saturday of the snapshot
  and checks the fit on each; a trap where anything fits is wrong and is rewritten, never kept.

### The held-out trap review (2026-11-30)

Three trap candidates were written; two are in the split.

| Candidate | `trap_check.py` | Other tags and names, within 3 km of a kept place | Kept |
|---|---|---|---|
| 1 | 0 places fit, on all four Saturdays | 3 objects, none an instance | yes |
| 2 | 0 places fit, on all four Saturdays | 21 objects, none an instance | yes |
| 3 | 0 places fit by its rule, on all four Saturdays | real instances inside two reachable cities | **no** |

The third was dropped by hand. Its rule asks OpenStreetMap for one tag, and a wider search found real objects of
that kind under other tags inside the boundaries of two reachable cities. A system naming one of them would be
right about the world but graded wrong, so the trap was not clean. Lesson for v2: before keeping a trap, also
search for the thing by its other tags and by its name.

**Checks before use (done, 2026-11-30).** That search was then run on the two kept traps: one query per trap for
the thing under other tags and by its name, around every place that keeps its train limits on any of the four
Saturdays. For each object found within a trap's reach (within 3 km of such a place, or possibly inside its town's
own boundary), its full OpenStreetMap tags were read and judged by hand against the trap's own wording: streets,
shops and other objects that only share a word of the name, or related objects outside what the trap asks for.
None is an instance, so both traps stay: **2 traps**, and the held-out file and its hash are unchanged. The other
check, that every one of the 13 regular held-out items has at least one answer, passed too: each has a place that
keeps its train limits on 2026-12-05, has a fitting object within 3 km and passes the in-Poland check and the
item's region and population limits.

Gate 1's Overpass instance was full that day, so the lookups, the search and the answer check were answered by the
VK Maps instance (`https://maps.mail.ru/osm/tools/overpass/api/`, listed on the OpenStreetMap wiki), and the found
objects' full tags by gate 1's own instance. They are stored in `$WAYMARK_DATA_DIR/heldout-v1/check/`, each with the
instance that gave it, so a re-run needs no network.

### How dev was made from gate 1

`python3 -m evals.dataset.convert_gate1 --out evals/data/v1/dev.jsonl` (a test fails if the file differs).

- **Limits** are copied unchanged, so gate 1's checks run on them as they are.
- **The date** in each question ("Saturday 5 December 2026") became `{date}`. A run fills it with a covered day.
- **Fit rules became data.** Gate 1 decided "fit" in Python per question (the `FIT` dict in
  [`check_towns.py`](../../gate1/check_towns.py)). Each item now holds Overpass filters (the same text as gate 1's,
  so its stored lookups are reused) and a small tag match ([`fit_rule.py`](../../dataset/fit_rule.py)). Two
  questions keep a named lookup in code: `world_heritage` (q02, Wikidata) and `national_park` (q04).
- **Proven equal:** [`test_gate1_equivalence.py`](../../dataset/tests/test_gate1_equivalence.py) checks, for all 18
  (gate 1's 12 main and 6 reserve questions), the limits against `queries.json`, the filters against `FIT`, and the
  match against `FIT`'s verdict on a pool of tag sets with edge cases (a manor, gauge lists, a decimal gauge, a lake
  with no `water` tag, an empty name). For d16 (r04, "a beach on the sea") it also checks the `all_of` parts against
  gate 1's: a beach area **and** a coastline way, both in range, on every set of kept objects.

## The tag match

| In `match` | Means | Used by |
|---|---|---|
| `"key": "value"` | the tag equals the value | most items |
| `"key": {"not": "v"}` | the tag is missing or is not v | castles that are not manor houses |
| `"key": {"in": [...]}` | the tag is one of the values | lifts |
| `"key": {"has": "v"}` | the tag is a `;` list that contains v | World Heritage (`heritage:operator`) |
| `"key": {"below": n}` | the tag is a whole number below n (the smallest of a `;` list; `762.5` is no whole number) | narrow gauge |
| `"key": {"missing": true}` | the tag is not set (`false`: it is set and not empty) | lakes (q08) |
| `"key": {"starts": [...]}` | the tag starts with one of the values, ignoring case | lakes named "Jezioro…" (q08) |
| a list of match objects | any one of them matches | castle or palace; narrow gauge or preserved line |

`missing` and `starts` are additions to the design's table: gate 1's lake rule keeps a named water body with
`water=lake` or `reservoir`, **or** with no `water` tag and a name starting "Jezioro" or "Zalew", which the first five
forms cannot say. Each form checks its value's type (`in` takes a list of texts, `below` a number, and so on): a rule
with a wrong value stops the grader instead of matching by accident.

A match looks at one object at a time. When a question needs **two kinds of object**, the item adds `all_of` next to
`match`: a list of named parts, each of which one kept object in range must match. Only d16 uses it, as gate 1 reads
r04: its `match` keeps a beach or a coastline, and its `all_of` asks for a `natural=beach` area and a
`natural=coastline` way. A grader keeps the objects that pass `match`, then calls `fit_rule.missing_parts(all_of,
kept)`; a place with a part missing does not fit. Items without `all_of` read as before.

## Snapshot: what the items are graded against

[`snapshot.json`](snapshot.json) names the frozen data; a run records both ids.

| | Value |
|---|---|
| Timetable | `polish_trains.zip` from <https://mkuran.pl/gtfs/>, version 2026-11-29T11:44:18, covering 2026-11-29 to 2026-12-29, sha256 `04488f41775c2adf…` (in full in the file) |
| Saturdays covered | 2026-12-05, 12-12, 12-19, 12-26. The timetable changes on 2026-12-13, so a trap is checked on all four. **Prefer 12-05 and 12-12** (see below) |
| Facts | id `gate1`: every OpenStreetMap (Overpass) and Wikidata answer gate 1 fetched, stored with its date in `$WAYMARK_DATA_DIR/gate1/check/`. Append-only: a stored answer never changes |

**An unexplained timetable reading on 12-19 and 12-26.** On the two Saturdays after the timetable change, the
station tables count some stations about 500 km from a start (as the crow flies) as reachable in a little over two
hours, faster than any train in Poland runs. It may be the feed or the way it is read after the change; it is not explained yet.
Until it is, runs use 12-05 and 12-12, and a trap check decides on those two days: a place that fits only on 12-19
or 12-26 is looked at by hand before a trap is dropped. An impossible connection only adds places, so those days can
make a trap look broken, never hide a place that fits. Grading a regular item on them could pass a town's train time
wrongly.

The runner refuses a day the timetable does not cover (`load.check_date`). The timetable and the facts are not in
git (`data/` is ignored); code finds them through `WAYMARK_DATA_DIR` (unset: `data/` at the repo root).

## Sources and licences

| Source | Used for | Licence |
|---|---|---|
| Polish train timetable (GTFS) by Mikołaj Kuranowski, from PKP PLK and Koleje Mazowieckie data | train times, stations, direct trains | the operators' public-sector data terms (in Polish, on the feed page); the converter is MIT. Attribution: "Data: Koleje Mazowieckie - KM sp. z o.o.", "GTFS: Mikołaj Kuranowski", "Data: PKP Polskie linie Kolejowe S.A." |
| OpenStreetMap, through the Overpass API | places, regions, fit objects | ODbL 1.0: "© OpenStreetMap contributors", attribution required, shared facts stay ODbL |
| Wikidata | population, World Heritage sites | CC0 |
| Gate 1's questions (`evals/gate1/queries.json`) | the dev items | this repo's licence (MIT) |

## Known limits

- **Small.** 18 + 15 questions: every number gets a wide interval, and the intervals resample whole
  questions (DESIGN.md 2.3).
- **The graders can be wrong.** Missing or wrong OSM tags, old Wikidata values and timetable errors all show up as
  grading errors. A real castle missing from OSM counts as unfit.
- **One kind of day.** All items name a Saturday morning in December 2026.
- **Written by few hands.** Dev by one person for gate 1, held-out by one agent. Both may lean towards the
  question kinds they found easy to check.

## Checking a split

```bash
export WAYMARK_DATA_DIR=<the folder holding gtfs/ and gate1/check/>   # DESIGN.md 6, step 0
python3 -m evals.dataset.validate evals/data/v1/dev.jsonl             # exit 0; problems print as file:line: field: problem
python3 -m evals.dataset.validate "$WAYMARK_HELDOUT_DIR/heldout.jsonl"   # also checks it against heldout.sha256
echo "$(cut -d" " -f1 evals/data/v1/heldout.sha256)  $WAYMARK_HELDOUT_DIR/heldout.jsonl" | sha256sum -c   # OK: the file hashed
python3 -m evals.dataset.trap_check "$WAYMARK_HELDOUT_DIR/heldout.jsonl" --facts "$WAYMARK_DATA_DIR/heldout-v1/check"
python3 -m unittest                                                   # standard library only, no network
```

`trap_check.py` reads every answer it has stored first, so a re-run sends nothing new. For a lookup it has not
stored, it asks gate 1's Overpass instance, or the one `--overpass` names (another public instance from the
OpenStreetMap wiki's "Overpass API" page when that one is full). It asks gently: one query at a time, only when
the instance's status page shows a free slot, waiting as long as `Retry-After` asks on HTTP 429 and 30, 60, 120 s
after other failures, at most 4 tries. Each stored answer names the instance that gave it.

## How to refresh

1. **A new timetable:** download it into `$WAYMARK_DATA_DIR/gtfs/`, record its URL, version, first and last day,
   size and sha256 in a new `snapshot.json` (in a new version folder if a decisive run used the old one), and run
   `trap_check.py` on every trap again: a timetable change can make a trap answerable.
2. **New facts:** never rewrite `gate1/check/`. Fetch into a new folder under a new facts id, and record it.
3. **New or changed items:** write them in a new version folder (`v2/`), run `validate.py`, and `trap_check.py` on
   the traps. For dev items from gate 1, change `convert_gate1.py` and regenerate.
4. **The held-out split:** keep it outside the repo; after a change, commit only its new `heldout.sha256`. Run
   `trap_check.py` with a separate `--facts` folder (e.g. `$WAYMARK_DATA_DIR/heldout-v1/check`), so held-out
   lookups never mix with gate 1's facts, which are copied into the public replay folder.

## Differences from the design

Where this dataset departs from [DESIGN.md](../../../docs/eval/DESIGN.md) 6.1, and why:

| What | Why |
|---|---|
| Two more tag-match forms, `missing` and `starts` ([The tag match](#the-tag-match)), in the schema and in `fit_matches` | gate 1's q08 lake rule cannot be said with the design's forms. Workstream B's grader needs no change |
| `all_of` next to `match`, and `fit_rule.missing_parts` ([The tag match](#the-tag-match)) | gate 1's r04 needs a beach and a coastline, both in range, and a match looks at one object. A grader applies it with one call; `trap_check.py` passes it to gate 1's own `all_of` check |
| [`evals/.gitignore`](../../.gitignore), a file outside A's list; DESIGN.md 6 says `.gitignore` stays as it is | the root `.gitignore`'s `data/` also matched `evals/data/`, so the dataset could not be committed. The new file re-includes `evals/data/` only and ignores `heldout*.jsonl` anywhere under `evals/`; the root `.gitignore` is unchanged and the root `data/` stays ignored |
| `trap_check.py` takes `--facts` and `--overpass`, and refuses held-out items without `--facts` (exit 2) | held-out lookups stay apart from gate 1's facts, which the public replay is built from; a full public Overpass instance can be swapped for another |
| `trap_check.py` refuses an item whose `within_km` is not gate 1's radius (3 km; 5 km for a national park) | it runs gate 1's fit check, whose radius is fixed in gate 1's code |
