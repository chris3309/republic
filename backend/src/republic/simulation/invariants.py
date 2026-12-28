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
    problems.extend(_business_problems(sim))
    problems.extend(_family_problems(sim))
    for d in state.deposits:
        if d.amount < -1e-9:
            problems.append(f"deposit {d.resource} is negative")
    return problems


def _business_problems(sim: Simulation) -> list[str]:
    problems: list[str] = []
    seen_sites: dict[str, str] = {}
    for b in sim.state.businesses:
        loc = sim.locations.get(b.location_id)
        if b.is_open:
            if loc is None or loc.business_id != b.id:
                problems.append(f"{b.name} is not recorded at its premises")
            if b.location_id in seen_sites:
                problems.append(f"{b.name} shares premises with {seen_sites[b.location_id]}")
            seen_sites[b.location_id] = b.name
            if b.owner_id is not None and b.owner_id not in sim.citizens:
                problems.append(f"{b.name} has an unknown owner")
            if any(v <= 0 for v in b.arrears.values()):
                problems.append(f"{b.name} records non-positive arrears")
        else:
            if b.member_ids:
                problems.append(f"closed {b.name} still has staff")
            if b.owner_id is not None and (b.balance != 0 or any(b.inventory.values())):
                problems.append(f"closed {b.name} still holds money or stock")
            if loc is not None and loc.business_id == b.id:
                problems.append(f"closed {b.name} still occupies its premises")
            if b in sim.open_businesses:
                problems.append(f"closed {b.name} is listed as open")
    for loc in sim.state.town.locations:
        if loc.business_id is not None:
            biz = sim.businesses.get(loc.business_id)
            if biz is None or not biz.is_open or biz.location_id != loc.id:
                problems.append(f"{loc.name} points to a business that is not there")
    return problems


def _family_problems(sim: Simulation) -> list[str]:
    problems: list[str] = []
    citizens = sim.citizens
    for c in sim.state.citizens:
        if c.partner_id is not None:
            p = citizens.get(c.partner_id)
            if p is None or p.partner_id != c.id:
                problems.append(f"{c.name}'s partnership is one-sided")
            elif not (c.alive and p.alive):
                problems.append(f"{c.name} is partnered with someone who is not alive")
            elif not (c.is_adult and p.is_adult):
                problems.append(f"{c.name} is in a partnership involving a minor")
        for rel in c.relationships.values():
            if rel.attachment > 0.0 and not c.is_adult:
                problems.append(f"{c.name} is a minor with attachment to {rel.target_id}")
            if rel.is_partner and rel.target_id != c.partner_id:
                problems.append(f"{c.name} has a stale partner flag")
        for pid in c.parent_ids:
            parent = citizens.get(pid)
            if parent is None or c.id not in parent.children_ids:
                problems.append(f"{c.name}'s parent record is inconsistent")
        for kid in c.children_ids:
            child = citizens.get(kid)
            if child is None or c.id not in child.parent_ids:
                problems.append(f"{c.name}'s child record is inconsistent")
        if c.alive and not c.is_adult and c.employer_id is not None:
            problems.append(f"{c.name} is a minor with a job")
    for preg in sim.state.pregnancies:
        if len(preg.parent_ids) != 2 or preg.parent_ids[0] == preg.parent_ids[1]:
            problems.append(f"pregnancy {preg.id} does not have two parents")
        if preg.due_tick <= preg.conceived_tick:
            problems.append(f"pregnancy {preg.id} is due before it began")
    return problems
