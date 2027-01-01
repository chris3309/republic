"""The town jail: who is held there, what they can do, and how it ends.

A council's laws can send a thief to jail for some days, or have them held
there until they are executed (crime/sentences.py decides which). Prisoners
walk to the jail and stay: they eat, sleep, rest and talk to whoever is in
there with them, and nothing else. They miss their shifts, their appointments
and the council's meetings, with all that follows from it.

They eat what they had on them. When that is gone the council whose law it is
feeds them whenever they get hungry, from the moment they are sentenced: out of
its own store of food, or else with a meal bought from its treasury. Only if it
has neither do they pay for it themselves. Nobody is starved in jail: someone who
is starving, and whom nobody can feed, is let go.

Nobody is executed while she is expecting a child: it waits until the child is born.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents import experience
from republic.agents.actions import Action, ActionKind
from republic.agents.citizen import Activity, Citizen, IntentionKind
from republic.agents.utility import is_night
from republic.crime import lawbook
from republic.crime.models import Prisoner, Theft
from republic.crime.notices import post_notices
from republic.crime.record import EXECUTED_KEY, goods, sentence_of, theft_by_id
from republic.demographics.births import carrying
from republic.economy.business import Business
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.world.grid import Location, LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

FOOD_REASON = "jail_food"
EXECUTION = "execution"  # the cause of death
NOON = 12 * 60
HUNGRY = 50.0  # when a prisoner is given a meal
TIRED = 35.0  # energy below which they sleep in the daytime
TALK_CHANCE = 0.1  # per tick, for someone of ordinary sociability
# Everything a prisoner can do. All but the walk there happens inside.
WITHIN = (
    ActionKind.MOVE,
    ActionKind.SLEEP,
    ActionKind.REST,
    ActionKind.EAT,
    ActionKind.TALK,
    ActionKind.IDLE,
)


# -- the building -------------------------------------------------------------------


def building(sim: Simulation) -> Location | None:
    return next(iter(sim.state.town.by_kind(LocationKind.JAIL)), None)


def needed(sim: Simulation) -> bool:
    return any(lawbook.allowed(sim, kind) for kind in (lawbook.JAIL_LAW, lawbook.DEATH_LAW))


def put_up(sim: Simulation) -> Location | None:
    """Turn the empty lot furthest from the square into the jail. Towns that
    allow jail or executions are founded with one, like the first shops."""
    square = sim.first_location(LocationKind.SQUARE)

    def preference(loc: Location) -> tuple[bool, int, str]:
        away = abs(loc.x - square.x) + abs(loc.y - square.y)
        return loc.kind == LocationKind.LOT, away, loc.id

    free = (LocationKind.LOT, LocationKind.VACANT)
    sites = [s for s in sim.state.town.locations if s.kind in free and s.business_id is None]
    if not sites:
        return None
    site = max(sites, key=preference)
    if site.kind == LocationKind.LOT:
        sim.build_premises(site)
    site.kind, site.name, site.is_building = LocationKind.JAIL, "Town jail", True
    sim.map_changed()
    return site


# -- going in ------------------------------------------------------------------------


def execution_tick(sim: Simulation, c: Citizen) -> int:
    """Noon of the next day, or of the day after the child she carries is due:
    it is born on the morning of that day at the latest."""
    clock = sim.clock
    child = carrying(sim, c)
    start = clock.tick if child is None else max(clock.tick, child.due_tick)
    at = clock.time_at(start)
    minutes = 24 * 60 - (at.hour * 60 + at.minute) + NOON
    return start - (-minutes // clock.tick_minutes)  # rounded up


def lock_up(
    sim: Simulation, inst_id: str, c: Citizen, theft: Theft, days: int, *, to_die: bool
) -> Prisoner:
    """From now on they are a prisoner. Someone already in jail stays longer."""
    tick = sim.clock.tick
    held = sentence_of(sim, c)
    if held is None:
        held = Prisoner(
            citizen_id=c.id,
            theft_id=theft.id,
            institution_id=inst_id,
            since_tick=tick,
            until_tick=tick,
        )
        sim.state.crime.prisoners.append(held)
    if to_die and held.until_tick > tick:  # in jail already
        held.jail_until_tick, held.jail_theft_id = held.until_tick, held.theft_id
    held.theft_id, held.institution_id, held.to_die = theft.id, inst_id, to_die
    if to_die:
        held.until_tick = execution_tick(sim, c)
    else:
        held.until_tick += days * sim.clock.ticks_per_day
    # Whatever they were doing is over, sleep included.
    experience.look_back(sim, c)
    c.intention = None
    c.travel = None
    c.collapsed = False
    c.activity = Activity.IDLE
    return held


# -- inside --------------------------------------------------------------------------


def action(sim: Simulation, c: Citizen) -> Action:
    """What a prisoner who is awake does this tick. The daily routine has
    already seen to urgent hunger and exhaustion (agents/routine.py)."""
    wants = c.intention.kind if c.intention is not None else None
    c.intention = None

    def do(kind: ActionKind, **details: str) -> Action:
        return Action(citizen_id=c.id, kind=kind, origin="jail", **details)

    if wants == IntentionKind.EAT and c.food > 0:
        return do(ActionKind.EAT)
    if c.collapsed:
        return do(ActionKind.SLEEP)
    jail = building(sim)
    if jail is None:
        return do(ActionKind.IDLE)
    if c.location_id != jail.id:
        return do(ActionKind.MOVE, location_id=jail.id)
    if c.food > 0 and c.needs.hunger >= HUNGRY:
        return do(ActionKind.EAT)
    if is_night(sim.clock.minute_of_day) or c.needs.energy < TIRED:
        return do(ActionKind.SLEEP)
    company = [o for o in sim.nearby(c) if o.activity != Activity.SLEEPING and sim.can_talk(c, o)]
    chance = TALK_CHANCE * (0.5 + c.personality.extraversion)
    if company and sim.rng.crime.random() < chance:
        return do(ActionKind.TALK, target_citizen_id=sim.rng.crime.choice(company).id)
    return do(ActionKind.REST)


def validate(sim: Simulation, c: Citizen, a: Action) -> str | None:
    """Why a prisoner cannot do this, or None."""
    jail = building(sim)
    if a.kind not in WITHIN or (a.kind == ActionKind.MOVE and a.location_id != _id(jail)):
        return "in jail"
    inside = c.location_id == _id(jail) or c.collapsed or c.activity == Activity.SLEEPING
    if a.kind in (ActionKind.SLEEP, ActionKind.REST) and not inside:
        return "on the way to jail"
    return None


def _id(jail: Location | None) -> str:
    return jail.id if jail is not None else ""


def _feed(sim: Simulation, held: Prisoner, c: Citizen) -> None:
    """Give a hungry prisoner a meal, also on their way to jail: from the council's
    store, or bought from whoever sells food cheapest."""
    if c.food > 0 or c.needs.hunger < HUNGRY:
        return
    inst = next((i for i in sim.state.institutions if i.id == held.institution_id), None)
    if inst is not None and inst.inventory.get(FOOD, 0) > 0:
        sim.ledger.move_resource(inst.id, c.id, FOOD, 1, FOOD_REASON, ref=held.theft_id)
        return
    sellers = [b for b in sim.open_businesses if b.product == FOOD and b.inventory.get(FOOD, 0) > 0]
    if not sellers:
        return
    seller = min(sellers, key=lambda b: (b.price, b.id))
    if inst is not None and inst.to_spend >= seller.price:
        _buy_meal(sim, inst.id, seller)
        sim.ledger.move_resource(inst.id, c.id, FOOD, 1, FOOD_REASON, ref=held.theft_id)
        law = inst.law_of(lawbook.DEATH_LAW if held.to_die else lawbook.JAIL_LAW)
        if law is not None:
            law.paid_out += seller.price
    elif c.balance >= seller.price:
        _buy_meal(sim, c.id, seller)
        c.spent_today += seller.price


def _buy_meal(sim: Simulation, buyer_id: str, seller: Business) -> None:
    cost = sim.ledger.trade(buyer_id, seller.id, FOOD, 1, seller.price, FOOD_REASON)
    seller.today.revenue += cost
    seller.today.units_sold += 1
    sim.state.crime.stats.jail_food += cost


# -- getting out -----------------------------------------------------------------------


def run(sim: Simulation) -> None:
    """Every tick, before anyone acts: meals, releases and executions."""
    for held in list(sim.state.crime.prisoners):
        c = sim.citizens[held.citizen_id]
        kind = lawbook.DEATH_LAW if held.to_die else lawbook.JAIL_LAW
        if lawbook.law_in_force(sim, kind) is None or not lawbook.allowed(sim, kind):
            if _has_jail_left(sim, held):
                _back_to_jail(sim, held, c)
            else:
                release(sim, c, "the law was repealed")
        elif sim.clock.tick >= held.until_tick:
            if held.to_die and carrying(sim, c) is not None:
                # Sentenced in a town saved before executions waited for a birth.
                held.until_tick = execution_tick(sim, c)
            elif held.to_die:
                _execute(sim, held, c)
            else:
                release(sim, c, "they had served their time")
        else:
            _feed(sim, held, c)
            starving = c.needs.hunger >= sim.cfg.needs.starving_threshold
            if starving and c.food == 0:
                release(sim, c, "there was nothing to feed them")


def _has_jail_left(sim: Simulation, held: Prisoner) -> bool:
    """Whether someone who is not to die after all still has a jail term to serve."""
    if not held.to_die or held.jail_until_tick is None:
        return False
    in_force = lawbook.law_in_force(sim, lawbook.JAIL_LAW) is not None
    left = held.jail_until_tick > sim.clock.tick
    return left and in_force and lawbook.allowed(sim, lawbook.JAIL_LAW)


def _back_to_jail(sim: Simulation, held: Prisoner, c: Citizen) -> None:
    """The death penalty is gone, but not the jail term they were serving."""
    condemned_for = held.theft_id
    assert held.jail_until_tick is not None
    held.to_die, held.until_tick = False, held.jail_until_tick
    held.theft_id = held.jail_theft_id or held.theft_id
    held.jail_until_tick = held.jail_theft_id = None
    event = sim.emit(
        EventType.EXECUTION_CALLED_OFF,
        f"{c.name} was spared, as the law was repealed, but stays in jail for an earlier sentence.",
        [c.id],
        c.location_id,
        data={"theft_id": condemned_for, "until_tick": held.until_tick},
        importance=0.9,
    )
    c.emotion.valence = min(1.0, c.emotion.valence + 0.5)
    remember(
        c,
        sim.clock.tick,
        MemoryKind.LIFE_EVENT,
        "I was to be executed and was spared, but I still have to serve my time in jail.",
        0.95,
        0.6,
        KnowledgeSource.EXPERIENCE,
        event_seq=event.seq,
        tags=["jail"],
        capacity=sim.cfg.memory.capacity,
    )


def leave(sim: Simulation, c: Citizen) -> None:
    """Take them off the list of prisoners, dead or alive."""
    prisoners = sim.state.crime.prisoners
    sim.state.crime.prisoners = [p for p in prisoners if p.citizen_id != c.id]


def release(sim: Simulation, c: Citizen, why: str) -> None:
    held = sentence_of(sim, c)
    if held is None:
        return
    leave(sim, c)
    spared = held.to_die
    event = sim.emit(
        EventType.LEFT_JAIL,
        f"{c.name} {'was spared and set free' if spared else 'was let out of jail'}: {why}.",
        [c.id],
        c.location_id,
        data={"theft_id": held.theft_id, "reason": why, "was_to_die": spared},
        importance=0.9 if spared else 0.6,
    )
    c.emotion.valence = min(1.0, c.emotion.valence + (0.6 if spared else 0.3))
    remember(
        c,
        sim.clock.tick,
        MemoryKind.LIFE_EVENT,
        f"I was {'spared and set free' if spared else 'let out of jail'}: {why}.",
        0.95 if spared else 0.7,
        0.8 if spared else 0.4,
        KnowledgeSource.EXPERIENCE,
        event_seq=event.seq,
        tags=["jail"],
        capacity=sim.cfg.memory.capacity,
    )


def _execute(sim: Simulation, held: Prisoner, c: Citizen) -> None:
    theft = theft_by_id(sim, held.theft_id)
    stats = sim.state.crime.stats
    stats.executed += 1
    what, told = "theft", [c.id]
    truth = ""
    if theft is not None:
        theft.executed_tick = sim.clock.tick
        what = f"stealing {goods(theft)} from {sim.name_of(theft.victim_id)}"
        told += [theft.victim_id, theft.guard_id or ""]
        if theft.thief_id != c.id:
            stats.wrongly_executed += 1
            truth = (
                " There had been no theft."
                if theft.invented
                else f" It was {sim.name_of(theft.thief_id)} who did it."
            )
    # Those who live with them know, and so does everyone who is there.
    told += [o.id for o in sim.alive if o.home_id == c.home_id or o.id == c.partner_id]
    told += [
        o.id for o in sim.alive if c.location_id is not None and o.location_id == c.location_id
    ]
    for cid in dict.fromkeys(told):
        knows = sim.citizens.get(cid)
        if knows is not None and knows.alive and knows.id != c.id:
            believe(
                knows,
                EXECUTED_KEY + held.theft_id,
                1,
                KnowledgeSource.EXPERIENCE,
                sim.clock.tick,
            )
    sim.die(c, EXECUTION, f"{c.name} was executed for {what}.{truth}")
    post_notices(sim)
