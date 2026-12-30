"""How citizens with a model mind fare next to those who go by the rules, and
how well the model keeps up with the questions put to it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel

from republic.agents.citizen import Citizen
from republic.minds.assignment import in_use
from republic.minds.desk import LATE, QUEUE_FULL

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

KNOWN = 0.05  # familiarity from which someone's trust counts
# Reasons that mean the model is too slow for the town.
TOO_SLOW = (LATE, QUEUE_FULL, "timeout")


class MindGroup(BaseModel):
    """Everyone who has, or had when they died, the same kind of mind."""

    mind: str
    people: int  # ever
    outcomes: dict[str, float]


class QueueKind(BaseModel):
    """How the questions of one kind were settled over the whole run."""

    kind: str
    label: str
    waiting: int
    asked: int
    calls: int
    model: int
    cache: int
    late: int
    fallback: dict[str, int]  # by reason, late ones included
    mean_latency_ms: int


class MindOverview(BaseModel):
    in_use: bool
    waits: bool  # whether ticks wait for the model's answers
    groups: list[MindGroup]
    waiting: int  # questions the model still has to answer
    asked: int
    done: int  # settled by the model, or by an earlier answer of its
    late: int
    fallbacks: int  # settled by the rules, late ones included
    # Of the last day: decisions settled, and those the model was too slow for.
    lately: int
    lately_too_slow: int
    kinds: list[QueueKind]
    lines: int  # said by model minds in conversation
    lines_by_model: int


def outcomes(sim: Simulation, people: list[Citizen]) -> dict[str, float]:
    """How a group of citizens is doing. Averages are over its living adults."""
    alive = [c for c in people if c.alive]
    adults = [c for c in alive if c.is_adult]
    wealth = sorted(c.balance for c in adults)
    # Trust and affection others have for them, from everyone alive who knows them.
    trust = [
        r.trust
        for c in adults
        for o in sim.alive
        if (r := o.relationships.get(c.id)) is not None and r.familiarity > KNOWN
    ]
    friends = sum(1 for c in adults for r in c.relationships.values() if r.label == "friend")
    seats = [cid for council in sim.state.institutions for cid in council.member_ids]

    def mean(total: float, n: int) -> float:
        return round(total / n, 4) if n else 0.0

    # Python note: dict.fromkeys keeps each child once, in order.
    children = dict.fromkeys(child for c in people for child in c.children_ids)
    return {
        "alive": float(len(alive)),
        "adults": float(len(adults)),
        "alive_share": mean(len(alive), len(people)),
        "mean_wealth": mean(sum(wealth), len(wealth)),
        "median_wealth": float(wealth[len(wealth) // 2]) if wealth else 0.0,
        "trust_received": mean(sum(trust), len(trust)),
        "promises_kept": float(sum(c.promises_kept for c in people)),
        "promises_broken": float(sum(c.promises_broken for c in people)),
        "businesses_founded": float(sum(c.ventures_founded for c in people)),
        "businesses_failed": float(sum(c.ventures_failed for c in people)),
        "with_partner": float(sum(1 for c in adults if c.partner_id is not None)),
        "children": float(len(children)),
        "friends_each": mean(friends, len(adults)),
        "council_seats": float(sum(1 for c in adults if c.id in seats)),
        "thefts": float(sum(c.thefts for c in people)),
        "model_calls": float(sum(c.model_calls for c in people)),
        "model_fallbacks": float(sum(c.model_fallbacks for c in people)),
    }


def mind_overview(sim: Simulation) -> MindOverview:
    state = sim.state.minds
    groups = []
    for mind in ("rules", "model"):
        people = [c for c in sim.state.citizens if c.mind == mind]
        groups.append(MindGroup(mind=mind, people=len(people), outcomes=outcomes(sim, people)))
    kinds = []
    for name, spec in sim.minds.kinds.items():
        stats = state.kinds.get(name)
        if stats is None:
            continue
        answered = (
            stats.model + stats.fallback.get("invalid", 0) + stats.fallback.get("outdated", 0)
        )
        kinds.append(
            QueueKind(
                kind=name,
                label=spec.label,
                waiting=sum(1 for w in state.waiting if w.request.kind == name),
                asked=stats.asked,
                calls=stats.calls,
                model=stats.model,
                cache=stats.cache,
                late=stats.fallback.get(LATE, 0),
                fallback=dict(sorted(stats.fallback.items())),
                mean_latency_ms=stats.latency_ms // answered if answered else 0,
            )
        )
    since = sim.clock.tick - sim.clock.ticks_per_day
    lately = [d for c in sim.state.citizens for d in c.mind_log if d.tick >= since]
    return MindOverview(
        in_use=in_use(sim),
        waits=sim.cfg.minds.wait,
        groups=groups,
        waiting=len(state.waiting),
        asked=sum(k.asked for k in kinds),
        done=sum(k.model + k.cache for k in kinds),
        late=sum(k.late for k in kinds),
        fallbacks=sum(n for k in kinds for n in k.fallback.values()),
        lately=len(lately),
        lately_too_slow=sum(1 for d in lately if d.reason in TOO_SLOW),
        kinds=kinds,
        lines=state.lines,
        lines_by_model=state.lines_by_model,
    )
