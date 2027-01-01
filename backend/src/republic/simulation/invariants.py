"""Invariant checks. An empty list means the world is consistent."""

from __future__ import annotations

from itertools import pairwise
from typing import TYPE_CHECKING

from republic.agents.citizen import GoalKind, GoalStatus, IntentionKind, StepStatus
from republic.agents.insight_choices import key
from republic.economy.ledger import RESOURCES, AccountHolder
from republic.housing.registry import (
    adult_residents,
    housing_on,
    is_house,
    owner_lives_in,
    shelter_id,
)
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def check_invariants(sim: Simulation) -> list[str]:
    problems: list[str] = []
    state = sim.state
    totals = sim.ledger.totals
    holders: list[AccountHolder] = [*state.citizens, *state.businesses, *state.institutions]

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
    problems.extend(_agreement_problems(sim))
    if housing_on(sim):
        problems.extend(_housing_problems(sim))
    problems.extend(_civic_problems(sim))
    problems.extend(_goal_problems(sim))
    problems.extend(_plan_problems(sim))
    problems.extend(_reflection_problems(sim))
    problems.extend(_crime_problems(sim))
    problems.extend(_illness_problems(sim))
    for d in state.deposits:
        if d.amount < -1e-9:
            problems.append(f"deposit {d.resource} is negative")
    return problems


def _illness_problems(sim: Simulation) -> list[str]:
    stats = sim.state.illness
    ill = [c for c in sim.state.citizens if c.illness is not None]
    problems = [f"{c.name} is dead and still ill" for c in ill if not c.alive]
    if stats.cases != stats.recovered + stats.died + len(ill):
        problems.append(
            f"{stats.cases} fell ill, but {stats.recovered} recovered, {stats.died} died "
            f"and {len(ill)} are ill"
        )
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


def _housing_problems(sim: Simulation) -> list[str]:
    problems: list[str] = []
    houses = [loc.id for loc in sim.state.town.by_kind(LocationKind.HOUSE)]
    props = sim.state.housing.properties
    if sorted(houses) != sorted(p.house_id for p in props):
        problems.append("houses and property records do not match one to one")
    shelter = shelter_id(sim)
    for c in sim.alive:
        if not is_house(sim, c.home_id) and c.home_id != shelter:
            problems.append(f"{c.name} lives somewhere that is not a house: {c.home_id}")
    for p in props:
        if p.owner_id not in sim.citizens:
            problems.append(f"{p.house_id} is owned by someone who does not exist")
        if not p.history or p.history[-1].to_id != p.owner_id:
            problems.append(f"{p.house_id} title history does not end with its owner")
        tenants = adult_residents(sim, p.house_id)
        should_rent = bool(tenants) and not owner_lives_in(sim, p)
        if should_rent != (p.lease is not None):
            problems.append(f"{p.house_id} lease does not match who lives there")
        if p.lease is not None and (p.lease.arrears < 0 or p.lease.rent_per_day < 0):
            problems.append(f"{p.house_id} has a negative rent or arrears")
        cap = sim.state.housing.rules.rent_cap_per_day
        if cap is not None and p.rent_per_day > cap:
            problems.append(f"{p.house_id} asks more than the rent cap")
        if p.for_sale and p.asking_price <= 0:
            problems.append(f"{p.house_id} is for sale without a price")
    return problems


def _civic_problems(sim: Simulation) -> list[str]:
    problems: list[str] = []
    for inst in sim.state.institutions:
        if len(inst.member_ids) != len(dict.fromkeys(inst.member_ids)):
            problems.append(f"{inst.name} lists a member twice")
        for cid in inst.member_ids:
            c = sim.citizens.get(cid)
            if c is None or not c.alive:
                problems.append(f"{inst.name} lists {cid} who is not alive")
            elif not c.is_adult:
                problems.append(f"{inst.name} has a minor as a member")
        if inst.leader_id is not None and inst.leader_id not in inst.member_ids:
            problems.append(f"{inst.name}'s leader is not a member")
        if len({law.rule_type for law in inst.laws}) != len(inst.laws):
            problems.append(f"{inst.name} has two laws of the same type")
    for drive in sim.state.drives:
        for cid in drive.signer_ids:
            c = sim.citizens.get(cid)
            if c is None or not c.alive:
                problems.append(f"drive {drive.id} lists {cid} who is not alive")
    return problems


def _goal_problems(sim: Simulation) -> list[str]:
    """Goals held are open ones, one of each kind and within the limit, and
    every goal ever taken on is held, reached, given up or died with its owner."""
    problems: list[str] = []
    stats = sim.state.goal_stats
    held: dict[str, int] = {}
    for c in sim.state.citizens:
        kinds = [g.kind for g in c.goals]
        for kind in kinds:
            held[kind.value] = held.get(kind.value, 0) + 1
        if len(kinds) != len(dict.fromkeys(kinds)):
            problems.append(f"{c.name} holds two goals of the same kind")
        if len(kinds) > sim.cfg.goals.max_active:
            problems.append(f"{c.name} holds too many goals")
        if any(g.status != GoalStatus.ACTIVE for g in c.goals):
            problems.append(f"{c.name} still pursues a finished goal")
        if any(g.status == GoalStatus.ACTIVE or g.resolved_tick is None for g in c.past_goals):
            problems.append(f"{c.name} has an open goal on record as finished")
        if not c.is_adult and any(k != GoalKind.MAKE_FRIENDS for k in kinds):
            problems.append(f"{c.name} is a minor with an adult's goal")
    for kind in GoalKind:
        k = kind.value
        ended = stats.achieved.get(k, 0) + stats.abandoned.get(k, 0)
        if stats.adopted.get(k, 0) != ended + held.get(k, 0):
            problems.append(f"{k} goals do not add up")
    return problems


def _plan_problems(sim: Simulation) -> list[str]:
    """A plan has something left to do, its steps do not take up the same time
    as another's, and every plan ever made is being followed or has ended."""
    problems: list[str] = []
    stats = sim.state.plan_stats
    following = 0
    for c in sim.state.citizens:
        times: list[tuple[int, int]] = []
        for g in c.goals:
            if g.plan is None:
                continue
            following += 1
            ahead = [s for s in g.plan.steps if s.status == StepStatus.PLANNED]
            if not ahead and not any(s.status == StepStatus.DONE for s in g.plan.steps):
                problems.append(f"{c.name} follows a plan with nothing in it")
            if any(s.to_tick <= s.from_tick or s.from_tick >= g.plan.until_tick for s in ahead):
                problems.append(f"{c.name} has a step outside the days of its plan")
            times.extend((s.from_tick, s.to_tick) for s in ahead if s.kind != IntentionKind.WORK)
        times.sort()
        if any(b[0] < a[1] for a, b in pairwise(times)):
            problems.append(f"{c.name} planned two things for the same time")
        if any(g.plan is not None for g in c.past_goals):
            problems.append(f"{c.name} still has a plan for a finished goal")
    if sum(stats.made.values()) != following + sum(stats.ended.values()):
        problems.append("plans do not add up")
    return problems


def _reflection_problems(sim: Simulation) -> list[str]:
    """Insights are filed under what they are about and general ones rest on
    others; every insight ever formed is held, faded or died with its owner."""
    problems: list[str] = []
    cfg = sim.cfg.reflection
    held = 0
    for c in sim.state.citizens:
        held += len(c.insights)
        for k, i in c.insights.items():
            if k != key(i.topic, i.about) or (i.general and i.about is not None):
                problems.append(f"{c.name} has an insight filed under the wrong thing: {k}")
            if i.evidence > cfg.most_evidence or not i.because:
                problems.append(f"{c.name}'s insight about {k} rests on nothing real")
            if not i.formed_tick <= i.revised_tick <= sim.clock.tick:
                problems.append(f"{c.name}'s insight about {k} comes from the future")
            alike = sum(o.topic == k and not o.general for o in c.insights.values())
            if i.general and alike < 2 and i.heard < i.evidence:
                # With fewer than two to rest on, only what they were told is left.
                problems.append(f"{c.name} generalises about {k} from too little")
            if i.heard > i.evidence + 1e-6 or i.heard > sim.cfg.advice.most_heard + 1e-6:
                problems.append(f"{c.name} rests more of {k} on hearsay than it holds")
            if c.id in i.sources:
                problems.append(f"{c.name} was told of {k} what they said themselves")
            if i.times == 0 and (i.heard <= 0 or not i.advisers):
                problems.append(f"{c.name}'s insight about {k} comes from nowhere")
        too_old = sim.clock.tick - (cfg.keep_days + 1) * sim.clock.ticks_per_day
        if c.alive and any(e.tick < too_old for e in c.experiences):
            problems.append(f"{c.name} still has something old on their mind")
    stats = sim.state.reflection_stats
    if stats.formed != held + stats.faded:
        problems.append("insights do not add up")
    return problems


def _crime_problems(sim: Simulation) -> list[str]:
    """Every theft on record moved something, every fine was paid through the
    ledger and by someone, guards are people who can keep watch, and nobody is
    in jail or executed without a sentence."""
    from republic.crime.models import Way

    problems: list[str] = []
    state = sim.state.crime
    stats = state.stats
    if stats.thefts != len(state.thefts) + stats.archived or stats.thefts != state.next_theft:
        problems.append("thefts do not add up")
    if stats.thefts != sum(c.thefts for c in sim.state.citizens):
        problems.append("thefts do not add up to what citizens stole")
    if stats.fines_paid != sum(c.fines_paid for c in sim.state.citizens):
        problems.append("fines do not add up to what citizens paid")
    for t in state.thefts:
        shop = t.way == Way.SHOP
        if t.thief_id not in sim.citizens or t.thief_id == t.victim_id:
            problems.append(f"{t.id} has no real thief")
        if t.victim_id not in (sim.businesses if shop else sim.citizens):
            problems.append(f"{t.id} has no real victim")
        if t.amount <= 0 or t.thief_id not in t.around:
            problems.append(f"{t.id} could not have happened like that")
        if t.punished_id is not None:
            if t.punished_tick is None or t.punished_tick < t.tick:
                problems.append(f"{t.id} was punished before it happened")
            let_go = t.forgiven or t.warned
            if let_go and (t.fine or t.fine_paid or t.jail_days or t.to_die):
                problems.append(f"{t.id} was forgiven and punished")
        elif t.jail_days or t.to_die or t.warned:
            problems.append(f"{t.id} has a sentence but nobody was found guilty")
        if t.jail_days and t.to_die:
            problems.append(f"{t.id} was punished with both jail and death")
        if t.executed_tick is not None:
            dead = sim.citizens.get(t.punished_id or "")
            if not t.to_die or dead is None or dead.alive or dead.died_tick != t.executed_tick:
                problems.append(f"{t.id} led to an execution without a sentence")
        if not 0 <= t.fine_paid <= t.fine or (t.fine_paid > 0) != (
            t.fine_transaction_seq is not None
        ):
            problems.append(f"{t.id} has a fine that was not paid through the ledger")
    guards = [g.citizen_id for g in state.guards]
    if len(guards) != len(dict.fromkeys(guards)):
        problems.append("a guard holds two posts")
    for cid in guards:
        c = sim.citizens.get(cid)
        if c is None or not c.alive or not c.is_adult:
            problems.append(f"guard {cid} cannot keep watch")
    problems += _jail_problems(sim)
    return problems


def _jail_problems(sim: Simulation) -> list[str]:
    problems: list[str] = []
    state = sim.state.crime
    stats = state.stats
    citizens = sim.state.citizens
    if stats.convicted != sum(c.convictions for c in citizens):
        problems.append("convictions do not add up")
    if any(len(c.convicted_of_ticks) != c.convictions for c in citizens):
        problems.append("someone's convictions do not match the thefts they were for")
    if stats.jailed != sum(c.jail_terms for c in citizens):
        problems.append("jail terms do not add up")
    executions = sim.state.demography.deaths_by_cause.get("execution", 0)
    if stats.executed != executions or stats.executed > stats.condemned:
        problems.append("executions do not add up")
    held = [p.citizen_id for p in state.prisoners]
    if len(held) != len(dict.fromkeys(held)):
        problems.append("a prisoner serves two sentences at once")
    for p in state.prisoners:
        c = sim.citizens.get(p.citizen_id)
        if c is None or not c.alive or not c.is_adult:
            problems.append(f"prisoner {p.citizen_id} cannot be in jail")
        elif c.convictions == 0 or p.until_tick <= p.since_tick:
            problems.append(f"{c.name} is in jail without a sentence")
    return problems


def _agreement_problems(sim: Simulation) -> list[str]:
    """Agreements are consistent: known parties, sane terms, and every delivery
    the engine counts as kept was carried out through the ledger."""
    from republic.agreements.models import TermKind, TermStatus

    problems: list[str] = []
    ids: list[str] = []
    for ag in sim.state.agreements.agreements:
        if ag.id in ids:
            problems.append(f"agreement {ag.id} appears twice")
        ids.append(ag.id)
        for t in ag.terms:
            for pid in (t.from_id, t.to_id):
                if pid not in sim.citizens:
                    problems.append(f"term {t.id} names unknown citizen {pid}")
            if t.from_id == t.to_id:
                problems.append(f"term {t.id} is owed to the debtor themselves")
            if t.from_id not in ag.parties or t.to_id not in ag.parties:
                problems.append(f"term {t.id} involves someone outside agreement {ag.id}")
            if t.quantity < 0 or not 0 <= t.periods_done <= t.periods:
                problems.append(f"term {t.id} has impossible amounts")
            handovers = t.periods_done + (1 if t.immediate else 0)
            if (
                t.kind == TermKind.DELIVER
                and t.status == TermStatus.KEPT
                and len(t.transaction_seqs) != handovers
            ):
                problems.append(f"term {t.id} was kept without a matching handover")
            if t.status == TermStatus.OPEN:
                if t.window_end < sim.clock.tick:
                    problems.append(f"term {t.id} is open past its deadline")
                if not (sim.citizens[t.from_id].alive and sim.citizens[t.to_id].alive):
                    problems.append(f"term {t.id} is open with a dead party")
    return problems
