"""The `republic` command line.

republic run --citizens 20 --days 3 --seed 42 [--out runs/demo]
republic benchmark [--citizens 100 --days 30]
republic serve [--host 0.0.0.0 --port 8000]
republic replay runs/demo/snapshot.json --days 1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.runner import RunReport, run_headless


def _print_report(report: RunReport) -> None:
    m = report.final_metrics
    print()
    print(f"Simulation {report.simulation_id} (seed {report.seed})")
    print(f"  ticks            {report.ticks} ({report.days} days)")
    print(f"  runtime          {report.runtime_seconds:.2f}s ({report.ticks_per_second} ticks/s)")
    print(f"  population       {report.population_start} -> {report.population_end}")
    print(f"  events           {report.event_count}")
    print(f"  transactions     {report.transaction_count}")
    print(f"  money supply     {m.get('money_supply', 0):.0f} credits")
    unemployed = m.get("unemployment_rate", 0)
    print(f"  employed         {m.get('employed', 0):.0f} ({unemployed:.0%} unemployed)")
    print(f"  avg daily wage   {m.get('average_daily_wage', 0):.0f}")
    print(f"  food price       {m.get('food_price', 0):.0f}")
    print(f"  food per capita  {m.get('food_per_capita', 0):.1f}")
    print(f"  gini (wealth)    {m.get('gini', 0):.3f}")
    print(f"  friendships      {m.get('friendships', 0):.0f}")
    print(f"  tier-3 calls     {m.get('cognition_calls', 0):.0f} (mock provider, cost 0)")
    print(f"  invariant violations: {len(report.invariant_violations)}")
    for problem in report.invariant_violations[:10]:
        print(f"    - {problem}")
    print(f"  digest           {report.digest[:32]}...")
    print("  top events:")
    for k, v in sorted(report.events_by_type.items(), key=lambda kv: -kv[1])[:12]:
        print(f"    {k:<22} {v}")


def cmd_run(args: argparse.Namespace) -> int:
    config = SimulationConfig(seed=args.seed, population=args.citizens, name=args.name)
    if args.no_cognition:
        config.cognition.enabled = False
    sim = Simulation.create(config)
    out = Path(args.out) if args.out else None
    report = run_headless(sim, args.days * config.ticks_per_day, out, progress=not args.quiet)
    if args.json:
        print(json.dumps(report.model_dump(), indent=2))
    else:
        _print_report(report)
        if out:
            print(f"\nWrote events, transactions, snapshot and report to {out}/")
    return 1 if report.invariant_violations else 0


def cmd_benchmark(args: argparse.Namespace) -> int:
    args.name = "Benchmark"
    args.json = args.json
    args.quiet = False
    args.no_cognition = False
    return cmd_run(args)


def cmd_replay(args: argparse.Namespace) -> int:
    sim = Simulation.from_snapshot_json(Path(args.snapshot).read_text())
    report = run_headless(sim, args.days * sim.clock.ticks_per_day, progress=True)
    _print_report(report)
    return 1 if report.invariant_violations else 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("republic.api.app:create_app", factory=True, host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="republic", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run a headless simulation")
    run.add_argument("--citizens", type=int, default=20)
    run.add_argument("--days", type=int, default=3)
    run.add_argument("--seed", type=int, default=42)
    run.add_argument("--name", default="Republic")
    run.add_argument("--out", help="directory for events.jsonl, transactions.jsonl, snapshot")
    run.add_argument("--no-cognition", action="store_true", help="disable Tier 3 entirely")
    run.add_argument("--json", action="store_true", help="print the report as JSON")
    run.add_argument("--quiet", action="store_true")
    run.set_defaults(func=cmd_run)

    bench = sub.add_parser("benchmark", help="100 citizens for 30 days (by default)")
    bench.add_argument("--citizens", type=int, default=100)
    bench.add_argument("--days", type=int, default=30)
    bench.add_argument("--seed", type=int, default=7)
    bench.add_argument("--out")
    bench.add_argument("--json", action="store_true")
    bench.set_defaults(func=cmd_benchmark)

    replay = sub.add_parser("replay", help="continue a saved snapshot headlessly")
    replay.add_argument("snapshot")
    replay.add_argument("--days", type=int, default=1)
    replay.set_defaults(func=cmd_replay)

    serve = sub.add_parser("serve", help="start the API and WebSocket server")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    sys.exit(main())
