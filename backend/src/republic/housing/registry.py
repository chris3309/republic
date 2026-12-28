"""Who owns and who lives in each house, and moving people between homes.

Every change of address goes through `relocate`, and every change of who
lives in or owns a house ends with `refresh_house`, which keeps the lease in
step with the people in the house:

- the owner lives there: no lease (the household lives rent-free);
- other adults live there: they are tenants on one lease, sharing the rent;
- only minors live there: no lease (nobody can pay), the house is not empty;
- nobody lives there: the house is empty and can be let or sold.

Citizens without a house sleep rough in the park (their `home_id` points at
it). Nothing here moves money; rent and sales are in `rent.py`/`market.py`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.demographics.care import dependants
from republic.events.models import EventType
from republic.housing.models import Lease, Property, Tenure, TitleRecord
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def housing_on(sim: Simulation) -> bool:
    return sim.cfg.housing.enabled and sim.state.housing.initialised


def is_house(sim: Simulation, location_id: str) -> bool:
    return sim.locations[location_id].kind == LocationKind.HOUSE


def shelter_id(sim: Simulation) -> str:
    """Where people without a house sleep (rough, in the park)."""
    return sim.first_location(LocationKind.PARK).id


def sleeps_rough(sim: Simulation, c: Citizen) -> bool:
    return housing_on(sim) and not is_house(sim, c.home_id)


def residents(sim: Simulation, house_id: str) -> list[Citizen]:
    return [c for c in sim.alive if c.home_id == house_id]


def adult_residents(sim: Simulation, house_id: str) -> list[Citizen]:
    return [c for c in sim.alive if c.home_id == house_id and c.is_adult]


def free_room(sim: Simulation, house_id: str) -> int:
    """Places for more adults (children do not count against capacity)."""
    return sim.locations[house_id].capacity - len(adult_residents(sim, house_id))


def owner_lives_in(sim: Simulation, prop: Property) -> bool:
    owner = sim.citizens.get(prop.owner_id)
    return owner is not None and owner.alive and owner.home_id == prop.house_id


def is_vacant(sim: Simulation, prop: Property) -> bool:
    return not residents(sim, prop.house_id)


def owned_by(sim: Simulation, citizen_id: str) -> list[Property]:
    return [p for p in sim.state.housing.properties if p.owner_id == citizen_id]


def tenure(sim: Simulation, c: Citizen) -> Tenure:
    if not is_house(sim, c.home_id):
        return Tenure.HOMELESS
    prop = sim.properties[c.home_id]
    if prop.owner_id == c.id:
        return Tenure.OWNER
    if prop.lease is not None and c.is_adult:
        return Tenure.TENANT
    return Tenure.HOUSEHOLD


def capped(sim: Simulation, rent: int) -> int:
    """A rent after the current rent cap (HousingRules), never below 0."""
    cap = sim.state.housing.rules.rent_cap_per_day
    return max(0, rent if cap is None else min(rent, cap))


def rent_share_per_day(sim: Simulation, c: Citizen) -> int:
    """The citizen's equal share of their house's rent (0 if they pay none)."""
    if tenure(sim, c) != Tenure.TENANT:
        return 0
    prop = sim.properties[c.home_id]
    assert prop.lease is not None
    return prop.lease.rent_per_day // max(1, len(adult_residents(sim, c.home_id)))


# -- moving -----------------------------------------------------------------


def moving_unit(sim: Simulation, lead: Citizen) -> list[Citizen]:
    """Who moves with `lead`: a partner living with them, their own children
    under adult age in the same house, and any other minors who would be
    left in the house with no adult."""
    home = lead.home_id
    unit: list[Citizen] = [lead]
    partner = sim.citizens.get(lead.partner_id) if lead.partner_id else None
    if partner is not None and partner.alive and partner.home_id == home:
        unit.append(partner)
    for adult in list(unit):
        for kid in dependants(sim, adult):
            if kid.home_id == home and kid not in unit:
                unit.append(kid)
    ids = [p.id for p in unit]
    staying_adults = [c for c in adult_residents(sim, home) if c.id not in ids]
    if not staying_adults:
        for c in residents(sim, home):
            if c.id not in ids:
                unit.append(c)
                ids.append(c.id)
    return unit


def relocate(sim: Simulation, people: list[Citizen], new_home: str) -> list[str]:
    """Change the home of `people`; returns the homes they left. Callers
    refresh the houses involved (see `settle_moves`)."""
    left: list[str] = []
    for person in people:
        old = person.home_id
        if old == new_home:
            continue
        person.home_id = new_home
        sim.identity_changed(person.id)
        if old not in left:
            left.append(old)
        if person.intention is not None and person.intention.location_id == old:
            person.intention = None
            person.travel = None
    sim.state.housing.stats.moves += 1
    return left


def settle_moves(sim: Simulation, left: list[str], new_home: str, origin: str) -> None:
    for house_id in [*left, new_home]:
        if is_house(sim, house_id):
            refresh_house(sim, house_id, origin)


def refresh_house(sim: Simulation, house_id: str, origin: str) -> None:
    """Bring the lease and vacancy of a house in line with who lives there."""
    prop = sim.properties[house_id]
    tick = sim.clock.tick
    adults = adult_residents(sim, house_id)
    if owner_lives_in(sim, prop) or not adults:
        if prop.lease is not None:
            _end_lease(sim, prop, "owner moved in" if owner_lives_in(sim, prop) else "no tenants")
        if residents(sim, house_id):
            prop.vacant_since_tick = None
        elif prop.vacant_since_tick is None:
            prop.vacant_since_tick = tick
        return
    prop.vacant_since_tick = None
    if prop.lease is None:
        period = sim.cfg.housing.rent_period_days * sim.clock.ticks_per_day
        prop.lease = Lease(
            rent_per_day=capped(sim, prop.rent_per_day),
            start_tick=tick,
            next_due_tick=tick + period,
            origin=origin,
        )
        sim.state.housing.stats.leases_signed += 1
        if origin not in ("founding",):
            names = ", ".join(a.name for a in adults)
            sim.emit(
                EventType.LEASE_SIGNED,
                f"{names} now rent{'s' if len(adults) == 1 else ''} "
                f"{sim.locations[house_id].name} from {sim.name_of(prop.owner_id)} "
                f"for {prop.lease.rent_per_day} a day.",
                [*[a.id for a in adults], prop.owner_id],
                house_id,
                data={"rent_per_day": prop.lease.rent_per_day, "origin": origin},
                importance=0.5,
            )


def _end_lease(sim: Simulation, prop: Property, reason: str) -> None:
    lease = prop.lease
    prop.lease = None
    if lease is None:
        return
    sim.emit(
        EventType.LEASE_ENDED,
        f"The lease on {sim.locations[prop.house_id].name} ended ({reason}).",
        [prop.owner_id],
        prop.house_id,
        data={"reason": reason, "arrears_written_off": lease.arrears, "paid": lease.paid_total},
        importance=0.3,
    )


def transfer_title(
    sim: Simulation, prop: Property, new_owner_id: str, price: int, reason: str
) -> None:
    """Record a change of ownership (money, if any, has already moved)."""
    prop.history.append(
        TitleRecord(
            tick=sim.clock.tick,
            from_id=prop.owner_id,
            to_id=new_owner_id,
            price=price,
            reason=reason,
        )
    )
    prop.owner_id = new_owner_id
    prop.for_sale = False
    prop.asking_price = 0
    prop.listed_tick = None
    if price > 0:
        prop.value = price
    refresh_house(sim, prop.house_id, reason)


# -- displacement and death --------------------------------------------------


def rehouse(sim: Simulation, people: list[Citizen], reason: str) -> None:
    """People who must leave a house now: family with room takes them in if
    willing, otherwise they sleep rough."""
    if not people:
        return
    old_home = people[0].home_id
    adults = [p for p in people if p.is_adult]
    lead = adults[0] if adults else people[0]
    host = _willing_family_host(sim, lead, people, len(adults))
    tick = sim.clock.tick
    if host is not None:
        left = relocate(sim, people, host.home_id)
        settle_moves(sim, left, host.home_id, "market")
        ev = sim.emit(
            EventType.MOVED_HOME,
            f"{lead.name} moved in with {host.name} at {sim.locations[host.home_id].name}.",
            [p.id for p in people] + [host.id],
            host.home_id,
            data={"from": old_home, "to": host.home_id, "reason": reason},
            importance=0.55,
        )
        for p in adults:
            remember(
                p,
                tick,
                MemoryKind.LIFE_EVENT,
                f"{host.name} took me in at {sim.locations[host.home_id].name}.",
                0.7,
                0.3,
                KnowledgeSource.EXPERIENCE,
                event_seq=ev.seq,
                others=[host.id],
                tags=["home", host.home_id],
                capacity=sim.cfg.memory.capacity,
            )
        return
    shelter = shelter_id(sim)
    left = relocate(sim, people, shelter)
    settle_moves(sim, left, shelter, "market")
    sim.state.housing.stats.became_homeless += len(people)
    ev = sim.emit(
        EventType.BECAME_HOMELESS,
        f"{', '.join(p.name for p in people)} had nowhere to go and now sleep"
        f"{'s' if len(people) == 1 else ''} rough in {sim.locations[shelter].name}.",
        [p.id for p in people],
        shelter,
        data={"reason": reason, "people": len(people)},
        importance=0.75,
    )
    for p in people:
        remember(
            p,
            tick,
            MemoryKind.LIFE_EVENT,
            "I lost my home and have nowhere to sleep.",
            0.95,
            -0.85,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            tags=["home", "homeless"],
            capacity=sim.cfg.memory.capacity,
        )


def _willing_family_host(
    sim: Simulation, lead: Citizen, people: list[Citizen], adults: int
) -> Citizen | None:
    from republic.demographics.partnership import are_kin  # avoid an import cycle

    ids = [p.id for p in people]
    rng = sim.rng.housing
    for host in sim.alive:
        if host.id in ids or not host.is_adult or not is_house(sim, host.home_id):
            continue
        if host.home_id == lead.home_id or not are_kin(host, lead):
            continue
        if free_room(sim, host.home_id) < max(1, adults):
            continue
        rel = host.relationship(lead.id)
        p = host.personality
        willing = 0.35 + 0.45 * p.empathy + 0.35 * rel.affinity - 0.25 * p.greed
        if rng.random() < willing:
            return host
    return None


def on_death(sim: Simulation, dead: Citizen, heirs: list[Citizen]) -> None:
    """The dead citizen's houses pass to their heirs (one house each, in
    turn). With no heirs, a house someone lives in goes to its first adult
    resident (possession) and an empty one stays with the estate, which
    sells it and lets people sleeping rough claim it. Then the house they
    lived in is brought up to date."""
    for i, prop in enumerate(owned_by(sim, dead.id)):
        occupants = [a for a in adult_residents(sim, prop.house_id) if a.id != dead.id]
        if not heirs and occupants:
            # Nobody inherits: the adults living there keep the house by possession.
            transfer_title(sim, prop, occupants[0].id, 0, "possession")
            sim.emit(
                EventType.INHERITED,
                f"{occupants[0].name} kept {sim.locations[prop.house_id].name}, "
                f"which {dead.name} left to nobody.",
                [dead.id, occupants[0].id],
                prop.house_id,
                data={"house": prop.house_id, "value": prop.value, "by": "possession"},
                importance=0.6,
            )
        elif heirs:
            heir = heirs[i % len(heirs)]
            transfer_title(sim, prop, heir.id, 0, "inheritance")
            sim.emit(
                EventType.INHERITED,
                f"{heir.name} inherited {sim.locations[prop.house_id].name} from {dead.name}.",
                [dead.id, heir.id],
                prop.house_id,
                data={"house": prop.house_id, "value": prop.value},
                importance=0.6,
            )
        else:
            refresh_house(sim, prop.house_id, "estate")
    if is_house(sim, dead.home_id):
        refresh_house(sim, dead.home_id, "market")
