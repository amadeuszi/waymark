"""The report: summary.json per run and the results table (DESIGN.md 1.3, 2.3, 2.6).

Every metric carries its value, its 95% interval, the counts behind it, and `n_questions` (q in
the table): the questions behind that metric. A replayed system is graded only on what it
answered (gate 1's `maps` answered 2 of 18), and q can be fewer still: a town share counts the
questions with a town decided, and fitting towns and pass^k leave out a question with a town not
yet decided. So two systems are compared only on the questions they share.

Which towns count in the town shares: those listed (a place listed twice counts once), graded
(their facts were found), and fully decided (no cell `unknown`). The others are not failures and
not passes; `towns` in summary.json counts them, so a partial grade shows how partial it is.
This is gate 1's frozen rule (score.py `row_problems`): a row is scored only when every cell is
decided, except that a `place` break makes the other cells n/a. So a town with a `break` beside
an `unknown` cell is left out of the shares, as gate 1 would not score it; its answer still fails
pass^k, since one definite break is enough for that.

Fitting towns per answer is a count, so a town that is not decided and could still fit makes the
count unknown: that answer is left out of the mean (its n shows how many were known), as pass^k
leaves out a question that is undecided. A count is never a lower bound read as a value.

Errors and no-answers are their own share (DESIGN.md 2.5): `answers` in summary.json counts the
run's answers by status, and the table's Answered cell names them ("3 of 18, 1 error"). They
count as failures for pass^k and as zero fitting towns, never as answers that kept the limits.

Only a complete folder is reported: the run finished (run.json has its totals, and answers.jsonl
holds what they count) and every answer has its answer row and one row per listed town in
grades.jsonl. Anything less is refused, so a stopped run or grade never reads as a smaller result.

Intervals (DESIGN.md 2.3): pooled shares and means resample whole questions (the cluster
bootstrap, 10,000 resamples, the run's seed); one value per question uses Wilson. When every
question gives the same value (no town broken, every town broken, one question), resampling
cannot vary it and its zero-width interval would read as certainty: a share then takes Wilson
over its q questions (`wilson_questions`), and a mean is marked `no_variation`, with no interval.
The summary holds no clock time, so the same grades always give the same file (the replay check
in CI).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from evals.harness import stats
from evals.harness.graders.gate1 import CELLS
from evals.harness.results import (ANSWERS, GRADES, RUN, SUMMARY, ResultsError, RunFolder, check_finished,
                                   list_runs, write_whole)
from evals.harness.systems import STATUSES

LIMITS = tuple(cell for cell in CELLS if cell != "fit")
MAX_FITTING = 10  # 1.3: at most 10 towns count per question
DIGITS = 6
PASS, FAIL, UNDECIDED = "pass", "fail", "undecided"
BOOTSTRAP, WILSON_QUESTIONS, NO_VARIATION = "cluster_bootstrap", "wilson_questions", "no_variation"


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, DIGITS)


def metric(value, interval, method: str, numerator, denominator: int, n_questions: int, unit: str) -> dict:
    low, high = interval if interval else (None, None)
    if value is None:
        method = "none"
    return {"value": _round(value), "low": _round(low), "high": _round(high), "method": method,
            "numerator": _round(numerator), "denominator": denominator, "n_questions": n_questions, "unit": unit}


def pooled(clusters: dict[str, tuple[float, float]], unit: str, seed: int, resamples: int,
           share: bool = True) -> dict:
    """A pooled share (`share`) or mean over questions, with the cluster bootstrap.

    When every question gives the same value, every resample does too, and the bootstrap's
    zero-width interval would read as certainty (0 of 18 towns as [0.0–0.0]). A share then takes
    Wilson with its q questions as the tries, the worst case for towns that break together (0 of 18
    towns over 2 q is [0.0–65.8]); a mean gets no interval and the method `no_variation`.
    """
    values = list(clusters.values())
    numerator, denominator = sum(c[0] for c in values), sum(c[1] for c in values)
    n = sum(1 for c in values if c[1])
    value = stats.ratio(values)
    if value is None:
        interval, method = None, "none"
    elif stats.no_variation(values):
        interval, method = (stats.wilson_share(value, n), WILSON_QUESTIONS) if share else (None, NO_VARIATION)
    else:
        interval, method = stats.cluster_bootstrap(values, resamples=resamples, seed=seed), BOOTSTRAP
    return metric(value, interval, method, numerator, int(denominator), n, unit)


def per_question(outcomes: dict[str, list[str]]) -> dict:
    """One value per question, with Wilson: a question passes when every repeat passes.

    A question with a failed repeat fails; one with no failure but an undecided repeat is left out.
    """
    settled = {q: FAIL not in found for q, found in outcomes.items() if FAIL in found or UNDECIDED not in found}
    n, successes = len(settled), sum(settled.values())
    value = successes / n if n else None
    return metric(value, stats.wilson(successes, n) if n else None, "wilson", successes, n, n, "question")


def town_state(row: dict) -> str:
    """`broken`, `kept` or `undecided` (graded, every limit decided), for one counted, graded town."""
    if any(row[cell] == "break" for cell in LIMITS):
        return "broken"
    if any(row[cell] == "unknown" for cell in CELLS):
        return "undecided"
    return "kept"


def answer_outcome(answer: dict, towns: list[dict]) -> str:
    """PASS when the answer keeps every limit, FAIL when a town breaks one or the answer failed."""
    counted = [row for row in towns if row["counted"]]
    if answer["status"] != "ok" or any(town_state(row) == "broken" for row in counted):
        return FAIL
    return UNDECIDED if any(not decided(row) for row in counted) else PASS


def fitting_count(towns: list[dict]) -> int | None:
    """How many of an answer's towns keep every limit and fit (at most MAX_FITTING), or None when
    that is not known: a counted town that could still fit is not decided (not graded, or a cell
    unknown), so the count would only be a lower bound. As pass^k leaves out an undecided question,
    fitting_towns leaves that answer out; a town that breaks a limit or does not fit settles itself."""
    counted = [row for row in towns if row["counted"]]
    found = sum(decided(row) and town_state(row) == "kept" and row["fit"] == "yes" for row in counted)
    could_fit = any(not decided(row) and town_state(row) != "broken" and row["fit"] != "no" for row in counted)
    return None if could_fit and found < MAX_FITTING else min(MAX_FITTING, found)


def add(clusters: dict, q: str, numerator: float, denominator: float) -> None:
    clusters[q] = (clusters[q][0] + numerator, clusters[q][1] + denominator)


def decided(row: dict) -> bool:
    return row["kind"] == "town" and row["counted"] and row["graded"] \
        and all(row[cell] != "unknown" for cell in CELLS)


def summarize(record: dict, answers: list[dict], grades: list[dict], resamples: int = stats.RESAMPLES) -> dict:
    """summary.json for one graded run (result.schema.json #/$defs/summary)."""
    seed, k = record["seed"], record["k"]
    answered = sorted({a["item_id"] for a in answers})
    by_answer = defaultdict(list)  # (item, repeat) -> its town rows
    for row in grades:
        if row["kind"] == "town":
            by_answer[(row["item_id"], row["repeat"])].append(row)
    trap = {row["item_id"]: row["trap"] for row in grades if row["kind"] == "answer"}

    broken, unfit, fitting, citations = ({q: (0, 0) for q in answered} for _ in range(4))
    cost, good_cost, rounds, tools = ({q: (0.0, 0) for q in answered} for _ in range(4))
    keeps, says = defaultdict(list), defaultdict(list)  # question -> the outcome of each repeat
    for answer in answers:
        q = answer["item_id"]
        towns = by_answer[(q, answer["repeat"])]
        counted = [row for row in towns if decided(row)]
        add(broken, q, sum(town_state(row) == "broken" for row in counted), len(counted))
        add(unfit, q, sum(row["fit"] == "no" for row in counted), len(counted))
        found = fitting_count(towns)
        if found is not None:  # a mean per answer, over the answers whose count is known
            add(fitting, q, found, 1)
        add(citations, q, sum(row["claims_valid"] for row in towns), sum(row["claims"] for row in towns))
        add(rounds, q, answer["rounds"], 1)
        add(tools, q, sum(answer["usage"]["tool_calls"].values()), 1)
        outcome = answer_outcome(answer, towns)
        keeps[q].append(outcome)
        if answer["cost_usd"] is not None:
            add(cost, q, answer["cost_usd"], 1)
            add(good_cost, q, answer["cost_usd"], outcome == PASS)
        if trap.get(q):
            says[q].append(PASS if answer["status"] == "ok" and answer["nothing_fits"] and not answer["towns"]
                           else FAIL)

    seconds = [a["seconds"] for a in answers if a["seconds"] is not None]
    seconds_n = len({a["item_id"] for a in answers if a["seconds"] is not None})
    metrics = {
        "limits_broken": pooled(broken, "town", seed, resamples),
        "unfit": pooled(unfit, "town", seed, resamples),
        "fitting_towns": pooled(fitting, "question", seed, resamples, share=False),
        "pass_k": per_question(keeps),
        "nothing_fits_said": per_question(says),
        "citations_valid": pooled(citations, "claim", seed, resamples),
        "cost_per_answer": pooled(cost, "usd", seed, resamples, share=False),
        "cost_per_answer_keeping_limits": pooled(good_cost, "usd", seed, resamples, share=False),
        "seconds_median": metric(stats.median(seconds), None, "none", None, len(seconds), seconds_n, "seconds"),
        "seconds_slowest_5": metric(stats.slowest_share(seconds), None, "none", None, len(seconds), seconds_n,
                                    "seconds"),
        "rounds_per_answer": pooled(rounds, "calls", seed, resamples, share=False),
        "tool_calls_per_answer": pooled(tools, "calls", seed, resamples, share=False),
    }
    town_rows = [row for row in grades if row["kind"] == "town"]
    totals = record.get("totals") or {}
    return {
        "run_id": record["run_id"], "system": record["system"]["name"], "split": record["dataset"]["split"],
        "k": k, "seed": seed, "resamples": resamples, "n_items": totals.get("items", len(answered)),
        "n_answered": len(answered), "n_skipped": totals.get("items", len(answered)) - len(answered),
        "answers": {status: sum(a["status"] == status for a in answers) for status in STATUSES},
        "towns": {"listed": len(town_rows), "counted": sum(row["counted"] for row in town_rows),
                  "decided": sum(decided(row) for row in town_rows),
                  "unknown": sum(row["counted"] and row["graded"] and not decided(row) for row in town_rows),
                  "ungraded": sum(row["counted"] and not row["graded"] for row in town_rows)},
        "metrics": metrics,
    }


def check_graded(run_id: str, answers: list[dict], grades: list[dict]) -> None:
    """Every answer has its answer row and one town row per town it lists, and every row grades an
    answer of the run. Raises ResultsError otherwise (a grade cut short, or rows from another run)."""
    want_answer, want_towns = Counter(), Counter()
    for answer in answers:
        key = (answer["item_id"], answer["repeat"])
        want_answer[key] += 1
        want_towns[key] += len(answer["towns"]) if answer["status"] == "ok" else 0
    got_answer = Counter((r["item_id"], r["repeat"]) for r in grades if r["kind"] == "answer")
    got_towns = Counter((r["item_id"], r["repeat"]) for r in grades if r["kind"] == "town")
    again = f"grade it again: `grade {run_id}`"
    short = [key for key in want_answer if (got_answer[key], got_towns[key]) != (want_answer[key], want_towns[key])]
    if short:
        raise ResultsError(f"{run_id}: grades.jsonl is incomplete: {len(short)} of {len(want_answer)} answers have "
                           f"no full grade (first: {short[0][0]} repeat {short[0][1]}); {again}")
    other = sorted((set(got_answer) | set(got_towns)) - set(want_answer))
    if other:
        raise ResultsError(f"{run_id}: grades.jsonl grades answers that answers.jsonl does not hold ({len(other)}, "
                           f"first: {other[0][0]} repeat {other[0][1]}); {again}")


def summarize_folder(folder: RunFolder, resamples: int = stats.RESAMPLES) -> dict:
    """summary.json for one graded run, once the folder is checked complete; nothing is written."""
    if not folder.has(GRADES):
        raise ResultsError(f"{folder.run_id} is not graded yet: run `grade {folder.run_id}` first")
    record, answers, grades = folder.read_json(RUN), folder.rows(ANSWERS), folder.rows(GRADES)
    check_finished(record, answers, folder.run_id)
    check_graded(folder.run_id, answers, grades)
    return summarize(record, answers, grades, resamples)


def write_summary(folder: RunFolder, summary: dict) -> None:
    folder.clear(SUMMARY)
    folder.write_json(SUMMARY, summary)


def report_run(folder: RunFolder, resamples: int = stats.RESAMPLES) -> dict:
    """Write summary.json for one run; the folder must be complete (summarize_folder)."""
    summary = summarize_folder(folder, resamples)
    write_summary(folder, summary)
    return summary


def answered(summary: dict, label: str = "") -> str:
    """'3 of 18, 1 error': the questions answered, and the answers that were errors or no answer
    (counted in answers when k > 1: '12 of 18, 2 errors of 36 answers')."""
    counts = summary["answers"]
    failed = [f"{counts['error']} error{'s' if counts['error'] != 1 else ''}"] if counts["error"] else []
    failed += [f"{counts['no_answer']} no answer"] if counts["no_answer"] else []
    text = f"{summary['n_answered']} of {summary['n_items']}{label}"
    if failed:
        text += ", " + ", ".join(failed) + (f" of {sum(counts.values())} answers" if summary["k"] > 1 else "")
    return text


def all_errors(summary: dict) -> bool:
    """Every answer of the run is an error: the system did not run, so its shares say nothing of it."""
    return summary["answers"]["error"] > 0 and summary["answers"]["error"] == sum(summary["answers"].values())


def headline(summary: dict) -> str:
    """One line for the terminal: the two shares with their n."""
    m = summary["metrics"]
    return (f"{answered(summary, ' answered')}; limits broken "
            f"{_share(m['limits_broken'], 'towns')}; unfit {_share(m['unfit'], 'towns')}")


# ---- the replay check (DESIGN.md 2.7) -----------------------------------------------------

def comparable(summary: dict) -> dict:
    """A summary without its run id (the run id holds the time and the git sha)."""
    return {key: value for key, value in summary.items() if key != "run_id"}


def differences(got, expected, where: str = "") -> list[str]:
    """Every JSON path where `got` differs from `expected`."""
    if isinstance(got, dict) and isinstance(expected, dict):
        out = []
        for key in sorted(set(got) | set(expected)):
            path = f"{where}.{key}" if where else key
            if key not in got:
                out.append(f"{path} is missing")
            elif key not in expected:
                out.append(f"{path} is not expected")
            else:
                out += differences(got[key], expected[key], path)
        return out
    return [] if got == expected else [f"{where} is {got!r}, expected {expected!r}"]


def check_expected(summaries: list[dict], expected: dict) -> list[str]:
    """Every difference from the expected summaries ({system: summary without run id}), by system."""
    out, reported = [], {}
    for summary in summaries:
        if summary["system"] in reported:
            out.append(f"{summary['system']}: reported twice ({summary['run_id']}); check one run per system")
        reported[summary["system"]] = summary
    for system in sorted(set(reported) | set(expected)):
        if system not in reported:
            out.append(f"{system}: expected, but no run of it was reported")
        elif system not in expected:
            out.append(f"{system}: reported, but not in the expected summaries")
        else:
            out += [f"{system}: {line}" for line in differences(comparable(reported[system]), expected[system])]
    return out


# ---- the results table ------------------------------------------------------------------

WILSON_MARK = "†"  # an interval of Wilson over q, where the bootstrap had nothing to vary


def _share(m: dict, of: str) -> str:
    """'4.3% [0.0–12.1] (3/70 towns, 11 q)': the share, its interval, its counts and q
    ('0.0% [0.0–65.8]† ...' when the interval is Wilson over the q questions)."""
    if m["value"] is None:
        return f"n/a (0 {of})"
    interval = f" [{100 * m['low']:.1f}–{100 * m['high']:.1f}]" if m["low"] is not None else ""
    interval += WILSON_MARK if m["method"] == WILSON_QUESTIONS else ""
    counts = f"{m['numerator']:g}/{m['denominator']} {of}"
    if m["unit"] != "question":  # per question, the denominator already is q
        counts += f", {m['n_questions']} q"
    return f"{100 * m['value']:.1f}%{interval} ({counts})"


def _mean(m: dict, unit: str = "", digits: int = 1) -> str:
    """'5.7 [0.0–10.0] (3 q)', or '1.0 [no variation] (12 q)' when every question gave the same."""
    if m["value"] is None:
        return "n/a"
    interval = f" [{m['low']:.{digits}f}–{m['high']:.{digits}f}]" if m["low"] is not None else ""
    interval = " [no variation]" if m["method"] == NO_VARIATION else interval
    return f"{unit}{m['value']:.{digits}f}{interval} ({m['n_questions']} q)"


Q_LINE = ("**q = the questions behind that share.** Town shares count the questions with a town decided; "
          "fitting towns and pass^k leave out a question with a town not yet decided. "
          "Compare systems only on the questions they share.")
NO_VARIATION_LINE = (f"**{WILSON_MARK} and [no variation]:** every question gave the same value (none or all of its "
                     "towns broken, or one question), so resampling cannot vary it: a share's interval is then Wilson "
                     "with the q questions as the tries, and a mean says [no variation] instead of an interval.")
COLUMNS = ("Run", "System", "Answered", "Limits broken", "Unfit", "Fitting towns / q", "Pass^k",
           "Nothing fits said", "Citations valid", "Cost / answer", "Median time", "Towns not decided")


def table_row(summary: dict) -> list[str]:
    """One row. A run whose every answer is an error shows n/a in each quality cell, since the system
    did not run (its 0% pass^k and 0.0 fitting towns would read as measured); its cost per answer and
    median time stay, since the errors were paid for and waited on."""
    m = summary["metrics"]
    towns = summary["towns"]
    quality = [_share(m["limits_broken"], "towns"), _share(m["unfit"], "towns"), _mean(m["fitting_towns"]),
               _share(m["pass_k"], "q"), _share(m["nothing_fits_said"], "traps"),
               _share(m["citations_valid"], "claims")]
    if all_errors(summary):
        quality = ["n/a"] * len(quality)
    spent = [_mean(m["cost_per_answer"], "$", 3),
             (f"{m['seconds_median']['value']:.1f} s" if m["seconds_median"]["value"] is not None else "n/a")]
    return [f"`{summary['run_id']}`", f"`{summary['system']}`",
            f"{answered(summary)} ({summary['split']}, k={summary['k']})", *quality, *spent,
            f"{towns['unknown']} unknown, {towns['ungraded']} not graded"]


def results_table(summaries: list[dict]) -> str:
    """evals/results/README.md: one row per run, newest first, generated."""
    lines = ["# Eval results", "",
             "Generated by `python3 -m evals.harness report` from every `summary.json`; do not edit by hand.",
             "Newest first. Shares give the 95% interval in brackets, then the counts and q. A replayed system",
             "is graded only on the questions it answered. Answered names the errors (a crash, a timeout, the",
             "budget) and no-answers among them: each fails pass^k and finds zero fitting towns. Definitions: "
             "[DESIGN.md 1.3](../../docs/eval/DESIGN.md#13-what-good-means-the-metrics).", "",
             Q_LINE, "", NO_VARIATION_LINE, "",
             "| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    for summary in sorted(summaries, key=lambda s: s["run_id"], reverse=True):
        lines.append("| " + " | ".join(table_row(summary)) + " |")
    return "\n".join(lines) + "\n"


def write_table(root: Path) -> Path:
    summaries = [run.read_json(SUMMARY) for run in list_runs(root) if run.has(SUMMARY)]
    path = Path(root) / "README.md"
    write_whole(path, results_table(summaries))
    return path
