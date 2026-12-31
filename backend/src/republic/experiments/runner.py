"""Run an experiment: every arm on every seed, in parallel processes.

Each run is one simulation advanced day by day. At the start of a day the
arm's interventions for that day are applied; at the end of the day the
runner records the metrics and the event digest. With `branch_day`, each seed
first runs a shared history (the baseline's config) and every arm continues
from a snapshot of it.

Runs are independent, so they go to a pool of worker processes. A worker gets
the spec as JSON and returns its result as a plain dict (both cross the
process boundary by pickling). The engine is deterministic, so a run gives
the same result whichever process runs it.

Python notes: `ProcessPoolExecutor` is like a pool of Node worker threads,
except each worker is a separate Python process with its own memory, so
functions sent to it must be importable top-level functions.
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from republic.analytics.metrics import compute_metrics
from republic.analytics.minds import outcomes
from republic.cognition.factory import make_provider
from republic.events.models import Event, EventType
from republic.experiments import interventions
from republic.experiments.spec import Arm, ExperimentSpec, SetConfig, build_config, uses_model
from republic.housing.registry import is_house
from republic.rumours.outcome import PlantOutcome, outcome
from republic.rumours.tracking import holds
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.simulation.rng import RngStreams
from republic.simulation.runner import let_the_model_keep_up
from republic.simulation.state import WorldState


class SubjectOutcome(BaseModel):
    """How one followed founding citizen ended up in one run."""

    index: int
    citizen_id: str
    name: str
    alive: bool
    died_day: int | None = None
    balance: int
    # Share of the other living citizens with less money (0 = poorest, 1 = richest).
    wealth_rank: float | None = None
    promises_kept: int = 0
    promises_broken: int = 0
    thefts: int = 0


class RunResult(BaseModel):
    arm: str
    seed: int
    start_day: int
    days: int
    runtime_seconds: float
    provider: str
    digest: str
    # A digest of the run's history (events, without experiment markers) at
    # the end of each day (index = day - start_day). For branched runs it
    # starts at the branch point.
    daily_digests: list[str]
    # Metrics at the end of each day: the engine's metrics plus experiment ones.
    daily: list[dict[str, float]]
    final: dict[str, float]
    deaths_by_cause: dict[str, int]
    interventions: list[str]
    invariant_violations: list[str]
    subjects: list[SubjectOutcome] = []
    # How each of the spec's groups of founders ended up (analytics/minds.py).
    groups: dict[str, dict[str, float]] = {}
    # What became of the beliefs the arm planted, in the order they were planted.
    planted: list[PlantOutcome] = []


class ExperimentResult(BaseModel):
    spec: ExperimentSpec
    runs: list[RunResult]
    # Seeds that were asked for and left out, because it was stopped before every
    # arm had run on them (`spec.seeds` has only the others).
    unfinished_seeds: list[int] = []
    runtime_seconds: float
    workers: int

    def runs_of(self, arm: str) -> list[RunResult]:
        return sorted((r for r in self.runs if r.arm == arm), key=lambda r: r.seed)


class ExperimentError(ValueError):
    pass


MINUTES_PER_DAY = 24 * 60


def ticks_after(days: int, tick_minutes: int) -> int:
    """How many ticks until `days` whole days have passed.

    When the tick length does not divide a day, this is the first tick that
    starts at or after that moment: the one the engine plans the new day on.
    (Counting a fixed number of ticks per day would slip earlier every day.)

    Python note: `//` rounds down, so `-(-a // b)` divides and rounds up.
    """
    return -(-days * MINUTES_PER_DAY // tick_minutes)


def days_passed(sim: Simulation, tick: int, origin: int) -> int:
    """Whole days between the run's origin and `tick`."""
    return (tick - origin) * sim.clock.tick_minutes // MINUTES_PER_DAY


@dataclass
class _Start:
    """Who the founders were and what they started with (for experiment metrics)."""

    founders: list[str]
    start_balance: dict[str, int]

    def as_dict(self) -> dict[str, object]:
        return {"founders": self.founders, "start_balance": self.start_balance}


def experiment_metrics(sim: Simulation, start: _Start) -> dict[str, float]:
    """Outcome measures the engine's metrics leave out: survival of the
    founders, the worst-off, the poorest fifth at the start, and deaths by
    every cause."""
    alive = sim.alive
    balances = sorted(c.balance for c in alive)
    n = len(balances)
    founders_alive = sum(1 for cid in start.founders if sim.citizens[cid].alive)
    # The fifth of founders who started poorest (at least one person).
    by_start = sorted(start.founders, key=lambda cid: (start.start_balance[cid], cid))
    poorest = by_start[: max(1, len(by_start) // 5)]
    total = sum(balances)
    bottom = balances[: max(1, n // 5)] if n else []
    out = {
        "survival_rate": round(founders_alive / len(start.founders), 4) if start.founders else 0.0,
        "poorest_start_survival": round(
            sum(1 for cid in poorest if sim.citizens[cid].alive) / len(poorest), 4
        ),
        "worst_off_balance": float(balances[0]) if n else 0.0,
        "p10_balance": float(balances[n // 10]) if n else 0.0,
        "bottom_20_wealth_share": round(sum(bottom) / total, 4) if total > 0 else 0.0,
    }
    for cause, count in sorted(sim.state.demography.deaths_by_cause.items()):
        out["deaths_" + cause.replace(" ", "_")] = float(count)
    epidemic = sim.state.illness
    if epidemic.cases:
        out["ill"] = float(sum(c.illness is not None for c in alive))
        out["illness_cases"] = float(epidemic.cases)
    newcomers = [c for c in sim.state.citizens if c.arrived_tick is not None]
    if newcomers:
        here = [c for c in newcomers if c.alive]
        out["newcomers"] = float(len(newcomers))
        out["newcomers_alive"] = float(len(here))
        out["newcomers_working"] = float(sum(c.employer_id is not None for c in here))
        out["newcomers_housed"] = float(sum(is_house(sim, c.home_id) for c in here))
        out["newcomers_balance"] = round(sum(c.balance for c in here) / max(1, len(here)), 2)
    if sim.state.planted:
        # Not counting whoever it was planted in.
        told = {cid for p in sim.state.planted for cid in p.reached if cid != p.planted_in}
        out["planted_heard"] = float(len(told))
        out["planted_believed"] = float(
            sum(any(holds(c, p) for p in sim.state.planted) for c in alive)
        )
    return out


def _new_town(spec: ExperimentSpec, arm: Arm, seed: int) -> tuple[Simulation, _Start]:
    sim = Simulation.create(build_config(spec, arm, seed))
    founders = [c.id for c in sim.state.citizens]
    return sim, _Start(founders, {c.id: c.balance for c in sim.state.citizens})


def _start_of(sim: Simulation) -> _Start:
    alive = sim.alive
    return _Start([c.id for c in alive], {c.id: c.balance for c in alive})


def load_town(text: str, allow_models: bool = False) -> tuple[Simulation, list[str]]:
    """Load a saved town for an experiment. Unless models are allowed, Tier 3
    is switched to the free mock provider whatever the town used."""
    state = WorldState.model_validate_json(text)
    notes = []
    cog = state.config.cognition
    if cog.provider != "mock" and not allow_models:
        notes.append(f"Tier 3 switched from {cog.provider} to the mock provider")
        cog.provider = "mock"
        cog.model = None
        # What the town spent on that provider must not count against the free
        # mock: with the money budget used up, every Tier 3 decision would be
        # turned down.
        stats = state.cognition.stats
        stats.cost_micro_usd = 0
        stats.cost_today_micro_usd = 0
        stats.peak_call_micro_usd = 0
    return Simulation(state, make_provider(cog)), notes


def run_trunk(spec_json: str, seed: int) -> dict[str, object]:
    """The shared history of one seed up to `branch_day` (worker function)."""
    spec = ExperimentSpec.model_validate_json(spec_json)
    assert spec.branch_day is not None
    sim, start = _new_town(spec, spec.baseline, seed)
    sim.run(ticks_after(spec.branch_day, sim.clock.tick_minutes))
    return {
        "snapshot": sim.snapshot_json(),
        "founders": start.founders,
        "start_balance": start.start_balance,
        "origin_tick": 0,
    }


def run_arm(
    spec_json: str,
    arm_name: str,
    seed: int,
    trunk: dict[str, object] | None,
    allow_models: bool = False,
) -> dict[str, object]:
    """One arm on one seed (worker function). Returns `RunResult` as a dict.

    `trunk` is the town to continue from: the shared history up to
    `branch_day`, or the spec's snapshot (then `founders` are its living
    citizens and `origin_tick` the tick it was saved at).
    """
    spec = ExperimentSpec.model_validate_json(spec_json)
    arm = spec.arm(arm_name)
    started = time.perf_counter()
    done: list[str] = []
    if trunk is None:
        sim, start = _new_town(spec, arm, seed)
        origin = 0
    else:
        sim, notes = load_town(str(trunk["snapshot"]), allow_models)
        done.extend(f"day 0: {n}" for n in notes)
        origin = int(str(trunk.get("origin_tick", 0)))
        founders = trunk.get("founders")
        balances = trunk.get("start_balance")
        if isinstance(founders, list) and isinstance(balances, dict):
            start = _Start(
                [str(f) for f in founders], {str(k): int(v) for k, v in balances.items()}
            )
        else:
            start = _start_of(sim)
        if spec.reseed:
            # Fresh random streams: a different future from the same past.
            sim.rng = RngStreams(seed)
            done.append(f"day 0: random streams reseeded with {seed}")
        # The arm's own config from this point on.
        at = days_passed(sim, sim.clock.tick, origin)
        for path, value in arm.overrides.items():
            if trunk.get("origin_tick") == 0 and spec.baseline.overrides.get(path) == value:
                continue  # already part of the shared history
            change = SetConfig(day=at, path=path, value=value)
            done.append(f"day {at}: {interventions.apply(sim, change, start.founders)}")

    kept: dict[str, int] = {}
    broken: dict[str, int] = {}

    def count_promises(e: Event) -> None:
        if e.type in (EventType.PROMISE_KEPT, EventType.PROMISE_BROKEN) and e.actor_ids:
            tally = kept if e.type == EventType.PROMISE_KEPT else broken
            tally[e.actor_ids[0]] = tally.get(e.actor_ids[0], 0) + 1

    sim.log.add_sink(count_promises)

    # A digest of what happened, for finding the day two runs part ways. It
    # leaves out the experiment's own intervention events and event numbers,
    # so an arm differs from the baseline only once the town itself does.
    history = [hashlib.sha256(b"history").hexdigest()]

    def hash_history(e: Event) -> None:
        if e.type == EventType.INTERVENTION:
            return
        payload = e.model_dump_json(exclude={"seq"}).encode()
        history[0] = hashlib.sha256(history[0].encode() + payload).hexdigest()

    sim.log.add_sink(hash_history)
    # Days of this run, counted from its origin (tick 0, or the snapshot's tick).
    start_day = days_passed(sim, sim.clock.tick, origin)
    pending = sorted(arm.interventions, key=lambda iv: iv.day)
    daily: list[dict[str, float]] = []
    digests: list[str] = []
    violations: list[str] = []
    for day in range(start_day, spec.days):
        while pending and pending[0].day <= day:
            iv = pending.pop(0)
            done.append(f"day {day}: {interventions.apply(sim, iv, start.founders)}")
        day_ends = origin + ticks_after(day + 1, sim.clock.tick_minutes)
        while sim.clock.tick < day_ends:
            tick_began = time.monotonic()
            sim.step()
            let_the_model_keep_up(sim, tick_began)
        violations.extend(f"day {day}: {p}" for p in check_invariants(sim))
        row = {**compute_metrics(sim), **experiment_metrics(sim, start)}
        row["day"] = float(day + 1)  # days completed
        daily.append(row)
        digests.append(history[0])

    subjects = []
    for index in spec.subjects:
        if index >= len(start.founders):
            continue
        c = sim.citizens[start.founders[index]]
        others = [o.balance for o in sim.alive if o.id != c.id]
        subjects.append(
            SubjectOutcome(
                index=index,
                citizen_id=c.id,
                name=c.name,
                alive=c.alive,
                died_day=(
                    days_passed(sim, c.died_tick, origin) if c.died_tick is not None else None
                ),
                balance=c.balance,
                wealth_rank=(
                    round(sum(1 for b in others if b < c.balance) / len(others), 4)
                    if c.alive and others
                    else None
                ),
                promises_kept=kept.get(c.id, 0),
                promises_broken=broken.get(c.id, 0),
                thefts=c.thefts,
            )
        )
    result = RunResult(
        arm=arm.name,
        seed=seed,
        start_day=start_day,
        days=spec.days - start_day,
        runtime_seconds=round(time.perf_counter() - started, 2),
        provider=sim.cognition.provider.name,
        digest=sim.digest,
        daily_digests=digests,
        daily=daily,
        final=daily[-1] if daily else {},
        deaths_by_cause=dict(sorted(sim.state.demography.deaths_by_cause.items())),
        interventions=done,
        invariant_violations=violations[:50],
        subjects=subjects,
        groups={
            name: outcomes(
                sim, [sim.citizens[start.founders[i]] for i in members if i < len(start.founders)]
            )
            for name, members in spec.groups.items()
        },
        planted=[outcome(sim, p) for p in sim.state.planted],
    )
    return result.model_dump(mode="json")


def default_workers() -> int:
    return max(1, min(4, os.cpu_count() or 1))


def run_experiment(
    spec: ExperimentSpec,
    workers: int | None = None,
    allow_models: bool = False,
    on_done: Callable[[RunResult], None] | None = None,
) -> ExperimentResult:
    """Run every arm on every seed. `workers=1` runs everything in this process."""
    asking = uses_model(spec)
    if asking and not allow_models:
        raise ExperimentError(
            f"arm(s) {', '.join(asking)} ask for a real model; batch runs use the free mock "
            "provider unless you allow models explicitly"
        )
    workers = workers or default_workers()
    spec_json = spec.model_dump_json()
    started = time.perf_counter()
    results: list[RunResult] = []

    def collect(data: dict[str, object]) -> None:
        r = RunResult.model_validate(data)
        results.append(r)
        if on_done is not None:
            on_done(r)

    trunks: dict[int, dict[str, object]] = {}
    if spec.snapshot is not None:
        text = Path(spec.snapshot).read_text()
        # Only to see who lives there and when it was saved. Without permission
        # to use models this must not try to set one up (it may need an API key).
        sim, _ = load_town(text, allow_models)
        saved = {"snapshot": text, "origin_tick": sim.clock.tick, **_start_of(sim).as_dict()}
        trunks = dict.fromkeys(spec.seeds, saved)
    if workers == 1:
        if spec.branch_day is not None:
            trunks = {seed: run_trunk(spec_json, seed) for seed in spec.seeds}
        for seed in spec.seeds:
            for arm in spec.arms:
                collect(run_arm(spec_json, arm.name, seed, trunks.get(seed), allow_models))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            if spec.branch_day is not None:
                futures = {pool.submit(run_trunk, spec_json, s): s for s in spec.seeds}
                for f in as_completed(futures):
                    trunks[futures[f]] = f.result()
            jobs = [
                pool.submit(run_arm, spec_json, arm.name, seed, trunks.get(seed), allow_models)
                for seed in spec.seeds
                for arm in spec.arms
            ]
            for f in as_completed(jobs):
                collect(f.result())
    order = {a.name: i for i, a in enumerate(spec.arms)}
    results.sort(key=lambda r: (order[r.arm], r.seed))
    return ExperimentResult(
        spec=spec,
        runs=results,
        runtime_seconds=round(time.perf_counter() - started, 2),
        workers=workers,
    )
