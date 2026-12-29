"""How things turn out becomes insight, and insight changes what people try next."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from conftest import make_sim
from republic.agents import experience, goals, planning, plans, reflection
from republic.agents.actions import Action, ActionKind, Scored
from republic.agents.citizen import (
    Activity,
    Approach,
    Attempt,
    Citizen,
    Experience,
    GoalKind,
    GoalStatus,
    Intention,
    IntentionKind,
    IntentionSource,
)
from republic.agents.observe_choices import decision_observation
from republic.agents.perception import citizen_context
from republic.agents.utility import score_candidates
from republic.cognition.prompt import user_message
from republic.cognition.provider import AllowedAction, CognitionRequest
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe
from republic.simulation.config import ReflectionConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.world.grid import LocationKind

DAY = 96
NOON = 24  # ticks from 06:00 to 12:00


@pytest.fixture
def ada(sim: Simulation) -> Citizen:
    """An unemployed adult at home, rested and fed, with nothing on their mind."""
    c = next(c for c in sim.alive if c.is_adult and c.employer_id is None)
    c.location_id = c.home_id
    c.position = sim.locations[c.home_id].entrance
    c.activity = Activity.IDLE
    c.needs.hunger, c.needs.energy = 20, 90
    c.personality.openness = c.personality.conscientiousness = 0.5
    sim._build_indexes()
    return c


def setting_out(
    sim: Simulation, c: Citizen, kind: IntentionKind, about: str | None = None
) -> Attempt:
    """They are at the right place and have just decided to do this."""
    place = {
        IntentionKind.SOCIALIZE: about,
        IntentionKind.FORAGE: sim.first_location(LocationKind.WILDS).id,
        IntentionKind.READ_BOARD: sim.first_location(LocationKind.SQUARE).id,
        IntentionKind.BUY_FOOD: sim.businesses[about].location_id
        if about in sim.businesses
        else "",
        IntentionKind.SEEK_JOB: sim.businesses[about].location_id
        if about in sim.businesses
        else "",
    }[kind]
    assert place
    c.location_id = place
    c.position = sim.locations[place].entrance
    c.intention = Intention(
        kind=kind,
        location_id=place,
        business_id=about if about in sim.businesses else None,
        source=IntentionSource.UTILITY,
        started_tick=sim.clock.tick,
        expires_tick=sim.clock.tick + 8,
    )
    sim._build_indexes()
    experience.set_out(sim, c)
    assert c.attempt is not None and c.attempt.about == about
    return c.attempt


def lived(c: Citizen, topic: str, about: str | None, *outcomes: float, tick: int = 0) -> None:
    for value in outcomes:
        c.experiences.append(
            Experience(topic=topic, about=about, tick=tick, outcome=value, text="It happened.")
        )


def scored(sim: Simulation, c: Citizen, kind: IntentionKind) -> list[Scored]:
    return [s for s in score_candidates(decision_observation(sim, c)) if s.kind == kind]


# -- experiences ---------------------------------------------------------------


def test_finding_a_shop_empty_is_an_experience_and_being_broke_is_not(
    sim: Simulation, ada: Citizen
) -> None:
    shop = sim.first_business_kind("grocery")
    clerk = sim.citizens[shop.member_ids[0]]
    sim.clock.tick = NOON
    clerk.location_id, clerk.activity = shop.location_id, Activity.WORKING
    buy = Action(citizen_id=ada.id, kind=ActionKind.BUY, business_id=shop.id, quantity=1)

    setting_out(sim, ada, IntentionKind.BUY_FOOD, shop.id)
    sim._apply([buy])
    experience.look_back(sim, ada)
    assert [e.outcome for e in ada.experiences] == [0.0]  # what anyone would expect

    money, ada.balance = ada.balance, 0
    setting_out(sim, ada, IntentionKind.BUY_FOOD, shop.id)
    sim._apply([buy])
    experience.look_back(sim, ada)
    assert len(ada.experiences) == 1

    ada.balance = money
    shop.inventory[FOOD] = 0
    setting_out(sim, ada, IntentionKind.BUY_FOOD, shop.id)
    sim._apply([buy])
    experience.look_back(sim, ada)
    assert ada.experiences[-1].outcome == -1.0
    assert ada.experiences[-1].text == f"I left {shop.name} with nothing."


def test_being_turned_down_for_a_job_counts_against_that_employer(
    sim: Simulation, ada: Citizen
) -> None:
    farm = sim.first_business_kind("farm")
    farm.open_positions = 0
    setting_out(sim, ada, IntentionKind.SEEK_JOB, farm.id)
    sim.priority = {ada.id: 0}
    sim._apply([Action(citizen_id=ada.id, kind=ActionKind.APPLY, business_id=farm.id)])
    experience.look_back(sim, ada)
    assert ada.attempt is None
    [e] = ada.experiences
    assert (e.topic, e.about, e.outcome) == ("seek_job", farm.id, -1.0)


def test_giving_up_halfway_teaches_nothing(sim: Simulation, ada: Citizen) -> None:
    setting_out(sim, ada, IntentionKind.FORAGE)
    experience.look_back(sim, ada)
    assert ada.attempt is None and ada.experiences == []


def test_a_trip_to_the_wilds_is_judged_by_what_it_brought(sim: Simulation, ada: Citizen) -> None:
    results = []
    for gathered in (0.0, 1.0, 2.0, 9.0):
        setting_out(sim, ada, IntentionKind.FORAGE)
        experience.tried(ada, IntentionKind.FORAGE, gathered > 0, gathered)
        experience.look_back(sim, ada)
        results.append(ada.experiences[-1].outcome)
    assert results == [-1.0, -0.5, 0.0, 1.0]


@pytest.mark.parametrize(("tone", "result"), [(None, -1.0), (0.2, 0.0), (0.35, 0.5), (-0.4, -1.0)])
def test_an_outing_is_judged_by_the_company(
    sim: Simulation, ada: Citizen, tone: float | None, result: float
) -> None:
    park = sim.first_location(LocationKind.PARK).id
    setting_out(sim, ada, IntentionKind.SOCIALIZE, park)
    experience.company(ada, ["someone"], tone)
    experience.look_back(sim, ada)
    assert ada.experiences[-1].outcome == pytest.approx(result)


def test_only_the_company_they_went_looking_for_counts(sim: Simulation, ada: Citizen) -> None:
    park = sim.first_location(LocationKind.PARK).id
    setting_out(sim, ada, IntentionKind.SOCIALIZE, park)
    ada.location_id = None  # still on the way there
    experience.company(ada, ["someone"], 0.9)
    assert ada.attempt is not None and ada.attempt.tries == 0
    ada.attempt = Attempt(kind=IntentionKind.VISIT, about="bob", started_tick=0)
    experience.company(ada, ["someone"], 0.9)
    assert ada.attempt.tries == 0
    experience.company(ada, ["someone", "bob"], 0.9)
    assert ada.attempt.worked == 1


def test_reaching_or_giving_up_a_goal_is_an_experience(sim: Simulation, ada: Citizen) -> None:
    for status in (GoalStatus.ACHIEVED, GoalStatus.ABANDONED):
        goal = goals._set_goal(sim, ada, GoalKind.MAKE_FRIENDS, {})
        goals._finish(sim, ada, goal, status)
    assert [(e.topic, e.about, e.outcome) for e in ada.experiences] == [
        ("goal", "make_friends", 1.0),
        ("goal", "make_friends", -1.0),
    ]


# -- reflecting ----------------------------------------------------------------


def test_people_think_things_over_at_home_once_enough_surprised_them(
    sim: Simulation, ada: Citizen
) -> None:
    rest = Action(citizen_id=ada.id, kind=ActionKind.REST)
    lived(ada, "forage", None, -1.0, 0.0, 0.0)
    sim._apply([rest])
    assert ada.insights == {} and len(ada.experiences) == 3
    lived(ada, "forage", None, -1.0)
    sim._apply([rest])
    assert ada.experiences == []
    insight = ada.insights["forage"]
    assert (insight.value, insight.evidence, insight.times) == (-0.5, 4.0, 4)
    assert insight.text == "There is little to find in the wilds."
    assert ada.reflections[-1].conclusions == [insight.text]
    assert sim.log.counts[EventType.REFLECTED.value] == 1
    assert ada.memories[-1].kind == MemoryKind.SEMANTIC


def test_open_conscientious_people_reflect_sooner(sim: Simulation, ada: Citizen) -> None:
    lived(ada, "forage", None, -1.0)
    reflection.quiet_moment(sim, ada)
    assert ada.reflections == []
    ada.personality.openness = ada.personality.conscientiousness = 1.0
    reflection.quiet_moment(sim, ada)
    assert len(ada.reflections) == 1


def test_what_they_expected_does_not_set_them_thinking(sim: Simulation, ada: Citizen) -> None:
    lived(ada, "forage", None, *[-1.0] * 8)
    reflection.reflect(sim, ada)
    lived(ada, "forage", None, -1.0)
    once_more = reflection.on_their_mind(sim, ada)
    ada.experiences = []
    lived(ada, "forage", None, 1.0)
    assert once_more < 0.25 and reflection.on_their_mind(sim, ada) > 1.75


def test_people_change_their_minds(sim: Simulation, ada: Citizen) -> None:
    park = sim.first_location(LocationKind.PARK)
    lived(ada, "socialize", park.id, -1.0, -1.0)
    reflection.reflect(sim, ada)
    assert ada.reflections[-1].conclusions == [
        f"{park.name} is not the place to find good company."
    ]
    lived(ada, "socialize", park.id, -1.0)
    reflection.reflect(sim, ada)
    assert ada.reflections[-1].conclusions == []  # nothing they did not know
    lived(ada, "socialize", park.id, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
    reflection.reflect(sim, ada)
    assert ada.insights[f"socialize:{park.id}"].value == pytest.approx(3 / 9, abs=1e-3)
    assert ada.reflections[-1].conclusions == [f"{park.name} is where I find good company."]
    assert sim.state.reflection_stats.changed == 1


def test_two_of_a_kind_make_a_general_insight(sim: Simulation, ada: Citizen) -> None:
    farm, workshop, grocery = (
        sim.first_business_kind(k).id for k in ("farm", "workshop", "grocery")
    )
    lived(ada, "seek_job", farm, -1.0)
    reflection.reflect(sim, ada)
    assert "seek_job" not in ada.insights
    lived(ada, "seek_job", workshop, -1.0)
    reflection.reflect(sim, ada)
    general = ada.insights["seek_job"]
    assert general.general and general.text == "Asking for work gets me nowhere."
    for biz in (farm, grocery):
        believe(ada, f"opening:{biz}", 1, KnowledgeSource.OBSERVATION, 0)
        believe(ada, f"wage:{biz}", 9, KnowledgeSource.OBSERVATION, 0)
    sim.clock.tick = NOON
    felt = {
        s.business_id: s.factors["experience"] for s in scored(sim, ada, IntentionKind.SEEK_JOB)
    }
    # One refusal there: a third sure. Two in all: half sure, and half of that carries over.
    assert felt[farm] == pytest.approx(-0.4 / 3, abs=1e-3)
    assert felt[grocery] == pytest.approx(-0.4 * 0.5 * 0.5, abs=1e-3)


# -- what it changes -----------------------------------------------------------


def test_experience_adds_one_recorded_factor_and_no_options(sim: Simulation, ada: Citizen) -> None:
    sim.clock.tick = NOON
    park, square = (sim.first_location(k).id for k in (LocationKind.PARK, LocationKind.SQUARE))
    before = {(s.kind, s.target): s for s in score_candidates(decision_observation(sim, ada))}
    assert not any("experience" in s.factors for s in before.values())
    lived(ada, "socialize", park, 1.0, 1.0)
    reflection.reflect(sim, ada)
    after = {(s.kind, s.target): s for s in score_candidates(decision_observation(sim, ada))}
    assert sorted(after) == sorted(before)
    changed = [k for k in after if after[k].utility != pytest.approx(before[k].utility)]
    assert changed == [(IntentionKind.SOCIALIZE, park)]
    assert after[IntentionKind.SOCIALIZE, park].factors["experience"] == pytest.approx(0.2)
    assert "experience" not in after[IntentionKind.SOCIALIZE, square].factors


def test_plans_and_goals_take_experience_into_account(sim: Simulation, ada: Citizen) -> None:
    park = sim.first_location(LocationKind.PARK).id
    lived(ada, "socialize", park, -1.0, -1.0)
    lived(ada, "goal", "make_friends", -1.0, -1.0)
    reflection.reflect(sim, ada)
    goal = goals._set_goal(sim, ada, GoalKind.MAKE_FRIENDS, {})
    view = decision_observation(sim, ada)
    options = planning.options(view, goal.kind, plans.outlook(sim, ada, goal), 5)
    learned = {o.approach: o.factors.get("insight") for o in options}
    assert learned == {
        Approach.MEET_IN_PARK: pytest.approx(-0.2),
        Approach.MEET_AT_SQUARE: None,
    }
    ada.goals, ada.needs.social = [], 100
    sim.cfg.goals.adoption_temperature = 10  # near enough a coin toss
    for _ in range(50):
        goals._take_on_new(sim, ada)
    taken = next(g for g in ada.goals if g.kind == GoalKind.MAKE_FRIENDS)
    assert taken.factors["experience"] == pytest.approx(-0.15)


def test_insights_without_influence_change_no_choice(sim: Simulation, ada: Citizen) -> None:
    lived(ada, "forage", None, 1.0, 1.0)
    reflection.reflect(sim, ada)
    sim.clock.tick = NOON
    assert "experience" in scored(sim, ada, IntentionKind.FORAGE)[0].factors
    sim.cfg.reflection.influence = 0
    assert "experience" not in scored(sim, ada, IntentionKind.FORAGE)[0].factors


def test_a_model_reads_the_lessons_but_not_twice(sim: Simulation, ada: Citizen) -> None:
    lived(ada, "forage", None, 1.0, 1.0)
    lived(ada, "read_board", None, 0.5, -0.5)  # nothing clear to say about this
    reflection.reflect(sim, ada)
    context = citizen_context(sim, ada, tags=["insight"])
    assert context.lessons == ["The wilds are well worth the trip."]
    assert not any("wilds" in m for m in context.memories)
    request = CognitionRequest(
        citizen_id=ada.id,
        tick=0,
        trigger="destitute",
        situation="",
        context=context,
        allowed_actions=[AllowedAction(id="a1", kind="rest", description="Rest")],
    )
    assert "The wilds are well worth the trip." in user_message(request)


# -- forgetting, switches, snapshots, bookkeeping ------------------------------


def test_insights_fade_so_people_try_again(sim: Simulation, ada: Citizen) -> None:
    farm, workshop = (sim.first_business_kind(k).id for k in ("farm", "workshop"))
    lived(ada, "seek_job", farm, -1.0, -1.0, -1.0)
    lived(ada, "seek_job", workshop, -1.0)
    reflection.reflect(sim, ada)
    pull = []
    while ada.insights:
        pull.append(decision_observation(sim, ada).leanings.get(f"seek_job:{farm}", 0.0))
        if f"seek_job:{workshop}" not in ada.insights:
            assert "seek_job" not in ada.insights  # nothing left to generalise from
        reflection.daily(sim)
    assert pull == sorted(pull) and 14 < len(pull) < 28
    assert sim.state.reflection_stats.faded == sim.state.reflection_stats.formed == 3


def test_what_nobody_thinks_about_slips_away(sim: Simulation, ada: Citizen) -> None:
    lived(ada, "forage", None, -1.0)
    sim.clock.tick = 3 * DAY
    reflection.daily(sim)
    assert len(ada.experiences) == 1
    sim.clock.tick += 1
    reflection.daily(sim)
    assert ada.experiences == [] and ada.insights == {}


def test_reflection_can_be_switched_off() -> None:
    sim = make_sim(reflection=ReflectionConfig(enabled=False))
    sim.run(DAY + 5)
    assert not any(c.attempt or c.experiences or c.insights for c in sim.state.citizens)
    assert EventType.REFLECTED.value not in sim.log.counts
    assert not any(
        "experience" in s.factors
        for c in sim.alive
        for d in c.recent_decisions
        for s in d.candidates
    )
    with pytest.raises(ValidationError):
        ReflectionConfig(doubt=0)


def test_snapshots_with_and_without_insights_continue(sim: Simulation) -> None:
    sim.run(DAY + 30)
    assert any(c.insights for c in sim.alive) and any(c.attempt for c in sim.alive)
    text = sim.snapshot_json()
    resumed = Simulation.from_snapshot_json(text)
    data = json.loads(text)
    for c in data["citizens"]:
        del c["attempt"], c["experiences"], c["insights"], c["reflections"]
    del data["reflection_stats"], data["config"]["reflection"]
    old = Simulation.from_snapshot_json(json.dumps(data))  # from before reflection
    for s in (sim, resumed, old):
        s.run(DAY)
    assert resumed.digest == sim.digest
    assert any(c.insights for c in old.alive) and check_invariants(old) == []


def test_every_insight_is_accounted_for_over_a_run() -> None:
    sim = make_sim(seed=3, invariant_check_interval=24)
    sim.run(6 * DAY)
    assert sim.invariant_violations == []
    m = sim.metrics
    assert m["reflections"] > 0 and m["minds_changed"] > 0
    assert m["insights_formed"] >= m["insights_held"] > 0
    assert any("experience" in dict(d.top_factors) for c in sim.alive for d in c.recent_decisions)
    c = next(c for c in sim.alive if c.insights)
    k, insight = next(iter(c.insights.items()))
    c.insights["elsewhere"] = insight
    assert any("filed under the wrong thing" in p for p in check_invariants(sim))
    del c.insights["elsewhere"], c.insights[k]
    assert "insights do not add up" in check_invariants(sim)
