"""The life story view: facts from the last finished tick plus the recorded history."""

from __future__ import annotations

from datetime import timedelta

from republic.api.schemas import LifeStory
from republic.persistence.repository import Repository
from republic.simulation.engine import Simulation
from republic.story.build import Told, tell
from republic.story.facts import StoryFacts
from republic.story.summary import fingerprint, kept_summary


def life_story(repo: Repository, sim: Simulation, facts: StoryFacts) -> tuple[LifeStory, Told]:
    sim_id = sim.state.simulation_id
    told = tell(repo, sim, sim_id, facts)
    now = sim.clock.start_time + timedelta(minutes=facts.as_of_tick * sim.clock.tick_minutes)
    story = LifeStory(
        as_of_tick=facts.as_of_tick,
        as_of_time=now.isoformat(),
        id=facts.id,
        first_name=facts.first_name,
        last_name=facts.last_name,
        age=facts.age,
        sex=facts.sex,
        life_stage=facts.life_stage,
        appearance=facts.appearance,
        mind=facts.mind,
        character=facts.biography,
        occupation=facts.occupation,
        home_name=facts.home_name,
        alive=facts.alive,
        died_day=None if facts.died_tick is None else facts.died_tick // facts.ticks_per_day + 1,
        parents=facts.parents,
        children=facts.children,
        timeline=told.timeline,
        people=told.people,
        money=told.money,
        lessons=facts.lessons,
        goals=facts.goals,
        record_from_day=told.record_from_day,
        summary=kept_summary(repo, sim_id, facts.id, fingerprint(told.timeline)),
    )
    return story, told
