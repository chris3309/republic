"""Who has a model mind.

A citizen's `mind` is "rules" (the scores and chances in the rest of the
engine) or "model" (minds/desk.py puts their bigger decisions to a language
model as multiple-choice questions). Founders are assigned when the town is
created and children take after a parent. All draws use the `minds` random
stream, so two runs of a seed that differ only in who has a model mind start
from the same town.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.minds.models import Mind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def uses_model(sim: Simulation, c: Citizen) -> bool:
    """Whether a model makes this citizen's decisions today. Minors decide by
    the rules whatever their mind, and so does everyone with cognition off."""
    return c.mind == "model" and sim.cfg.cognition.enabled and c.is_adult


def in_use(sim: Simulation) -> bool:
    """Whether anyone here has, or had when they died, a model mind. In such a
    town the model speaks and decides for them alone: everyone else goes by the
    rules, always, also after the last model mind has died."""
    return sim.cfg.cognition.enabled and any(c.mind == "model" for c in sim.state.citizens)


def set_mind(sim: Simulation, c: Citizen, mind: Mind) -> None:
    c.mind = mind
    if mind == "model" and c.mind_seed == 0:
        # Every question this citizen is ever asked derives its seed from this.
        c.mind_seed = sim.rng.minds.getrandbits(32) | 1


def assign_founders(sim: Simulation) -> None:
    cfg = sim.cfg.minds
    founders = sim.state.citizens
    if cfg.founders:
        chosen = [i for i in range(len(founders)) if i in cfg.founders]
    elif cfg.model_share > 0:
        count = round(cfg.model_share * len(founders))
        chosen = sorted(sim.rng.minds.sample(range(len(founders)), count))
    else:
        return
    for i in chosen:
        set_mind(sim, founders[i], "model")


def inherit_mind(sim: Simulation, child: Citizen, parents: list[Citizen]) -> None:
    if not sim.cfg.minds.inherit:
        return
    minds = [p.mind for p in parents]
    # Only parents who differ leave anything to chance.
    mind = minds[0] if all(m == minds[0] for m in minds) else sim.rng.minds.choice(minds)
    if mind == "model":
        set_mind(sim, child, mind)
