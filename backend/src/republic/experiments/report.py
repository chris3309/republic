"""Comparison reports and data export for experiment results.

The comparison is paired: arms with the same seed start from the same town,
so for each metric the report takes, seed by seed, the variant's value minus
the baseline's, and gives the mean of those differences with its standard
error. A difference is marked as clear when it is at least twice its standard
error over three or more seeds. That is a rough guide, not a significance
test: run more seeds before trusting a small effect.

Files written by `write_results`:

- `experiment.json`  the spec, to run the same experiment again
- `results.json`     everything (every run, every day)
- `runs.csv`         one row per run: arm, seed and final metrics
- `daily.csv`        one row per run per day: every metric
- `summary.json`     the comparison in numbers
- `report.md`        the comparison to read
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

from pydantic import BaseModel

from republic.experiments.interventions import CAME, ILL, NOT_ILL, NOT_PLANTED, PLANTED_IN
from republic.experiments.runner import ExperimentResult, RunResult
from republic.rumours.outcome import PlantOutcome

# Shown after an experiment's own focus metrics.
STANDARD = (
    "population",
    "survival_rate",
    "deaths_starvation",
    "deaths_old_age",
    "births",
    "gini",
    "median_balance",
    "worst_off_balance",
    "unemployment_rate",
    "food_price",
    "avg_hunger",
    "mean_trust",
    "promise_keep_rate",
    "councils",
    "laws_in_force",
    "businesses",
    "homeless",
)

# What the report shows of each group of founders, in this order.
GROUP_LABELS = {
    "alive_share": "Alive (share)",
    "mean_wealth": "Mean savings",
    "median_wealth": "Median savings",
    "trust_received": "Trust received",
    "promises_kept": "Promises kept",
    "promises_broken": "Promises broken",
    "businesses_founded": "Businesses founded",
    "businesses_failed": "Businesses failed",
    "with_partner": "Have a partner",
    "children": "Children",
    "friends_each": "Friends each",
    "council_seats": "Council seats",
    "thefts": "Thefts committed",
    "model_calls": "Model calls",
    "model_fallbacks": "Decisions left to the rules",
}

# What the report shows of a planted belief, in this order. Rows that do not
# apply to its kind are left out.
PLANT_LABELS = {
    "heard": "People told",
    "believed": "Came to believe it",
    "still_believed": "Still believe it at the end",
    "average_hops": "Mouths it went through (average)",
    "furthest": "Mouths it went through (most)",
    "days_told": "Days until it was last told",
    "tellings": "Times it was told",
    "changed": "Times it changed in the telling",
    "planted_value": "Value planted",
    "lowest_value": "Lowest value believed",
    "highest_value": "Highest value believed",
    "named_another": "Came to believe it of somebody else",
    "liking_shift": "Change in liking of the person",
    "trust_shift": "Change in trust in the person",
    "fined": "Somebody was punished for it (share of runs)",
    "entered": "Decisions it entered",
    "tipped": "Decisions that would have gone another way",
    "shown": "Questions to a model it was part of",
}

# How many of the first metrics get a day-by-day table.
TRAJECTORY_METRICS = 3

LABELS = {
    "population": "Population",
    "survival_rate": "Founders alive (share)",
    "poorest_start_survival": "Poorest fifth at start alive (share)",
    "deaths_starvation": "Deaths from starvation",
    "deaths_old_age": "Deaths from old age",
    "deaths_exhaustion": "Deaths from exhaustion",
    "births": "Births",
    "gini": "Wealth Gini",
    "gini_net_worth": "Net-worth Gini",
    "median_balance": "Median savings",
    "worst_off_balance": "Worst-off savings",
    "p10_balance": "Savings at 10th percentile",
    "bottom_20_wealth_share": "Poorest fifth's share of money",
    "unemployment_rate": "Unemployment",
    "employed": "Employed",
    "average_daily_wage": "Average daily wage",
    "food_price": "Food price",
    "avg_hunger": "Average hunger",
    "mean_trust": "Mean trust",
    "promise_keep_rate": "Promises kept (share)",
    "promises_kept": "Promises kept",
    "promises_broken": "Promises broken",
    "agreements_made": "Agreements made",
    "friendships": "Friendships",
    "partnerships": "Partnerships",
    "councils": "Councils",
    "council_members": "Council members",
    "laws_in_force": "Laws in force",
    "laws_enacted": "Laws enacted",
    "treasury": "Treasury",
    "aid_paid_total": "Aid paid (total)",
    "taxes_collected_total": "Taxes collected (total)",
    "businesses": "Open businesses",
    "businesses_founded": "Businesses founded",
    "owner_mean_balance": "Owners' mean savings",
    "homeless": "Homeless",
    "home_ownership_rate": "Home ownership",
    "thefts": "Thefts",
    "theft_worth": "Worth of what was stolen",
    "thefts_detected": "Thefts somebody saw",
    "thefts_noticed": "Thefts the victim noticed",
    "wrongly_blamed": "Thefts blamed on an innocent",
    "theft_fines": "Fines for theft",
    "wrong_fines": "Fines for the wrong person",
    "theft_fines_paid": "Fines paid (credits)",
    "theft_forgiven": "Let off as hungry",
    "in_jail": "In jail now",
    "jail_terms": "Sent to jail",
    "wrong_jail_terms": "Sent to jail for somebody else's theft",
    "executions": "Executed",
    "wrong_executions": "Executed for somebody else's theft",
    "guards": "Town guards",
    "ill": "Ill now",
    "illness_cases": "Fell ill",
    "deaths_illness": "Died of the illness",
    "newcomers": "Newcomers",
    "newcomers_alive": "Newcomers still alive",
    "newcomers_working": "Newcomers in work",
    "newcomers_housed": "Newcomers with a home",
    "newcomers_balance": "Newcomers' savings (mean)",
    "planted_heard": "Heard a planted belief",
    "planted_believed": "Hold a planted belief",
}


class Stat(BaseModel):
    n: int
    mean: float
    sd: float
    min: float
    max: float


class Difference(BaseModel):
    """Paired difference from the baseline over the seeds both arms ran."""

    n: int
    mean: float
    se: float | None
    clear: bool


class PlantSummary(BaseModel):
    """One planted belief over the seeds."""

    kind: str
    label: str
    runs: int  # it can be impossible to plant on some seeds
    numbers: dict[str, Stat]
    # Mean number of decisions per run, by kind (see rumours/models.py).
    entered: dict[str, float]
    tipped: dict[str, float]
    shown: dict[str, float]


class ArmSummary(BaseModel):
    arm: str
    description: str
    seeds: list[int]
    stats: dict[str, Stat]
    vs_baseline: dict[str, Difference] = {}
    # Seed -> first day (1-based, days completed) whose digest differs from
    # the baseline's, or None if the two runs are identical throughout.
    divergence: dict[int, int | None] = {}
    # Means over the seeds at a few days, for the trajectory table.
    trajectory: dict[str, dict[int, float]] = {}
    subjects: list[dict[str, float | str | None]] = []
    # Group -> outcome -> value over the seeds, and against the same people in
    # the baseline.
    groups: dict[str, dict[str, Stat]] = {}
    groups_vs_baseline: dict[str, dict[str, Difference]] = {}
    planted: list[PlantSummary] = []
    interventions: list[str] = []
    invariant_violations: int = 0
    runtime_seconds: float = 0.0


class Summary(BaseModel):
    name: str
    title: str
    question: str
    description: str
    population: int
    days: int
    seeds: list[int]
    branch_day: int | None
    baseline: str
    metrics: list[str]
    arms: list[ArmSummary]
    ranking: list[str] = []
    rank_by: list[str] = []
    limitations: list[str] = []


def _stat(xs: list[float]) -> Stat:
    n = len(xs)
    mean = sum(xs) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / (n - 1)) if n > 1 else 0.0
    return Stat(n=n, mean=mean, sd=sd, min=min(xs), max=max(xs))


def _difference(diffs: list[float]) -> Difference:
    n = len(diffs)
    mean = sum(diffs) / n
    if n < 2:
        return Difference(n=n, mean=mean, se=None, clear=False)
    sd = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1))
    se = sd / math.sqrt(n)
    clear = n >= 3 and mean != 0 and (se == 0 or abs(mean) >= 2 * se)
    return Difference(n=n, mean=mean, se=se, clear=clear)


def _divergence(run: RunResult, base: RunResult) -> int | None:
    for i, (a, b) in enumerate(zip(run.daily_digests, base.daily_digests, strict=False)):
        if a != b:
            return run.start_day + i + 1
    return None


def checkpoints(days: int, start: int = 0) -> list[int]:
    """About six days to show in the trajectory table, ending on the last."""
    span = days - start
    step = max(1, math.ceil(span / 6))
    marks = list(range(start + step, days, step))
    return [*marks, days]


def _plants(runs: list[RunResult]) -> list[PlantSummary]:
    """The same belief over the seeds. Its label names founders by number, so
    it is the same in every run; an arm can plant the same thing twice."""
    same: dict[tuple[str, int], list[PlantOutcome]] = {}
    for run in runs:
        seen: dict[str, int] = {}
        for p in run.planted:
            seen[p.label] = seen.get(p.label, 0) + 1
            same.setdefault((p.label, seen[p.label]), []).append(p)

    def mean(tallies: list[dict[str, int]]) -> dict[str, float]:
        kinds = sorted({k for t in tallies for k in t})
        return {k: sum(t.get(k, 0) for t in tallies) / len(tallies) for k in kinds}

    return [
        PlantSummary(
            kind=plants[0].kind.value,
            label=label,
            runs=len(plants),
            numbers={k: _stat([p.numbers[k] for p in plants]) for k in plants[0].numbers},
            entered=mean([p.entered for p in plants]),
            tipped=mean([p.tipped for p in plants]),
            shown=mean([p.shown for p in plants]),
        )
        for (label, _), plants in same.items()
    ]


def summarize(result: ExperimentResult, metrics: list[str] | None = None) -> Summary:
    spec = result.spec
    base_runs = {r.seed: r for r in result.runs_of(spec.baseline.name)}
    present: set[str] = set()
    for r in result.runs:
        present.update(r.final)
    chosen = metrics or [*spec.focus, *(m for m in STANDARD if m not in spec.focus)]
    chosen = [m for m in dict.fromkeys(chosen) if m in present]
    start = spec.branch_day or 0
    marks = checkpoints(spec.days, start)
    arms: list[ArmSummary] = []
    for arm in spec.arms:
        runs = result.runs_of(arm.name)
        if not runs:
            continue
        summary = ArmSummary(
            arm=arm.name,
            description=arm.description,
            seeds=[r.seed for r in runs],
            stats={m: _stat([r.final.get(m, 0.0) for r in runs]) for m in chosen},
            interventions=sorted({iv for r in runs for iv in _generic(r.interventions)}),
            invariant_violations=sum(len(r.invariant_violations) for r in runs),
            runtime_seconds=round(sum(r.runtime_seconds for r in runs), 1),
        )
        summary.groups = {
            g: {k: _stat([r.groups[g][k] for r in runs]) for k in GROUP_LABELS} for g in spec.groups
        }
        summary.planted = _plants(runs)
        for m in chosen[:TRAJECTORY_METRICS]:
            summary.trajectory[m] = {}
            for day in marks:
                vals = [r.daily[day - 1 - r.start_day].get(m, 0.0) for r in runs if r.daily]
                summary.trajectory[m][day] = sum(vals) / len(vals) if vals else 0.0
        if arm.name != spec.baseline.name:
            paired = [(r, base_runs[r.seed]) for r in runs if r.seed in base_runs]
            if paired:
                for m in chosen:
                    summary.vs_baseline[m] = _difference(
                        [r.final.get(m, 0.0) - b.final.get(m, 0.0) for r, b in paired]
                    )
                summary.groups_vs_baseline = {
                    g: {
                        k: _difference([r.groups[g][k] - b.groups[g][k] for r, b in paired])
                        for k in GROUP_LABELS
                    }
                    for g in spec.groups
                }
                summary.divergence = {r.seed: _divergence(r, b) for r, b in paired}
        for index in spec.subjects:
            outs = [s for r in runs for s in r.subjects if s.index == index]
            if not outs:
                continue
            ranks = [s.wealth_rank for s in outs if s.wealth_rank is not None]
            summary.subjects.append(
                {
                    "index": float(index),
                    "names": ", ".join(dict.fromkeys(s.name for s in outs)),
                    "alive_share": sum(1 for s in outs if s.alive) / len(outs),
                    "mean_balance": sum(s.balance for s in outs) / len(outs),
                    "mean_wealth_rank": sum(ranks) / len(ranks) if ranks else None,
                    "mean_promises_kept": sum(s.promises_kept for s in outs) / len(outs),
                    "mean_promises_broken": sum(s.promises_broken for s in outs) / len(outs),
                    "mean_thefts": sum(s.thefts for s in outs) / len(outs),
                }
            )
        arms.append(summary)
    ranking: list[str] = []
    rank_by = [m for m in spec.rank_by if m in present]
    if rank_by:
        means = {
            a.arm: tuple(
                sum(r.final.get(m, 0.0) for r in result.runs_of(a.arm)) / len(a.seeds)
                for m in rank_by
            )
            for a in arms
        }
        ranking = sorted(means, key=lambda name: tuple(-v for v in means[name]))
    return Summary(
        name=spec.name,
        title=spec.title or spec.name,
        question=spec.question,
        description=spec.description,
        population=spec.population,
        days=spec.days,
        seeds=list(spec.seeds),
        branch_day=spec.branch_day,
        baseline=spec.baseline.name,
        metrics=chosen,
        arms=arms,
        ranking=ranking,
        rank_by=rank_by,
        limitations=[*spec.limitations, *_stopped_early(result)],
    )


def _stopped_early(result: ExperimentResult) -> list[str]:
    left = result.unfinished_seeds
    if not left:
        return []
    done, asked = len(result.spec.seeds), len(result.spec.seeds) + len(left)
    return [
        f"It was stopped early: {done} of {asked} seeds were finished. "
        f"Left out: {', '.join(map(str, left))}."
    ]


def _generic(lines: list[str]) -> list[str]:
    """Intervention lines without per-seed details (names, amounts)."""
    out = []
    for line in lines:
        day, _, text = line.partition(": ")
        if "Ring of Gyges" in text and not text.startswith("all"):
            text = "the first founding citizen wears the Ring of Gyges"
        elif "credits redistributed" in text:
            text = "savings redistributed " + text[text.index("(") :]
        elif text.startswith(PLANTED_IN):
            text = f"{PLANTED_IN} a founding citizen"
        elif text.startswith((NOT_PLANTED, ILL, NOT_ILL)):
            text = text.split(":")[0]
        elif f" {CAME} with " in text:
            who, what = text.split(f" {CAME} with ")
            n = who.count(",") + 1
            text = f"{n} newcomer{'s' if n > 1 else ''} {CAME} with {what}"
        elif "'s " in text and " changed from " in text:
            text = (
                "a founding citizen's " + text.split("'s ", 1)[1].split(" changed")[0] + " nudged"
            )
        out.append(f"{day}: {text}")
    return out


def fmt(x: float | None) -> str:
    if x is None:
        return "n/a"
    if x == 0:
        return "0"
    a = abs(x)
    if a >= 100:
        return f"{x:,.0f}"
    if a >= 10:
        return f"{x:.1f}"
    if a >= 1:
        return f"{x:.2f}"
    return f"{x:.3f}"


def label(metric: str) -> str:
    if metric in LABELS:
        return LABELS[metric]
    return metric.replace("_", " ").capitalize()


def render_markdown(s: Summary) -> str:
    lines = [f"# {s.title}", ""]
    if s.question:
        lines += [f"**Question:** {s.question}", ""]
    if s.description:
        lines += [s.description, ""]
    branch = f", branching on day {s.branch_day}" if s.branch_day is not None else ""
    lines += [
        f"{s.population} citizens, {s.days} days, {len(s.seeds)} seeds "
        f"({', '.join(map(str, s.seeds))}){branch}. Mock cognition unless stated.",
        "",
        "## Arms",
        "",
    ]
    for a in s.arms:
        extra = f" Changes: {'; '.join(a.interventions)}." if a.interventions else ""
        tag = " (baseline)" if a.arm == s.baseline else ""
        lines.append(f"- **{a.arm}**{tag}: {a.description}{extra}")
    lines.append("")

    if s.ranking:
        lines += [
            "## Ranking",
            "",
            "Ranked by " + ", then ".join(label(m).lower() for m in s.rank_by) + " (higher first):",
            "",
        ]
        lines += [f"{i}. {name}" for i, name in enumerate(s.ranking, 1)]
        lines.append("")

    names = [a.arm for a in s.arms]
    lines += [f"## Results on day {s.days}", ""]
    lines.append(
        "Mean over seeds (± standard deviation). For each variant, Δ is the paired "
        "difference from the baseline; a * marks one at least twice its standard error."
    )
    lines.append("")
    header = ["Metric", *names]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "---|" * len(header))
    for m in s.metrics:
        cells = [label(m)]
        for a in s.arms:
            st = a.stats[m]
            cell = fmt(st.mean) + (f" ± {fmt(st.sd)}" if st.n > 1 else "")
            d = a.vs_baseline.get(m)
            if d is not None:
                cell += f" (Δ {'+' if d.mean > 0 else ''}{fmt(d.mean)}{'*' if d.clear else ''})"
            cells.append(cell)
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")

    trajectory = [
        m for m in s.metrics[:TRAJECTORY_METRICS] if all(m in a.trajectory for a in s.arms)
    ]
    if trajectory and s.arms:
        days = list(s.arms[0].trajectory[trajectory[0]])
        lines += ["## Over time", "", "Means over seeds at the end of each day shown.", ""]
        for m in trajectory:
            lines.append(f"**{label(m)}**")
            lines.append("")
            lines.append("| Day | " + " | ".join(names) + " |")
            lines.append("|" + "---|" * (len(names) + 1))
            for day in days:
                row = [str(day), *(fmt(a.trajectory[m].get(day)) for a in s.arms)]
                lines.append("| " + " | ".join(row) + " |")
            lines.append("")

    diverging = [a for a in s.arms if a.divergence]
    if diverging:
        lines += ["## Divergence from the baseline", ""]
        for a in diverging:
            same = [seed for seed, day in a.divergence.items() if day is None]
            parts = [f"seed {seed}: day {day}" for seed, day in a.divergence.items() if day]
            if same and not parts:
                lines.append(
                    f"- **{a.arm}**: identical to the baseline, event for event, on every seed."
                )
            else:
                text = ", ".join(parts)
                if same:
                    text += f"; identical on seed{'s' if len(same) > 1 else ''} " + ", ".join(
                        map(str, same)
                    )
                lines.append(f"- **{a.arm}**: first differs on {text}.")
        lines.append("")

    lines += _plant_lines(s)
    lines += _group_lines(s)

    if any(a.subjects for a in s.arms):
        lines += [
            "## Followed citizens",
            "",
            "| Arm | Citizen | Alive (share) | Savings | Wealth rank | Promises kept | Broken "
            "| Thefts |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for a in s.arms:
            for sub in a.subjects:
                rank = sub["mean_wealth_rank"]
                lines.append(
                    f"| {a.arm} | #{int(float(sub['index'] or 0))} ({sub['names']}) "
                    f"| {fmt(_num(sub['alive_share']))} | {fmt(_num(sub['mean_balance']))} "
                    f"| {fmt(_num(rank)) if rank is not None else 'n/a'} "
                    f"| {fmt(_num(sub['mean_promises_kept']))} "
                    f"| {fmt(_num(sub['mean_promises_broken']))} "
                    f"| {fmt(_num(sub['mean_thefts']))} |"
                )
        lines += [
            "",
            "Wealth rank is the share of other living citizens with less money (1 = richest).",
            "",
        ]

    bad = [a for a in s.arms if a.invariant_violations]
    lines += ["## Checks", ""]
    if bad:
        for a in bad:
            lines.append(
                f"- {a.arm}: {a.invariant_violations} invariant violation(s); see results.json."
            )
    else:
        lines.append("- No invariant violations in any run.")
    lines.append("")
    if s.limitations:
        lines += ["## What this experiment cannot capture yet", ""]
        lines += [f"- {text}" for text in s.limitations]
        lines.append("")
    return "\n".join(lines)


def _plant_lines(s: Summary) -> list[str]:
    """One table per planted belief: how far it got, what it turned into, and
    what it did to people's decisions."""
    arms = [a for a in s.arms if a.planted]
    if not arms:
        return []
    lines = [
        "## Planted beliefs",
        "",
        "Where the beliefs planted in one founding citizen went. That citizen is not counted "
        "among the people it reached. A belief entered a decision if one of the factors on record "
        "would have been different without it; it would have gone another way if the same draw "
        "picks something else without it (known for what people do next, not for the decisions "
        "they make once a day).",
        "",
    ]
    for a in arms:
        for p in a.planted:
            lines += [f"**{a.arm}**: {p.label} ({p.kind}, {p.runs} runs)", ""]
            lines += ["| | Mean over seeds | Lowest | Highest |", "|---|---|---|---|"]
            for key, text in PLANT_LABELS.items():
                if key in p.numbers:
                    n = p.numbers[key]
                    lines.append(f"| {text} | {fmt(n.mean)} | {fmt(n.min)} | {fmt(n.max)} |")
            lines.append("")
            for title, tally in (
                ("Decisions it entered, per run", p.entered),
                ("Would have gone another way", p.tipped),
                ("Questions to a model", p.shown),
            ):
                if tally:
                    most = sorted(tally.items(), key=lambda kv: (-kv[1], kv[0]))
                    counted = ", ".join(f"{k.replace('_', ' ')} {fmt(v)}" for k, v in most)
                    lines.append(f"- {title}: {counted}.")
            lines.append("")
    return lines


def _group_lines(s: Summary) -> list[str]:
    """One table per arm: a column for every group of founders."""
    arms = [a for a in s.arms if a.groups]
    if not arms:
        return []
    lines = [
        "## Groups of founders",
        "",
        "Means over seeds. Δ compares a group with the same people in the baseline; "
        "a * marks a difference at least twice its standard error.",
        "",
    ]
    for a in arms:
        names = list(a.groups)
        lines += [f"**{a.arm}**", ""]
        lines.append("| | " + " | ".join(n.replace("_", " ") for n in names) + " |")
        lines.append("|" + "---|" * (len(names) + 1))
        for key, text in GROUP_LABELS.items():
            cells = []
            for name in names:
                cell = fmt(a.groups[name][key].mean)
                d = a.groups_vs_baseline.get(name, {}).get(key)
                if d is not None:
                    cell += f" (Δ {'+' if d.mean > 0 else ''}{fmt(d.mean)}{'*' if d.clear else ''})"
                cells.append(cell)
            lines.append(f"| {text} | " + " | ".join(cells) + " |")
        lines.append("")
    return lines


def _num(x: float | str | None) -> float | None:
    if x is None or isinstance(x, str):
        return None
    return x


def write_results(
    result: ExperimentResult, out_dir: Path, metrics: list[str] | None = None
) -> Summary:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "experiment.json").write_text(result.spec.model_dump_json(indent=2))
    (out_dir / "results.json").write_text(result.model_dump_json())
    summary = summarize(result, metrics)
    (out_dir / "summary.json").write_text(summary.model_dump_json(indent=2))
    (out_dir / "report.md").write_text(render_markdown(summary))

    final_keys = sorted({k for r in result.runs for k in r.final})
    with (out_dir / "runs.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["arm", "seed", "digest", "runtime_seconds", *final_keys])
        for r in result.runs:
            w.writerow(
                [
                    r.arm,
                    r.seed,
                    r.digest,
                    r.runtime_seconds,
                    *(r.final.get(k, "") for k in final_keys),
                ]
            )
    daily_keys = sorted({k for r in result.runs for row in r.daily for k in row} - {"day"})
    with (out_dir / "daily.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["arm", "seed", "day", *daily_keys])
        for r in result.runs:
            for row in r.daily:
                w.writerow([r.arm, r.seed, int(row["day"]), *(row.get(k, "") for k in daily_keys)])
    return summary


def load_results(out_dir: Path) -> ExperimentResult:
    return ExperimentResult.model_validate(json.loads((out_dir / "results.json").read_text()))
