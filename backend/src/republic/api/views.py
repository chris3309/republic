"""Build API views from engine state. Read-only: never mutates the simulation."""

from __future__ import annotations

from republic.agents.citizen import Citizen
from republic.agents.insight_choices import confidence
from republic.agreements.keeping import describe_term, is_immune
from republic.agreements.models import Agreement
from republic.analytics.minds import mind_overview
from republic.api.crime_views import crime_overview, crime_record
from republic.api.refs import person_ref
from republic.api.schemas import (
    AgreementList,
    AgreementView,
    BusinessRef,
    BusinessView,
    CitizenDetail,
    CitizenIdentity,
    CitizenView,
    CivicOverview,
    DriveView,
    FamilyView,
    GraphEdge,
    GraphNode,
    HousingView,
    InsightView,
    InstitutionView,
    MindsView,
    PersonRef,
    PromiseRecord,
    PropertyView,
    RelationshipGraph,
    RelationshipView,
    SimulationSummary,
    TallyEntry,
    TermView,
    VentureView,
    VoteView,
    WorldView,
)
from republic.crime.record import guard_post, sentence_of
from republic.economy.ledger import FOOD
from republic.housing.models import Property
from republic.housing.registry import (
    adult_residents,
    housing_on,
    is_vacant,
    owned_by,
    owner_lives_in,
    rent_share_per_day,
    residents,
    tenure,
)
from republic.institutions import civics
from republic.institutions.models import Institution, Procedure
from republic.institutions.rules import REGISTRY
from republic.simulation.engine import Simulation

PATH_PREVIEW = 16
STAGE_LABELS = {"infant": "Infant", "child": "Child", "adolescent": "Teenager", "adult": "Adult"}


def summary(
    sim: Simulation,
    running: bool,
    speed: float,
    parent_id: str | None,
    held_back: bool = False,
    failure: str | None = None,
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
        held_back=held_back,
        failure=failure,
    )


def insight_views(sim: Simulation, c: Citizen) -> list[InsightView]:
    """What experience taught them, with what weighs most on their choices first."""
    views = [
        InsightView(
            **i.model_dump(),
            confidence=round(confidence(i, sim.cfg.reflection), 4),
            told_by=[sim.name_of(pid) for pid in i.advisers],
        )
        for i in c.insights.values()
    ]
    return sorted(views, key=lambda v: (-abs(v.value) * v.confidence, v.topic, v.about or ""))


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
        sex=c.sex,
        life_stage=c.life_stage.value,
        home_id=c.home_id,
        appearance=c.appearance,
        mind=c.mind,
    )


def business_views(sim: Simulation) -> list[BusinessView]:
    """Every business, open or closed (closed ones are kept for history)."""
    tpd = sim.clock.ticks_per_day

    def day(tick: int | None) -> int | None:
        return None if tick is None else tick // tpd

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
            status=b.status.value,
            owner_id=b.owner_id,
            owner_name=sim.name_of(b.owner_id) if b.owner_id else None,
            founder_name=sim.name_of(b.founder_id) if b.founder_id else None,
            founded_day=day(b.founded_tick),
            closed_day=day(b.closed_tick),
            closure_reason=b.closure_reason,
            capital_invested=b.capital_invested,
            owner_drawn=b.owner_drawn,
            arrears=sum(b.arrears.values()),
            insolvent_days=b.insolvent_days,
            profit_yesterday=b.yesterday.profit,
            pricing=b.pricing,
        )
        for b in sim.state.businesses
    ]


def property_view(sim: Simulation, p: Property) -> PropertyView:
    owner = sim.citizens.get(p.owner_id)
    lease = p.lease
    return PropertyView(
        house_id=p.house_id,
        name=sim.locations[p.house_id].name,
        owner_id=p.owner_id,
        owner_name=sim.name_of(p.owner_id),
        owner_alive=owner is not None and owner.alive,
        owner_lives_here=owner_lives_in(sim, p),
        residents=len(residents(sim, p.house_id)),
        adults=len(adult_residents(sim, p.house_id)),
        capacity=sim.locations[p.house_id].capacity,
        vacant=is_vacant(sim, p),
        rented=lease is not None,
        rent_per_day=lease.rent_per_day if lease else p.rent_per_day,
        asking_rent_per_day=p.rent_per_day,
        arrears=lease.arrears if lease else 0,
        missed_payments=lease.missed_payments if lease else 0,
        for_sale=p.for_sale,
        asking_price=p.asking_price,
        value=p.value,
        sales=sum(1 for t in p.history if t.reason == "sale"),
    )


def property_views(sim: Simulation) -> list[PropertyView]:
    if not housing_on(sim):
        return []
    return [property_view(sim, p) for p in sim.state.housing.properties]


def housing_view(sim: Simulation, c: Citizen) -> HousingView:
    home_name = sim.locations[c.home_id].name
    if not housing_on(sim):
        return HousingView(
            tenure=None,
            home_name=home_name,
            landlord=None,
            house_rent_per_day=0,
            rent_share_per_day=0,
            arrears=0,
            missed_payments=0,
            next_rent_day=None,
            owned=[],
            plan=None,
        )
    prop = sim.properties.get(c.home_id)
    lease = prop.lease if prop else None
    landlord = person_ref(sim, prop.owner_id) if prop and lease else None
    return HousingView(
        tenure=tenure(sim, c).value,
        home_name=home_name,
        landlord=landlord,
        house_rent_per_day=lease.rent_per_day if lease else 0,
        rent_share_per_day=rent_share_per_day(sim, c),
        arrears=lease.arrears if lease else 0,
        missed_payments=lease.missed_payments if lease else 0,
        next_rent_day=lease.next_due_tick // sim.clock.ticks_per_day if lease else None,
        owned=[property_view(sim, p) for p in owned_by(sim, c.id)],
        plan=c.housing_plan,
    )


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
        properties=property_views(sim),
        metrics=sim.metrics,
    )


def family_view(sim: Simulation, c: Citizen) -> FamilyView:
    from republic.demographics.births import mother_of  # avoid an import cycle

    due: int | None = None
    carrying = False
    for preg in sim.state.pregnancies:
        if c.id in preg.parent_ids:
            due = preg.due_tick // sim.clock.ticks_per_day
            carrying = mother_of(sim, preg).id == c.id
    return FamilyView(
        life_stage=c.life_stage.value,
        generation=c.generation,
        home_name=sim.locations[c.home_id].name,
        partner=person_ref(sim, c.partner_id) if c.partner_id else None,
        parents=[person_ref(sim, pid) for pid in c.parent_ids],
        children=[person_ref(sim, cid) for cid in c.children_ids],
        expecting_due_day=due,
        carrying=carrying,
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


def agreement_list(sim: Simulation, open_only: bool = False) -> AgreementList:
    """Open agreements and those closed in the last few days, newest first."""
    found = [a for a in sim.state.agreements.agreements if a.open or not open_only]
    found.sort(key=lambda a: (-a.made_tick, a.id))
    return AgreementList(
        as_of_tick=sim.clock.tick, agreements=[agreement_view(sim, a) for a in found[:200]]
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


def occupation(sim: Simulation, c: Citizen) -> str:
    held = sentence_of(sim, c)
    if held is not None:
        return "In jail, sentenced to death" if held.to_die else "In jail"
    employer = sim.businesses.get(c.employer_id) if c.employer_id else None
    if employer:
        return f"Owner, {employer.name}" if employer.owner_id == c.id else employer.name
    if guard_post(sim, c) is not None:
        return "Town guard"
    return "Unemployed" if c.is_adult else STAGE_LABELS[c.life_stage.value]


def citizen_detail(sim: Simulation, c: Citizen) -> CitizenDetail:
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
        as_of_tick=sim.clock.tick,
        identity=identity(c),
        biography=c.biography,
        occupation=occupation(sim, c),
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
        past_goals=list(reversed(c.past_goals)),
        insights=insight_views(sim, c),
        reflections=list(reversed(c.reflections)),
        experiences=list(reversed(c.experiences)),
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
        owns=[
            BusinessRef(id=b.id, name=b.name, open=b.is_open, owner=b.owner_id == c.id)
            for b in sim.state.businesses
            if b.owner_id == c.id or b.founder_id == c.id
        ],
        venture=VentureView(
            decision=c.venture_decision, plan=c.venture, ventures_failed=c.ventures_failed
        )
        if c.venture_decision or c.venture or c.ventures_failed
        else None,
        housing=housing_view(sim, c),
        civic=c.civic,
        crime=crime_record(sim, c),
        roles=civic_roles(sim, c),
        day_plan=c.day_plan,
        mind_log=list(reversed(c.mind_log)),
        minds_waiting=[
            w.request.question for w in sim.state.minds.waiting if w.request.citizen_id == c.id
        ],
    )


def minds_view(sim: Simulation) -> MindsView:
    # Python note: `**` passes the fields of one object as arguments to another.
    return MindsView(as_of_tick=sim.clock.tick, **dict(mind_overview(sim)))


def civic_roles(sim: Simulation, c: Citizen) -> list[str]:
    roles: list[str] = []
    for inst in sim.state.institutions:
        if inst.leader_id == c.id:
            title = "Ruler" if inst.procedure == Procedure.DECREE else "Leader"
            roles.append(f"{title} of the {inst.name}")
        elif c.id in inst.member_ids:
            roles.append(f"Member of the {inst.name}")
    for drive in sim.state.drives:
        if drive.organizer_id == c.id:
            roles.append("Organising a drive to found a council")
        elif c.id in drive.signer_ids:
            roles.append("Signed the drive to found a council")
    return roles


def institution_view(sim: Simulation, inst: Institution) -> InstitutionView:
    def refs(ids: list[str]) -> list[PersonRef]:
        return [person_ref(sim, cid) for cid in ids if cid in sim.citizens]

    votes: list[VoteView] = []
    for v in reversed(inst.votes[-15:]):
        kind = "decree" if inst.procedure == Procedure.DECREE and v.kind != "election" else v.kind
        votes.append(
            VoteView(
                tick=v.tick,
                day=v.day,
                kind=kind,
                title=v.title,
                proposer=person_ref(sim, v.proposer_id) if v.proposer_id else None,
                rule_type=v.rule_type,
                yes=refs(v.yes_ids),
                no=refs(v.no_ids),
                abstained=v.abstained,
                attendance=v.attendance,
                members=v.members,
                passed=v.passed,
                tally=[
                    TallyEntry(person=person_ref(sim, cid), votes=n)
                    for cid, n in sorted(v.tally.items(), key=lambda kv: (-kv[1], kv[0]))
                ],
                winner=person_ref(sim, v.winner_id) if v.winner_id else None,
                factors=v.factors,
            )
        )
    return InstitutionView(
        id=inst.id,
        name=inst.name,
        kind=inst.institution_kind.value,
        procedure=inst.procedure.value,
        location_id=inst.location_id,
        location_name=sim.locations[inst.location_id].name,
        founded_tick=inst.founded_tick,
        founded_day=inst.founded_tick // sim.clock.ticks_per_day,
        founders=refs(inst.founder_ids),
        members=refs(inst.member_ids),
        leader=person_ref(sim, inst.leader_id) if inst.leader_id else None,
        leader_since_tick=inst.leader_since_tick,
        next_election_day=inst.next_election_day,
        quorum=civics.quorum(sim, inst),
        treasury=inst.balance,
        treasury_food=inst.inventory.get(FOOD, 0),
        laws=inst.laws,
        repealed=list(reversed(inst.repealed[-10:])),
        votes=votes,
        meetings_held=inst.meetings_held,
        meetings_failed=inst.meetings_failed,
        records=[r.text for r in reversed(inst.records[-15:])],
    )


def civic_overview(sim: Simulation) -> CivicOverview:
    cfg = sim.cfg.institutions
    return CivicOverview(
        as_of_tick=sim.clock.tick,
        enabled=cfg.enabled,
        founding_allowed=cfg.founding_allowed,
        ruler_mode=cfg.ruler.value,
        meeting_minute=cfg.meeting_minute,
        needed_signatures=civics.needed_signatures(sim),
        institutions=[institution_view(sim, i) for i in sim.state.institutions],
        drives=[
            DriveView(
                id=d.id,
                kind=d.kind.value,
                organizer=person_ref(sim, d.organizer_id),
                signers=[person_ref(sim, cid) for cid in d.signer_ids],
                needed=d.needed,
                started_tick=d.started_tick,
                expires_tick=d.expires_tick,
            )
            for d in sim.state.drives
        ],
        stats=sim.civic_stats,
        crime=crime_overview(sim),
        rule_types={
            name: REGISTRY[name].label for name in civics.rule_types(sim) if name in REGISTRY
        },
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
    return RelationshipGraph(as_of_tick=sim.clock.tick, nodes=nodes, edges=edges)
