"""The `republic` command line.

republic run --citizens 20 --days 3 --seed 42 [--out runs/demo] [--government free]
republic benchmark [--citizens 100 --days 30]
republic benchmark-views [--citizens 30 --seconds 25 --call-seconds 1]
republic serve [--host 0.0.0.0 --port 8000]
republic replay runs/demo/snapshot.json --days 1
republic check-provider --provider ollama [--model llama3.2:3b]
republic estimate-minds --citizens 20 --model-share 0.5 [--seconds-per-call 20]
republic experiment list | show NAME | run NAME [--seeds 5 --days 60] | report DIR

Tier 3 provider: --provider mock|openai|ollama and --model, or set
COGNITION_PROVIDER / COGNITION_MODEL in the environment or .env.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from republic.cognition.factory import (
    PROVIDERS,
    ProviderConfigError,
    ProviderSettings,
    make_provider,
)
from republic.cognition.provider import (
    AllowedAction,
    CitizenContext,
    CognitionRequest,
    KnownPerson,
    parse_response,
)
from republic.experiments.cli import add_parser as add_experiment_parser
from republic.experiments.spec import set_path
from republic.simulation.config import (
    GOVERNMENTS,
    CognitionConfig,
    SimulationConfig,
    government_preset,
)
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
    print(
        f"  agreements       {m.get('agreements_made', 0):.0f} made, "
        f"{m.get('promises_kept', 0):.0f} promises kept, "
        f"{m.get('promises_broken', 0):.0f} broken "
        f"({m.get('promise_keep_rate', 0):.0%} kept), mean trust {m.get('mean_trust', 0):.2f}"
    )
    print(
        f"  government       {m.get('councils', 0):.0f} council(s), "
        f"{m.get('council_members', 0):.0f} members, {m.get('laws_in_force', 0):.0f} laws "
        f"in force, {m.get('votes_held', 0):.0f} votes, treasury {m.get('treasury', 0):.0f}"
    )
    cost = m.get("cognition_cost_micro_usd", 0) / 1e6
    calls = m.get("cognition_calls", 0)
    tokens = m.get("cognition_tokens", 0)
    print(
        f"  tier-3 calls     {calls:.0f} via {report.cognition_provider}, "
        f"{tokens:.0f} tokens, ${cost:.4f}"
    )
    if m.get("mind_questions", 0):
        print(
            f"  model minds      {m.get('model_minds', 0):.0f}; "
            f"{m['mind_questions']:.0f} questions, {m.get('mind_calls', 0):.0f} calls, "
            f"{m.get('mind_answers', 0):.0f} settled by the model, "
            f"{m.get('mind_fallbacks', 0):.0f} by the rules"
        )
    print(f"  invariant violations: {len(report.invariant_violations)}")
    for problem in report.invariant_violations[:10]:
        print(f"    - {problem}")
    print(f"  digest           {report.digest[:32]}...")
    print("  top events:")
    for k, v in sorted(report.events_by_type.items(), key=lambda kv: -kv[1])[:12]:
        print(f"    {k:<22} {v}")


def _cognition_config(args: argparse.Namespace) -> CognitionConfig:
    """Environment defaults first, then command-line flags."""
    cfg = CognitionConfig()
    ProviderSettings().apply_defaults(cfg)
    if args.provider:
        cfg.provider = args.provider
        if args.provider == "ollama":
            cfg.timeout_seconds = max(cfg.timeout_seconds, 60.0)
    if args.model:
        cfg.model = args.model
    return cfg


def _town_config(args: argparse.Namespace) -> SimulationConfig:
    """The town the flags describe. `--set` comes last, so it wins."""
    config = SimulationConfig(seed=args.seed, population=args.citizens)
    config.cognition = _cognition_config(args)
    config.institutions = government_preset(args.government)
    config.minds.model_share = getattr(args, "model_share", 0.0)
    config.minds.wait = getattr(args, "minds_wait", False)
    config.crime.enabled = getattr(args, "theft", False)
    config.advice.enabled = getattr(args, "advice", False)
    config.crime.jail = getattr(args, "jail", False)
    config.crime.executions = getattr(args, "executions", False)
    changes = getattr(args, "set", None) or []
    if not changes:
        return config
    data = config.model_dump(mode="json")
    for change in changes:
        path, _, text = change.partition("=")
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = text  # plain words need no quotes
        set_path(data, path.strip(), value)
    return SimulationConfig.model_validate(data)


def cmd_estimate_minds(args: argparse.Namespace) -> int:
    # Imported here because only this command needs it.
    from republic.minds.estimate import estimate_minds, print_estimate

    try:
        config = _town_config(args)
    except ValueError as exc:  # pydantic's validation errors are ValueErrors too
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not config.minds.any_at_start:
        print("error: nobody has a model mind; give --model-share", file=sys.stderr)
        return 2
    estimate = estimate_minds(config, args.days, args.seconds_per_call, args.at_once)
    if args.json:
        print(estimate.model_dump_json(indent=2))
    else:
        print_estimate(estimate)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    try:
        config = _town_config(args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    config.name = args.name
    if args.no_cognition:
        config.cognition.enabled = False
    if getattr(args, "no_housing", False):
        config.housing.enabled = False
    try:
        sim = Simulation.create(config)
    except ProviderConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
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


def cmd_benchmark_views(args: argparse.Namespace) -> int:
    # Imported here because it brings in the whole web server.
    from republic.api.view_benchmark import print_benchmark, run_view_benchmark

    report = run_view_benchmark(args.citizens, args.seconds, args.call_seconds, args.timeout)
    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        print_benchmark(report)
    return 1 if report.failures else 0


def cmd_replay(args: argparse.Namespace) -> int:
    sim = Simulation.from_snapshot_json(Path(args.snapshot).read_text())
    report = run_headless(sim, args.days * sim.clock.ticks_per_day, progress=True)
    _print_report(report)
    return 1 if report.invariant_violations else 0


def sample_request() -> CognitionRequest:
    """A made-up but realistic Tier 3 request, for checking a provider's setup."""
    return CognitionRequest(
        citizen_id="check",
        tick=0,
        trigger="destitute",
        situation="You are hungry, have no food and cannot afford to buy any.",
        context=CitizenContext(
            name="Mara Ellis",
            age=34,
            occupation="unemployed",
            personality={"agreeableness": 0.7, "ambition": 0.4, "honesty": 0.8},
            needs={"hunger": 71.0, "energy": 60.0, "social": 40.0, "health": 92.0},
            emotion={"valence": -0.4, "arousal": 0.5},
            balance=3,
            food=0,
            location="Town Square",
            time_of_day="09:15",
            beliefs=["price:food = 8 (learned 5h ago via observation)"],
            memories=["Tom Reyes shared bread with me last week."],
            known_people=[
                KnownPerson(
                    id="p1", name="Tom Reyes", relationship="friend", affinity=0.6, trust=0.7
                )
            ],
            goals=["Find steady work"],
        ),
        allowed_actions=[
            AllowedAction(id="a1", kind="visit", description="Go and talk to Tom Reyes at home"),
            AllowedAction(id="a2", kind="seek_job", description="Apply for a job at the farm"),
            AllowedAction(id="a3", kind="forage", description="Forage for wild food in the woods"),
        ],
    )


def cmd_check_provider(args: argparse.Namespace) -> int:
    cfg = _cognition_config(args)
    try:
        provider = make_provider(cfg)
    except ProviderConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    request = sample_request()
    print(f"Asking {provider.name} for one decision...")
    try:
        result = provider.decide(request)
        response = parse_response(result.raw_text)
    except Exception as exc:  # report any failure plainly; this is a setup check
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if response.action_id not in {a.id for a in request.allowed_actions}:
        print(f"error: model chose {response.action_id!r}, which was not offered", file=sys.stderr)
        return 1
    print(f"  choice     {response.action_id}")
    print(f"  rationale  {response.rationale}")
    print(f"  tokens     {result.tokens_in} in, {result.tokens_out} out")
    print(f"  cost       ${result.cost_micro_usd / 1e6:.6f}")
    print(f"  latency    {result.latency_ms} ms")
    print("OK")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("republic.api.app:create_app", factory=True, host=args.host, port=args.port)
    return 0


def _provider_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--provider", choices=PROVIDERS, help="Tier 3 provider (default: env)")
    parser.add_argument("--model", help="model name for openai or ollama")


def _minds_args(parser: argparse.ArgumentParser, share: float) -> None:
    parser.add_argument(
        "--model-share",
        type=float,
        default=share,
        help=f"share of the founders with a model mind (default {share:g})",
    )
    parser.add_argument(
        "--theft", action="store_true", help="people can steal (docs/SIMULATION_RULES.md §18)"
    )
    parser.add_argument(
        "--advice",
        action="store_true",
        help="people pass on what they learned, and children learn from their parents "
        "(docs/SIMULATION_RULES.md §22)",
    )
    parser.add_argument(
        "--jail", action="store_true", help="with --theft: a council may send thieves to jail"
    )
    parser.add_argument(
        "--executions",
        action="store_true",
        help="with --theft: a council may have thieves executed",
    )
    parser.add_argument(
        "--set",
        action="append",
        metavar="PATH=VALUE",
        help="any other config value, e.g. minds.cache_ticks=0 (may be repeated)",
    )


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
    run.add_argument("--no-housing", action="store_true", help="turn the housing market off")
    run.add_argument(
        "--government",
        choices=GOVERNMENTS,
        default="free",
        help="starting conditions for government (default: free, nobody rules yet)",
    )
    _minds_args(run, share=0.0)
    run.add_argument(
        "--minds-wait",
        action="store_true",
        help="ticks wait for model minds, up to the timeout (for real models in headless runs)",
    )
    _provider_args(run)
    run.add_argument("--json", action="store_true", help="print the report as JSON")
    run.add_argument("--quiet", action="store_true")
    run.set_defaults(func=cmd_run)

    bench = sub.add_parser("benchmark", help="100 citizens for 30 days (by default)")
    bench.add_argument("--citizens", type=int, default=100)
    bench.add_argument("--days", type=int, default=30)
    bench.add_argument("--seed", type=int, default=7)
    bench.add_argument("--out")
    bench.add_argument("--json", action="store_true")
    bench.add_argument("--no-housing", action="store_true", help="turn the housing market off")
    bench.add_argument("--government", choices=GOVERNMENTS, default="free")
    _provider_args(bench)
    bench.set_defaults(func=cmd_benchmark)

    views = sub.add_parser(
        "benchmark-views", help="time the inspector and tabs while a pretend model is slow"
    )
    views.add_argument("--citizens", type=int, default=30)
    views.add_argument("--seconds", type=float, default=25.0, help="how long to watch")
    views.add_argument("--call-seconds", type=float, default=1.0, help="time per model answer")
    views.add_argument("--timeout", type=float, default=20.0, help="cognition.timeout_seconds")
    views.add_argument("--json", action="store_true")
    views.set_defaults(func=cmd_benchmark_views)

    estimate = sub.add_parser(
        "estimate-minds", help="count the model calls a town with model minds would make"
    )
    estimate.add_argument("--citizens", type=int, default=20)
    estimate.add_argument("--days", type=int, default=5)
    estimate.add_argument("--seed", type=int, default=42)
    estimate.add_argument("--government", choices=GOVERNMENTS, default="free")
    estimate.add_argument("--seconds-per-call", type=float, default=20.0)
    estimate.add_argument("--at-once", type=int, default=1, help="calls the model runs in parallel")
    estimate.add_argument("--json", action="store_true")
    _minds_args(estimate, share=0.5)
    estimate.set_defaults(func=cmd_estimate_minds, provider="mock", model=None)

    check = sub.add_parser("check-provider", help="ask the Tier 3 provider one test question")
    _provider_args(check)
    check.set_defaults(func=cmd_check_provider)

    replay = sub.add_parser("replay", help="continue a saved snapshot headlessly")
    replay.add_argument("snapshot")
    replay.add_argument("--days", type=int, default=1)
    replay.set_defaults(func=cmd_replay)

    serve = sub.add_parser("serve", help="start the API and WebSocket server")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(func=cmd_serve)

    add_experiment_parser(sub)

    args = parser.parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    sys.exit(main())
