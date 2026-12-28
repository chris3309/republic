"""Build API views from engine state. Read-only: never mutates the simulation."""

from __future__ import annotations

from republic.agents.citizen import Citizen
from republic.agreements.keeping import describe_term, is_immune
from republic.agreements.models import Agreement
from republic.api.schemas import (
    AgreementView,
    BusinessView,
    CitizenDetail,
    CitizenIdentity,
    CitizenView,
    FamilyView,
    GraphEdge,
    GraphNode,
    PersonRef,
    PromiseRecord,
    RelationshipGraph,
    RelationshipView,
    SimulationSummary,
    TermView,
    WorldView,
)
from republic.simulation.engine import Simulation

PATH_PREVIEW = 16
STAGE_LABELS = {"infant": "Infant", "child": "Child", "adolescent": "Teenager", "adult": "Adult"}


def summary(
    sim: Simulation, running: bool, speed: float, parent_id: str | None
) -> SimulationSummary:
    return SimulationSummary(
        id=sim.state.simulation_id,
        name=sim.cfg.name,
        seed=sim.cfg.seed,
        population=len(sim.alive),
        tick=sim.clock.tick,
        time=sim.clock.now.isoformat(),
        day=sim.clock.day,
        running=running,
        speed=speed,
        tick_minutes=sim.clock.tick_minutes,
        parent_id=parent_id,
        cognition_provider=sim.cognition.provider.name,
    )


def citizen_view(c: Citizen) -> CitizenView:
    return CitizenView(
        id=c.id,
        x=c.position[0],
        y=c.position[1],
        activity=c.activity.value,
        location_id=c.location_id,
        path=list(c.travel.path[:PATH_PREVIEW]) if c.travel else [],
        hunger=round(c.needs.hunger, 1),
        energy=round(c.needs.energy, 1),
        social=round(c.needs.social, 1),
        health=round(c.needs.health, 1),
        balance=c.balance,
        food=c.food,
        employer_id=c.employer_id,
        alive=c.alive,
        intention=c.intention.kind.value if c.intention else None,
    )


def identity(c: Citizen) -> CitizenIdentity:
    return CitizenIdentity(
        id=c.id,
        first_name=c.first_name,
        last_name=c.last_name,
        age=c.age,
        life_stage=c.life_stage.value,
        home_id=c.home_id,
        appearance=c.appearance,
    )


def business_views(sim: Simulation) -> list[BusinessView]:
    return [
        BusinessView(
            id=b.id,
            name=b.name,
            kind=b.business_kind.value,
            location_id=b.location_id,
            balance=b.balance,
            price=b.price,
            product=b.product,
            wage_per_tick=b.wage_per_tick,
            employees=len(b.member_ids),
            max_employees=b.max_employees,
            open_positions=b.open_positions,
            stock=dict(b.inventory),
            shift_start_minute=b.shift_start_minute,
            shift_end_minute=b.shift_end_minute,
            staffed=sim.is_staffed(b),
        )
        for b in sim.state.businesses
    ]


def world_view(sim: Simulation, sim_summary: SimulationSummary) -> WorldView:
    grid = sim.state.town.grid
    return WorldView(
        simulation=sim_summary,
        width=grid.width,
        height=grid.height,
        rows=grid.rows,
        locations=sim.state.town.locations,
        identities=[identity(c) for c in sim.state.citizens],
        citizens=[citizen_view(c) for c in sim.state.citizens],
        businesses=business_views(sim),
        metrics=sim.metrics,
    )


def person_ref(sim: Simulation, citizen_id: str) -> PersonRef:
    other = sim.citizens[citizen_id]
    return PersonRef(id=other.id, name=other.name, age=other.age, alive=other.alive)


def family_view(sim: Simulation, c: Citizen) -> FamilyView:
    due: int | None = None
    for preg in sim.state.pregnancies:
        if c.id in preg.parent_ids:
            due = preg.due_tick // sim.clock.ticks_per_day
    return FamilyView(
        life_stage=c.life_stage.value,
        generation=c.generation,
        home_name=sim.locations[c.home_id].name,
        partner=person_ref(sim, c.partner_id) if c.partner_id else None,
        parents=[person_ref(sim, pid) for pid in c.parent_ids],
        children=[person_ref(sim, cid) for cid in c.children_ids],
        expecting_due_day=due,
        family_plan=c.family_plan,
    )


def agreement_view(sim: Simulation, ag: Agreement, viewer: str | None = None) -> AgreementView:
    terms = []
    for t in ag.terms:
        mine = viewer is not None and t.from_id == viewer
        terms.append(
            TermView(
                description=describe_term(sim, t),
                kind=t.kind.value,
                status=t.status.value,
                owed_by_citizen=mine,
                sincere=t.sincere if (mine or viewer is None) and not t.immediate else None,
                due=None
                if t.immediate
                else sim.clock.time_at(t.window_end).isoformat(timespec="minutes"),
                place=sim.name_of(t.location_id) if t.location_id else None,
            )
        )
    return AgreementView(
        id=ag.id,
        kind=ag.kind.value,
        description=ag.description,
        outcome=ag.outcome,
        made_tick=ag.made_tick,
        proposer=person_ref(sim, ag.proposer_id),
        parties=[person_ref(sim, pid) for pid in ag.parties],
        terms=terms,
    )


def citizen_agreements(sim: Simulation, c: Citizen) -> list[AgreementView]:
    mine = [a for a in sim.state.agreements.agreements if c.id in a.parties]
    mine.sort(key=lambda a: (not a.open, -a.made_tick, a.id))
    return [agreement_view(sim, a, c.id) for a in mine[:20]]


def promise_record(sim: Simulation, c: Citizen) -> PromiseRecord:
    kept = broken = 0
    for other in sim.state.citizens:
        rel = other.relationships.get(c.id)
        if rel is not None:
            kept += rel.promises_kept
            broken += rel.promises_broken
    return PromiseRecord(
        kept=kept,
        broken=broken,
        trustworthiness=c.trustworthiness,
        reputation_immune=is_immune(sim, c.id),
    )


def citizen_detail(sim: Simulation, c: Citizen) -> CitizenDetail:
    employer = sim.businesses.get(c.employer_id) if c.employer_id else None
    rels = []
    for rel in sorted(
        c.relationships.values(), key=lambda r: (-r.familiarity, -r.affinity, r.target_id)
    ):
        other = sim.citizens.get(rel.target_id)
        back = other.relationships.get(c.id) if other else None
        rels.append(
            RelationshipView(
                target_id=rel.target_id,
                name=sim.name_of(rel.target_id),
                label=rel.label,
                familiarity=round(rel.familiarity, 3),
                affinity=round(rel.affinity, 3),
                trust=round(rel.trust, 3),
                their_affinity=round(back.affinity, 3) if back else None,
                interactions=rel.interactions,
            )
        )
    return CitizenDetail(
        identity=identity(c),
        biography=c.biography,
        occupation=employer.name
        if employer
        else ("Unemployed" if c.is_adult else STAGE_LABELS[c.life_stage.value]),
        view=citizen_view(c),
        location_name=sim.locations[c.location_id].name if c.location_id else None,
        personality=c.personality,
        needs=c.needs,
        emotion=c.emotion,
        balance=c.balance,
        inventory=dict(c.inventory),
        income_today=c.income_today,
        income_yesterday=c.income_yesterday,
        spent_today=c.spent_today,
        skills=c.skills,
        days_employed=c.days_employed,
        days_unemployed=c.days_unemployed,
        goals=c.goals,
        intention=c.intention.kind.value if c.intention else None,
        relationships=rels[:40],
        memories=sorted(c.memories, key=lambda m: (-m.tick, m.id))[:30],
        beliefs=sorted(c.beliefs.values(), key=lambda b: (-b.learned_tick, b.key))[:30],
        decisions=list(reversed(c.recent_decisions)),
        actions=list(reversed(c.action_history)),
        reputation=c.reputation,
        died_tick=c.died_tick,
        family=family_view(sim, c),
        agreements=citizen_agreements(sim, c),
        promises=promise_record(sim, c),
    )


def relationship_graph(sim: Simulation, min_familiarity: float = 0.15) -> RelationshipGraph:
    nodes = [GraphNode(id=c.id, name=c.name, alive=c.alive) for c in sim.state.citizens]
    edges = [
        GraphEdge(
            source=c.id,
            target=rel.target_id,
            affinity=round(rel.affinity, 3),
            familiarity=round(rel.familiarity, 3),
            label=rel.label,
        )
        for c in sim.state.citizens
        for rel in c.relationships.values()
        if rel.familiarity >= min_familiarity
    ]
    return RelationshipGraph(nodes=nodes, edges=edges)
