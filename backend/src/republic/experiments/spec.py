"""What an experiment is: arms, seeds, days and mid-run interventions.

An experiment runs every arm on every seed. Arms with the same seed start from
the same town (same citizens, same houses, same random streams), so the only
difference between them is what the arm changes. The first arm is the
baseline the others are compared with.

An arm changes the world in two ways:

- `overrides`: config values set before the town is created, written as
  dotted paths into `SimulationConfig` (`"economy.initial_wealth_mean": 3000`).
- `interventions`: changes made at the start of a given day of the run
  (06:00, before the day's planning), see `interventions.py`.

Days count from the start of the run (day 0 begins at its first tick).

With `branch_day`, every seed first runs a shared history with the baseline's
overrides up to that day; each arm then continues from that snapshot and
applies its own overrides at that point (only values the engine reads during
the run have an effect then; values used only to build the town do not).

Python notes: `Annotated[A | B, Field(discriminator="kind")]` is a tagged
union, like a TypeScript union discriminated on `kind`.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, JsonValue, model_validator

from republic.simulation.config import GOVERNMENTS, SimulationConfig, government_preset


class _Intervention(BaseModel):
    day: int = Field(default=0, ge=0)
    note: str = ""


class SetConfig(_Intervention):
    """Set one config value mid-run, e.g. `economy.farm_food_per_worker_tick`.

    Give `value`, or `factor` to multiply the current (numeric) value.
    Only values the engine reads during the run change anything.
    """

    kind: Literal["set"] = "set"
    path: str
    value: JsonValue = None
    factor: float | None = None


class SetDeposit(_Intervention):
    """Change a natural resource (wild food, timber): its capacity and daily
    regrowth per founding citizen. `fill` tops it up to the new capacity."""

    kind: Literal["deposit"] = "deposit"
    resource: Literal["wild_food", "timber"]
    capacity_per_capita: float | None = Field(default=None, ge=0.0)
    regrowth_per_capita_per_day: float | None = Field(default=None, ge=0.0)
    fill: bool = False


class Redistribute(_Intervention):
    """Move money between living citizens so that each one's balance moves
    `share` of the way to the average (1.0 = everyone ends with the same).
    Through the ledger, reason `redistribution`; the total is unchanged."""

    kind: Literal["redistribute"] = "redistribute"
    share: float = Field(default=1.0, ge=0.0, le=1.0)


class NudgeTrait(_Intervention):
    """Change one personality trait of one founding citizen by `delta`."""

    kind: Literal["nudge_trait"] = "nudge_trait"
    citizen: int = Field(default=0, ge=0)  # index among the founding citizens
    trait: str = "extraversion"
    delta: float = 0.001


class SplitLanguages(_Intervention):
    """Give households different languages (Tower of Babel). Households are
    dealt into `count` languages in turn, in the order the town lists them.
    People with different languages cannot hold a conversation."""

    kind: Literal["languages"] = "languages"
    count: int = Field(default=4, ge=1, le=50)


class ReputationImmune(_Intervention):
    """The Ring of Gyges: these founding citizens' broken promises cost them
    nothing in how others see them (`agreements.reputation_immune`)."""

    kind: Literal["reputation_immune"] = "reputation_immune"
    citizens: list[int] = [0]  # indices among the founding citizens
    everyone: bool = False  # every citizen alive at the time instead


class RentCap(_Intervention):
    kind: Literal["rent_cap"] = "rent_cap"
    per_day: int | None = Field(default=None, ge=0)  # None removes the cap


class Evictions(_Intervention):
    kind: Literal["evictions"] = "evictions"
    allowed: bool = False


class SetMinds(_Intervention):
    """Give these founding citizens a model mind, or give them back the rules.

    To compare minds from the very start, set `minds.founders` (a list of
    indices) or `minds.model_share` in an arm's `overrides` instead.
    """

    kind: Literal["minds"] = "minds"
    citizens: list[int] = [0]  # indices among the founding citizens
    everyone: bool = False  # every citizen alive at the time instead
    mind: Literal["rules", "model"] = "model"


Intervention = Annotated[
    SetConfig
    | SetDeposit
    | Redistribute
    | NudgeTrait
    | SplitLanguages
    | ReputationImmune
    | RentCap
    | Evictions
    | SetMinds,
    Field(discriminator="kind"),
]


class Arm(BaseModel):
    """One version of the world."""

    name: str = Field(pattern=r"^[a-z0-9_]+$")
    description: str = ""
    # Starting government (see `GOVERNMENTS`): free, forbidden, off, ...
    government: str | None = None
    overrides: dict[str, JsonValue] = {}
    interventions: list[Intervention] = []

    @model_validator(mode="after")
    def _check_government(self) -> Arm:
        if self.government is not None and self.government not in GOVERNMENTS:
            raise ValueError(
                f"unknown government {self.government!r}; choose from {', '.join(GOVERNMENTS)}"
            )
        return self


class ExperimentSpec(BaseModel):
    name: str = Field(pattern=r"^[a-z0-9_]+$")
    title: str = ""
    question: str = ""
    description: str = ""
    population: int = Field(default=40, ge=2, le=2000)
    days: int = Field(default=60, ge=1, le=3650)
    seeds: list[int] = [1, 2, 3, 4, 5]
    arms: list[Arm] = Field(min_length=1)
    branch_day: int | None = Field(default=None, ge=0)
    # Start every arm from a saved town (a snapshot file from `republic run
    # --out` or the API). Days then count from the snapshot's moment. With
    # `reseed`, each seed gives the town fresh random streams, so seeds are
    # different futures of the same past; without it every seed is the same.
    snapshot: str | None = None
    reseed: bool = False
    # Metrics shown first in the comparison report.
    focus: list[str] = []
    # Founding citizens (by index) whose own outcome the report follows.
    subjects: list[int] = []
    # Groups of founding citizens (by index) the report compares with each other
    # in every arm. Indices beyond the population are ignored.
    groups: dict[str, list[int]] = {}
    # If set, the report ranks the arms by these metrics' means (higher is
    # better; ties broken by the next metric), e.g. the worst-off first.
    rank_by: list[str] = []
    # What the simulation cannot model about this experiment yet.
    limitations: list[str] = []

    @model_validator(mode="after")
    def _check(self) -> ExperimentSpec:
        names = [a.name for a in self.arms]
        if len(set(names)) != len(names):
            raise ValueError("arm names must be unique")
        if not self.seeds:
            raise ValueError("an experiment needs at least one seed")
        if self.snapshot is not None and self.branch_day is not None:
            raise ValueError("use either snapshot or branch_day, not both")
        if self.branch_day is not None and self.branch_day >= self.days:
            raise ValueError("branch_day must come before the last day")
        for arm in self.arms:
            for iv in arm.interventions:
                if iv.day >= self.days:
                    raise ValueError(f"{arm.name}: an intervention on day {iv.day} never happens")
                if self.branch_day is not None and iv.day < self.branch_day:
                    raise ValueError(
                        f"{arm.name}: an intervention on day {iv.day} falls in the shared "
                        f"history before branch_day {self.branch_day}"
                    )
            if self.snapshot is not None and arm.government is not None:
                raise ValueError(
                    f"{arm.name}: an arm that starts from a snapshot keeps the town's government"
                )
            if self.branch_day is not None and arm.government != self.baseline.government:
                raise ValueError(
                    f"{arm.name}: a branched arm starts from the shared history, so it keeps "
                    "the baseline's government"
                )
        return self

    @property
    def baseline(self) -> Arm:
        return self.arms[0]

    def arm(self, name: str) -> Arm:
        for a in self.arms:
            if a.name == name:
                return a
        raise KeyError(name)


def set_path(data: dict[str, JsonValue], path: str, value: JsonValue) -> None:
    """Set `a.b.c` in a nested dict, refusing paths that do not exist."""
    parts = path.split(".")
    node: JsonValue = data
    for part in parts[:-1]:
        if not isinstance(node, dict) or part not in node:
            raise ValueError(f"unknown config path {path!r}")
        node = node[part]
    if not isinstance(node, dict) or parts[-1] not in node:
        raise ValueError(f"unknown config path {path!r}")
    node[parts[-1]] = value


def build_config(spec: ExperimentSpec, arm: Arm, seed: int) -> SimulationConfig:
    """The starting config of one arm on one seed.

    Tier 3 always starts on the free mock provider; an arm may choose another
    only through an explicit `cognition.provider` override (the runner refuses
    that unless asked to allow it). Environment settings are never applied.
    """
    # Every arm gets the same name: the name is part of the run's first event,
    # and two arms that change nothing must give identical runs.
    base = SimulationConfig(name=spec.title or spec.name, seed=seed, population=spec.population)
    if arm.government is not None:
        base.institutions = government_preset(arm.government)
    data: dict[str, JsonValue] = base.model_dump(mode="json")
    for path, value in arm.overrides.items():
        set_path(data, path, value)
    return SimulationConfig.model_validate(data)


def uses_model(spec: ExperimentSpec) -> list[str]:
    """Arms that ask for a real Tier 3 provider (anything but the mock)."""
    out = []
    for arm in spec.arms:
        provider = arm.overrides.get("cognition.provider")
        if provider not in (None, "mock") or any(
            isinstance(iv, SetConfig) and iv.path == "cognition.provider" and iv.value != "mock"
            for iv in arm.interventions
        ):
            out.append(arm.name)
    return out
