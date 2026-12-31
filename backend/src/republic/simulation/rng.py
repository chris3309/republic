"""Named, seeded random number streams.

Every random draw in the simulation goes through one of these streams. Each
stream is a separate `random.Random` seeded from a hash of the master seed and
the stream's name, so adding a draw to one system does not shift the draws of
another. Stream states are part of snapshots.

Python notes: `random.Random` is a Mersenne Twister generator object. Its
`getstate()` returns a tuple `(version, tuple_of_625_ints, gauss_next)`, which
we convert to plain lists so it can be stored as JSON.
"""

from __future__ import annotations

import hashlib
import random
import uuid
from collections.abc import Sequence

from pydantic import BaseModel

STREAM_NAMES: tuple[str, ...] = (
    "init",
    "world",
    "decisions",
    "resolution",
    "social",
    "cognition",
    "demographics",
    "business",
    "housing",
    "civics",
    "agreements",
    "goals",
    "plans",
    "minds",
    "crime",
    "illness",
    "newcomers",
    "sex",
)


def derive_seed(master_seed: int, name: str) -> int:
    digest = hashlib.sha256(f"{master_seed}:{name}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


class RngState(BaseModel):
    """JSON-friendly copy of every stream's internal state."""

    master_seed: int
    streams: dict[str, list[int | list[int] | float | None]]


class RngStreams:
    def __init__(self, master_seed: int) -> None:
        self.master_seed = master_seed
        self._streams: dict[str, random.Random] = {
            name: random.Random(derive_seed(master_seed, name)) for name in STREAM_NAMES
        }

    def stream(self, name: str) -> random.Random:
        return self._streams[name]

    @property
    def init(self) -> random.Random:
        return self._streams["init"]

    @property
    def world(self) -> random.Random:
        return self._streams["world"]

    @property
    def decisions(self) -> random.Random:
        return self._streams["decisions"]

    @property
    def resolution(self) -> random.Random:
        return self._streams["resolution"]

    @property
    def social(self) -> random.Random:
        return self._streams["social"]

    @property
    def cognition(self) -> random.Random:
        return self._streams["cognition"]

    @property
    def demographics(self) -> random.Random:
        return self._streams["demographics"]

    @property
    def business(self) -> random.Random:
        return self._streams["business"]

    @property
    def housing(self) -> random.Random:
        return self._streams["housing"]

    @property
    def civics(self) -> random.Random:
        return self._streams["civics"]

    @property
    def agreements(self) -> random.Random:
        return self._streams["agreements"]

    @property
    def goals(self) -> random.Random:
        return self._streams["goals"]

    @property
    def plans(self) -> random.Random:
        return self._streams["plans"]

    @property
    def minds(self) -> random.Random:
        """Who has a model mind (minds/assignment.py), and nothing else."""
        return self._streams["minds"]

    @property
    def crime(self) -> random.Random:
        return self._streams["crime"]

    @property
    def illness(self) -> random.Random:
        return self._streams["illness"]

    @property
    def newcomers(self) -> random.Random:
        return self._streams["newcomers"]

    @property
    def sex(self) -> random.Random:
        """Whether each founder, newcomer and newborn is female or male, and nothing else."""
        return self._streams["sex"]

    # -- serialisation -------------------------------------------------
    def to_state(self) -> RngState:
        streams: dict[str, list[int | list[int] | float | None]] = {}
        for name, rng in self._streams.items():
            version, internal, gauss_next = rng.getstate()
            streams[name] = [version, list(internal), gauss_next]
        return RngState(master_seed=self.master_seed, streams=streams)

    @classmethod
    def from_state(cls, state: RngState) -> RngStreams:
        rngs = cls(state.master_seed)
        for name, (version, internal, gauss_next) in state.streams.items():
            assert isinstance(version, int)
            assert isinstance(internal, list)
            assert gauss_next is None or isinstance(gauss_next, float)
            rngs._streams[name].setstate((version, tuple(internal), gauss_next))
        return rngs


def seeded_uuid(rng: random.Random) -> str:
    """A UUID4-shaped identifier drawn from a seeded stream (reproducible)."""
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


def weighted_choice[T](rng: random.Random, items: Sequence[T], weights: Sequence[float]) -> T:
    total = sum(weights)
    if total <= 0:
        return items[rng.randrange(len(items))]
    pick = rng.random() * total
    acc = 0.0
    for item, weight in zip(items, weights, strict=True):
        acc += weight
        if pick < acc:
            return item
    return items[-1]
