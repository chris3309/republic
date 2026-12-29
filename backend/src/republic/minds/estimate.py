"""How many calls a town with model minds would make, and how long they take.

Runs the town on the mock provider, which answers every question the way a
model could, and counts the questions by kind for each simulated day. Nothing
is sent to a model. The real number will differ, because a model decides
differently and its town lives through different days.
"""

from __future__ import annotations

from pydantic import BaseModel

from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation

LINES = "dialogue"


class KindEstimate(BaseModel):
    kind: str
    label: str
    calls_per_day: float
    busiest_day: int  # calls on the day with the most of them
    reused_per_day: float  # answered from the situation cache


class MindsEstimate(BaseModel):
    days: int
    population: int
    model_minds: int  # founders
    seconds_per_call: float
    at_once: int
    kinds: list[KindEstimate]
    calls_per_day: float
    busiest_day: int
    # Time the model needs for one simulated day, and per tick of it.
    seconds_per_day: float
    seconds_per_tick: float
    # Calls asked for at 06:00, when plans for the day are made (average).
    calls_at_dawn: float
    waits: bool  # `minds.wait`
    # Lines a day that model minds say by the rules, because the model would need
    # longer for one than a tick waits (`minds.dialogue_seconds`).
    lines_by_rules: float


def estimate_minds(
    config: SimulationConfig, days: int, seconds_per_call: float, at_once: int = 1
) -> MindsEstimate:
    config = config.model_copy(deep=True)
    waits = config.minds.wait
    speaks = waits or seconds_per_call <= config.minds.dialogue_seconds
    config.cognition.enabled = True
    config.cognition.provider = "mock"
    config.cognition.model = None
    config.minds.wait = True  # every question gets its answer
    sim = Simulation.create(config)
    founders = sum(1 for c in sim.state.citizens if c.mind == "model")
    # The mock does not talk, but every line a model mind says is one it would
    # have written, up to the daily limit.
    line_limit = config.conversation.model_turns_per_day
    daily: list[dict[str, int]] = []
    dawn = unspoken = 0

    def counts() -> dict[str, int]:
        return {k: s.calls for k, s in sim.state.minds.kinds.items()}

    for _ in range(days):
        before, lines = counts(), sim.state.minds.lines
        sim.step()  # 06:00
        dawn += sum(counts().values()) - sum(before.values())
        sim.run(sim.clock.ticks_per_day - 1)
        today = {k: n - before.get(k, 0) for k, n in counts().items()}
        spoken = min(line_limit, sim.state.minds.lines - lines)
        today[LINES] = spoken if speaks else 0
        unspoken += 0 if speaks else spoken
        daily.append(today)
    kinds = []
    for name in [*sim.minds.kinds, LINES]:
        calls = [d.get(name, 0) for d in daily]
        stats = sim.state.minds.kinds.get(name)
        if not sum(calls) and stats is None:
            continue
        kinds.append(
            KindEstimate(
                kind=name,
                label="Lines in conversation" if name == LINES else sim.minds.kinds[name].label,
                calls_per_day=round(sum(calls) / days, 2),
                busiest_day=max(calls),
                reused_per_day=round(stats.cache / days, 2) if stats is not None else 0.0,
            )
        )
    kinds.sort(key=lambda k: (-k.calls_per_day, k.kind))
    per_day = sum(sum(d.values()) for d in daily) / days
    seconds = per_day * seconds_per_call / at_once
    return MindsEstimate(
        days=days,
        population=config.population,
        model_minds=founders,
        seconds_per_call=seconds_per_call,
        at_once=at_once,
        kinds=kinds,
        calls_per_day=round(per_day, 1),
        busiest_day=max(sum(d.values()) for d in daily),
        seconds_per_day=round(seconds, 1),
        seconds_per_tick=round(seconds / sim.clock.ticks_per_day, 2),
        calls_at_dawn=round(dawn / days, 1),
        waits=waits,
        lines_by_rules=round(unspoken / days, 1),
    )


def in_time(seconds: float) -> str:
    if seconds < 90:
        return f"{seconds:.0f} s"
    if seconds < 90 * 60:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"


def print_estimate(e: MindsEstimate) -> None:
    print(
        f"{e.population} citizens, {e.model_minds} with a model mind, "
        f"{e.days} days on the mock provider"
    )
    print()
    print(f"  {'Decision':<26}{'calls/day':>10}{'busiest':>9}{'reused/day':>12}")
    for k in e.kinds:
        print(f"  {k.label:<26}{k.calls_per_day:>10.1f}{k.busiest_day:>9}{k.reused_per_day:>12.1f}")
    print(f"  {'All':<26}{e.calls_per_day:>10.1f}{e.busiest_day:>9}")
    print()
    several = "" if e.at_once == 1 else f", {e.at_once} at once"
    print(f"At {e.seconds_per_call:g} s per call{several}:")
    print(f"  one simulated day takes the model {in_time(e.seconds_per_day)}")
    print(
        f"  the questions asked at 06:00 (about {e.calls_at_dawn:.0f}) take "
        f"{in_time(e.calls_at_dawn * e.seconds_per_call / e.at_once)}"
    )
    if e.waits:
        print("  each tick waits for its answers, so those hold up the town at 06:00")
        return
    print(
        f"  the town slows down by itself for that, to one tick every "
        f"{in_time(e.seconds_per_tick)} or so on average"
    )
    if e.lines_by_rules:
        print(
            f"  about {e.lines_by_rules:.0f} lines a day are spoken by the rules: the model is too "
            "slow for talk, unless the town waits for it (--minds-wait)"
        )
