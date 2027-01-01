"""What becomes of someone the council holds to have stolen.

Every punishment that is law applies: a fine, jail, and death. The council
cannot know who really did it, so an innocent can be punished as well. Where
the law spares the hungry, those who were hungry enough at the time are let off
everything.

- **Fine**: through the ledger with the reason `theft_fine`; people who cannot
  pay it all pay what they have.
- **Jail**: for the days the law says (crime/jail.py). Nobody is jailed who is
  the only one looking after a child.
- **Death**: once they were found guilty as often as the law asks for. Thefts from
  before the death penalty only count if the council has a law that says so. They are
  held until noon of the next day, so the council can still repeal the law. For a
  woman who is expecting a child it waits until the child is born.
  It takes the place of jail.

Children, and a ruler who decides alone, are not jailed or executed. When no
punishment applies, someone is let go with a warning, which counts the next time.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents import advice
from republic.agents.citizen import Citizen
from republic.crime import guards, jail
from republic.crime.lawbook import (
    DEATH_LAW,
    FINE_LAW,
    JAIL_LAW,
    MERCY_LAW,
    RECORD_LAW,
    convictions_that_count,
    law_in_force,
    ordinal,
)
from republic.crime.models import Theft
from republic.crime.notices import post_notices
from republic.crime.record import FINED_KEY, JAILED_KEY, THEFT_KEY, goods, guard_post, sentence_of
from republic.demographics.births import carrying
from republic.demographics.care import dependants
from republic.events.models import EventType
from republic.institutions.models import Institution, Law, Procedure
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.rumours import tracking

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

FINE_REASON = "theft_fine"

Details = dict[str, int | float | str | bool | None]


def _spared(sim: Simulation, theft: Theft, accused: str) -> bool:
    found = law_in_force(sim, MERCY_LAW)
    return found is not None and theft.around.get(accused, 0.0) >= found[1].params["hunger"]


def pass_sentence(
    sim: Simulation,
    inst: Institution,
    laws: dict[str, Law],
    theft: Theft,
    accused: str,
    said_so: int,
) -> None:
    """Punish `accused` for this theft under `laws` (by kind of punishment)."""
    c = sim.citizens[accused]
    stats = sim.state.crime.stats
    theft.punished_id, theft.punished_tick, theft.believers = accused, sim.clock.tick, said_so
    victim = sim.name_of(theft.victim_id)
    why = (
        f"{sim.name_of(theft.guard_id)}, on guard, saw it"
        if theft.guard_id is not None
        else f"{said_so} people say so"
    )
    data: Details = {
        "theft_id": theft.id,
        "institution_id": inst.id,
        "law_id": next(iter(laws.values())).id,
        "believers": said_so,
        "guard_id": theft.guard_id,
        "guilty": accused == theft.thief_id,
    }
    if _spared(sim, theft, accused):
        theft.forgiven = True
        stats.forgiven += 1
        sim.emit(
            EventType.THEFT_FORGIVEN,
            f"{inst.name} let {c.name} off for stealing {goods(theft)} from {victim} ({why}): "
            "they were hungry.",
            [c.id],
            inst.location_id,
            data=data,
            importance=0.65,
        )
        return
    innocent = accused != theft.thief_id
    c.convictions += 1
    c.convicted_of_ticks.append(theft.tick)
    stats.convicted += 1
    days, to_die, instead = _prison(sim, inst, laws, c)
    if FINE_LAW not in laws and not days and not to_die:
        _warn(sim, inst, theft, c, why, instead, data)
        return
    if theft.invented:
        tracking.fined(sim, THEFT_KEY + theft.id, accused)

    done: list[str] = []  # to them, as in "fined Ana 40 credits"
    felt: list[str] = []  # the same in their own words, "fined 40 credits"
    if FINE_LAW in laws:
        data |= _fine(sim, inst, laws[FINE_LAW], theft, c)
        stats.fined += 1
        stats.wrongly_fined += innocent
        done.append(f"fined {c.name} {theft.fine} credits")
        felt.append(f"fined {theft.fine} credits")
    whom = "them" if done else c.name
    if to_die:
        theft.to_die = True
        stats.condemned += 1
        done.append(f"sentenced {whom} to death")
        felt.append("sentenced to death")
    elif days:
        theft.jail_days = days
        stats.jailed += 1
        stats.wrongly_jailed += innocent
        c.jail_terms += 1
        length = f"{days} day{'' if days == 1 else 's'}"
        done.append(f"sent {whom} to jail for {length}")
        felt.append(f"sent to jail for {length}")
    if to_die or days:
        if guard_post(sim, c) is not None:
            guards.dismiss(sim, c, "they were sent to jail")
        held = jail.lock_up(sim, inst.id, c, theft, days, to_die=to_die)
        data |= {"jail_days": days, "to_die": to_die, "until_tick": held.until_tick}

    rest = "" if theft.fine_paid == theft.fine else f" They could only pay {theft.fine_paid}."
    if instead:
        rest += f" They were spared anything worse: {instead}."
    if to_die:
        when = sim.clock.time_at(jail.execution_tick(sim, c))
        day = "tomorrow"
        if carrying(sim, c) is not None:
            day = f"on {when:%d %B %Y}, once her child is born"
        rest += f" It is to be carried out at {when:%H:%M} {day}, unless the law is repealed."
    if theft.invented:  # the event log knows better than the council
        rest += " But there had been no theft."
    elif innocent:
        rest += f" But it was {sim.name_of(theft.thief_id)}."
    crime = f"stealing {goods(theft)} from {victim} ({why})"
    event = sim.emit(
        EventType.THEFT_PUNISHED,
        f"{inst.name} {' and '.join(done)} for {crime}.{rest}",
        [c.id, *([theft.victim_id] if theft.victim_id in sim.citizens else [])],
        inst.location_id,
        data=data,
        importance=0.95 if to_die else 0.85 if days else 0.75,
    )
    blow = (1.0, 0.9) if to_die else (0.55, 0.4) if days else (0.4, 0.25)
    c.emotion.valence = max(-1.0, c.emotion.valence - blow[0 if innocent else 1])
    remember(
        c,
        sim.clock.tick,
        MemoryKind.GRIEVANCE,
        f"I was {' and '.join(felt)} for stealing from {victim}"
        + (", and I did not do it." if innocent else "."),
        0.95 if to_die or days else 0.8,
        -0.8 if innocent or to_die or days else -0.6,
        KnowledgeSource.EXPERIENCE,
        event_seq=event.seq,
        tags=["theft", "fine", inst.id] if FINE_LAW in laws else ["theft", "jail", inst.id],
        capacity=sim.cfg.memory.capacity,
    )
    _word_gets_out(sim, theft, c)
    post_notices(sim)


def _prison(
    sim: Simulation, inst: Institution, laws: dict[str, Law], c: Citizen
) -> tuple[int, bool, str]:
    """Days in jail, whether they are to be executed, and why not if one of
    those laws is in force but does not apply to them."""
    death, term = laws.get(DEATH_LAW), laws.get(JAIL_LAW)
    if death is None and term is None:
        return 0, False, ""
    held = sentence_of(sim, c)
    if held is not None and held.to_die:
        return 0, False, "they are already sentenced to death"
    if not c.is_adult:
        return 0, False, "they are still a child"
    if inst.procedure == Procedure.DECREE and c.id == inst.leader_id:
        return 0, False, "they rule the town"
    if jail.building(sim) is None and jail.put_up(sim) is None:
        return 0, False, "there is nowhere to hold them"
    if death is not None:
        old_ones = law_in_force(sim, RECORD_LAW) is not None
        # The theft they are sentenced for always counts.
        if max(1, convictions_that_count(sim, c, old_ones)) >= death.params["after"]:
            return 0, True, ""
    if term is None:
        assert death is not None
        return 0, False, f"only the {ordinal(death.params['after'])} theft is punished by death"
    if _only_carer(sim, c):
        return 0, False, "nobody else looks after their children"
    return term.params["days"], False, ""


def _only_carer(sim: Simulation, c: Citizen) -> bool:
    """Whether a child of theirs would be left without an adult at home."""
    return any(
        not any(
            o.is_adult
            and o.id != c.id
            and sentence_of(sim, o) is None
            and (o.home_id == child.home_id or o.id in child.parent_ids)
            for o in sim.alive
        )
        for child in dependants(sim, c)
    )


def _fine(sim: Simulation, inst: Institution, law: Law, theft: Theft, c: Citizen) -> Details:
    """Collect what they can pay, for the victim or the treasury."""
    theft.fine = law.params["amount"]
    # A victim who died, or a shop that closed, cannot be paid: the treasury gets it.
    payee = inst.id
    if law.params.get("to_victim", 0) and theft.victim_id != c.id:
        person, shop = sim.citizens.get(theft.victim_id), sim.businesses.get(theft.victim_id)
        if (person is not None and person.alive) or (shop is not None and shop.is_open):
            payee = theft.victim_id
    paid = min(theft.fine, c.balance)
    if paid > 0:
        tx = sim.ledger.transfer(c.id, payee, paid, FINE_REASON, ref=theft.id)
        advice.council_dealt(sim, c.id, -paid)
        theft.fine_paid, theft.fine_transaction_seq = paid, tx.seq
        c.fines_paid += paid
        sim.state.crime.stats.fines_paid += paid
        if payee == inst.id:
            law.collected += paid
        else:
            law.paid_out += paid
    return {"fine": theft.fine, "paid": paid, "payee": payee}


def _warn(
    sim: Simulation,
    inst: Institution,
    theft: Theft,
    c: Citizen,
    why: str,
    instead: str,
    data: Details,
) -> None:
    theft.warned = True
    sim.state.crime.stats.warned += 1
    victim = sim.name_of(theft.victim_id)
    event = sim.emit(
        EventType.THEFT_WARNED,
        f"{inst.name} found {c.name} guilty of stealing {goods(theft)} from {victim} ({why}) and "
        f"let them go with a warning: {instead}.",
        [c.id, *([theft.victim_id] if theft.victim_id in sim.citizens else [])],
        inst.location_id,
        data=data,
        importance=0.7,
    )
    remember(
        c,
        sim.clock.tick,
        MemoryKind.GRIEVANCE,
        f"I was warned for stealing from {victim}"
        + (", and I did not do it." if c.id != theft.thief_id else "."),
        0.7,
        -0.5,
        KnowledgeSource.EXPERIENCE,
        event_seq=event.seq,
        tags=["theft", inst.id],
        capacity=sim.cfg.memory.capacity,
    )


def _word_gets_out(sim: Simulation, theft: Theft, c: Citizen) -> None:
    """Who knows of the sentence at once. Everyone else reads it on the notice
    board or is told. An execution is only news once it has happened."""
    told = [c.id, theft.victim_id, theft.guard_id or ""]
    tick = sim.clock.tick
    for key, value in ((FINED_KEY, theft.fine), (JAILED_KEY, theft.jail_days)):
        if value <= 0:
            continue
        # Those who live with a prisoner notice that they are gone.
        home = [o.id for o in sim.alive if o.home_id == c.home_id or o.id == c.partner_id]
        for cid in dict.fromkeys(told + (home if key == JAILED_KEY else [])):
            knows = sim.citizens.get(cid)
            if knows is not None and knows.alive:
                believe(knows, key + theft.id, value, KnowledgeSource.EXPERIENCE, tick)
