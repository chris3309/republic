"""Laws a council starts with (`institutions.founding_laws`)."""

from __future__ import annotations

import pytest

from republic.events.models import EventType
from republic.experiments.presets import preset
from republic.institutions import civics
from republic.institutions.rules import outlook
from republic.simulation.config import FoundingLaw, SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from test_justice import council

JAIL = FoundingLaw(rule_type="theft_jail", params={"days": 5})


def config(*laws: FoundingLaw, jail: bool = True) -> SimulationConfig:
    cfg = SimulationConfig(population=12, seed=5)
    cfg.crime.enabled, cfg.crime.jail = True, jail
    cfg.institutions.founding_laws = list(laws)
    return cfg


def test_a_council_starts_with_its_laws_and_can_repeal_them() -> None:
    sim = Simulation.create(config(JAIL))
    assert sim.state.institutions == []
    inst = council(sim)
    law = inst.law_of("theft_jail")
    assert law is not None and law.params == {"days": 5} and law.proposer_id is None
    assert inst.votes == []  # nobody voted on it
    member = sim.citizens[inst.member_ids[0]]
    assert member.beliefs[f"law:{inst.id}:theft_jail"].value == 5
    assert any(n.kind == "law" and n.value == 5 for n in sim.state.notices)
    enacted = [e for e in sim.log.recent if e.type == EventType.LAW_ENACTED]
    assert len(enacted) == 1 and "starts out with" in enacted[0].message

    view = outlook(sim, member, inst)
    assert "repeal" not in [o.action for o in civics.options_for(sim, inst, view)]
    sim.clock.tick += sim.cfg.institutions.revisit_days * sim.clock.ticks_per_day
    assert "repeal" in [o.action for o in civics.options_for(sim, inst, view)]
    assert check_invariants(sim) == []


@pytest.mark.parametrize(
    ("law", "jail"),
    [
        (JAIL, False),  # this town has no jail
        (FoundingLaw(rule_type="curfew", params={"hour": 22}), True),
        (FoundingLaw(rule_type="theft_jail", params={"years": 5}), True),
    ],
)
def test_a_town_refuses_founding_laws_it_cannot_have(law: FoundingLaw, jail: bool) -> None:
    with pytest.raises(ValueError, match="law"):
        Simulation.create(config(law, jail=jail))


def test_the_preset_only_differs_in_the_laws_councils_start_with() -> None:
    arms = preset("punishment_from_the_start").arms
    laws = "institutions.founding_laws"
    rest = [{k: v for k, v in a.overrides.items() if k != laws} for a in arms]
    assert rest[0] == rest[1] == rest[2]
    assert len({str(a.overrides[laws]) for a in arms}) == 3
