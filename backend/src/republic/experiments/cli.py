"""`republic experiment ...` commands.

republic experiment list
republic experiment show ring_of_gyges            # the preset as JSON, to copy and edit
republic experiment run ring_of_gyges [--seeds 5 --days 60 --citizens 40 --workers 4]
republic experiment run my_experiment.json --out runs/mine
republic experiment run great_reset --from runs/demo/snapshot.json --reseed
republic experiment report runs/experiments/ring_of_gyges-20261228-1015 [--metrics gini,population]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from pydantic import ValidationError

from republic.experiments.presets import PRESETS, preset
from republic.experiments.report import load_results, render_markdown, summarize, write_results
from republic.experiments.runner import (
    ExperimentError,
    RunResult,
    default_workers,
    run_experiment,
)
from republic.experiments.spec import ExperimentSpec


def load_spec(name_or_path: str) -> ExperimentSpec:
    path = Path(name_or_path)
    if path.suffix == ".json" or path.exists():
        return ExperimentSpec.model_validate_json(path.read_text())
    return preset(name_or_path)


def cmd_list(args: argparse.Namespace) -> int:
    for name, make in PRESETS.items():
        spec = make()
        arms = ", ".join(a.name for a in spec.arms)
        print(f"{name:<18} {spec.title}: {spec.question}")
        print(f"{'':<18} arms: {arms}")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    try:
        spec = load_spec(args.experiment)
    except (KeyError, ValidationError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(spec.model_dump_json(indent=2, exclude_defaults=False))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    try:
        spec = load_spec(args.experiment)
        changes: dict[str, object] = {}
        if args.seeds is not None:
            changes["seeds"] = list(range(1, args.seeds + 1))
        if args.seed_list:
            changes["seeds"] = [int(s) for s in args.seed_list.split(",") if s.strip()]
        if args.days is not None:
            changes["days"] = args.days
        if args.citizens is not None:
            changes["population"] = args.citizens
        if args.snapshot:
            changes["snapshot"] = args.snapshot
            changes["reseed"] = args.reseed
        if args.arms:
            keep = [a.strip() for a in args.arms.split(",")]
            changes["arms"] = [a for a in spec.arms if a.name in keep or a is spec.baseline]
        if changes:
            spec = ExperimentSpec.model_validate({**spec.model_dump(), **changes})
    except (KeyError, ValidationError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    out = (
        Path(args.out)
        if args.out
        else Path("runs") / "experiments" / f"{spec.name}-{time.strftime('%Y%m%d-%H%M%S')}"
    )
    workers = args.workers or default_workers()
    total = len(spec.arms) * len(spec.seeds)
    print(
        f"{spec.title or spec.name}: {len(spec.arms)} arms x {len(spec.seeds)} seeds, "
        f"{spec.population} citizens, {spec.days} days, {workers} worker(s)",
        flush=True,
    )
    finished = 0

    def progress(r: RunResult) -> None:
        nonlocal finished
        finished += 1
        if args.quiet:
            return
        f = r.final
        print(
            f"  [{finished}/{total}] {r.arm:<18} seed {r.seed:<4} "
            f"pop {f.get('population', 0):>4.0f}  gini {f.get('gini', 0):.2f}  "
            f"starved {f.get('deaths_starvation', 0):>3.0f}  ({r.runtime_seconds:.0f}s)",
            flush=True,
        )

    try:
        result = run_experiment(
            spec, workers=workers, allow_models=args.allow_models, on_done=progress
        )
    except (ExperimentError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    metrics = args.metrics.split(",") if args.metrics else None
    summary = write_results(result, out, metrics)
    if not args.quiet:
        print()
        print(render_markdown(summary))
    print(f"Wrote report.md, summary.json, runs.csv, daily.csv and results.json to {out}/")
    violations = sum(a.invariant_violations for a in summary.arms)
    return 1 if violations else 0


def cmd_report(args: argparse.Namespace) -> int:
    out = Path(args.results)
    try:
        result = load_results(out)
    except (OSError, ValidationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    metrics = args.metrics.split(",") if args.metrics else None
    summary = write_results(result, out, metrics) if args.write else summarize(result, metrics)
    print(render_markdown(summary))
    return 0


def add_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    exp = sub.add_parser(
        "experiment", help="run experiments: many seeds, a baseline and variants, a report"
    )
    esub = exp.add_subparsers(dest="experiment_command", required=True)

    ls = esub.add_parser("list", help="list the preset experiments")
    ls.set_defaults(func=cmd_list)

    show = esub.add_parser("show", help="print an experiment as JSON")
    show.add_argument("experiment", help="preset name or path to a spec .json")
    show.set_defaults(func=cmd_show)

    run = esub.add_parser("run", help="run an experiment and write its report")
    run.add_argument("experiment", help="preset name or path to a spec .json")
    run.add_argument("--seeds", type=int, help="run seeds 1..N")
    run.add_argument("--seed-list", help="comma-separated seeds, e.g. 3,7,11")
    run.add_argument("--days", type=int)
    run.add_argument("--citizens", type=int)
    run.add_argument("--arms", help="only these arms (comma-separated); the baseline always runs")
    run.add_argument("--from", dest="snapshot", help="start every arm from this snapshot file")
    run.add_argument(
        "--reseed", action="store_true", help="with --from: give each seed fresh random streams"
    )
    run.add_argument("--workers", type=int, help="parallel processes (default: up to 4)")
    run.add_argument("--out", help="results directory (default: runs/experiments/NAME-TIME)")
    run.add_argument("--metrics", help="metrics for the report (comma-separated)")
    run.add_argument(
        "--allow-models",
        action="store_true",
        help="let arms use a real Tier 3 model (default: always the free mock provider)",
    )
    run.add_argument("--quiet", action="store_true")
    run.set_defaults(func=cmd_run)

    rep = esub.add_parser("report", help="show the report of finished results again")
    rep.add_argument("results", help="a results directory written by `experiment run`")
    rep.add_argument("--metrics", help="metrics for the report (comma-separated)")
    rep.add_argument("--write", action="store_true", help="rewrite report.md and summary.json too")
    rep.set_defaults(func=cmd_report)
