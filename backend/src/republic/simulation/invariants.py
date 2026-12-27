"""Invariant checks. An empty list means the world is consistent."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.economy.ledger import RESOURCES, AccountHolder

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def check_invariants(sim: Simulation) -> list[str]:
    problems: list[str] = []
    state = sim.state
    totals = sim.ledger.totals
    holders: list[AccountHolder] = [*state.citizens, *state.businesses]

    money = sum(h.balance for h in holders)
    if money != totals.genesis_money:
        problems.append(f"money supply {money} != genesis {totals.genesis_money}")
    for res in RESOURCES:
        current = sum(h.inventory.get(res, 0) for h in holders)
        expected = (
            totals.genesis_resources.get(res, 0)
            + totals.produced.get(res, 0)
            - totals.consumed.get(res, 0)
        )
        if current != expected:
            problems.append(f"{res}: holdings {current} != ledger {expected}")
    for h in holders:
        if h.balance < 0:
            problems.append(f"{h.id} has negative balance {h.balance}")
        for res, qty in h.inventory.items():
            if qty < 0:
                problems.append(f"{h.id} has negative {res} {qty}")

    grid = state.town.grid
    for c in state.citizens:
        x, y = c.position
        if not grid.in_bounds(x, y):
            problems.append(f"{c.name} is out of bounds at {c.position}")
        elif not grid.passable(x, y):
            problems.append(f"{c.name} stands on impassable tile {c.position}")
        if c.employer_id is not None:
            biz = sim.businesses.get(c.employer_id)
            if biz is None or c.id not in biz.member_ids:
                problems.append(f"{c.name} employment record is inconsistent")
        for need in ("hunger", "energy", "social", "health", "purpose"):
            v = getattr(c.needs, need)
            if not 0.0 <= v <= 100.0:
                problems.append(f"{c.name} {need} out of range: {v}")
    for b in state.businesses:
        for cid in b.member_ids:
            if sim.citizens[cid].employer_id != b.id:
                problems.append(f"{b.name} lists {cid} who works elsewhere")
        if len(b.member_ids) != len(dict.fromkeys(b.member_ids)):
            problems.append(f"{b.name} lists an employee twice")
    for d in state.deposits:
        if d.amount < -1e-9:
            problems.append(f"deposit {d.resource} is negative")
    return problems
