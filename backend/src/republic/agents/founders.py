"""Names, ages and sexes someone picked for the people who found the town.

All of it is optional. What is left out stays as the seed draws it, and a choice
for one person changes nobody else: the draws are made either way, and thrown
away where something else was picked (docs/SIMULATION_RULES.md §3).
"""

from __future__ import annotations

import unicodedata

from pydantic import BaseModel, Field, field_validator

from republic.agents.sex import Sex

YOUNGEST = 18  # founders are adults: nobody in town would be a child's parent
OLDEST = 100
LONGEST_NAME = 30
ALSO_IN_NAMES = " -'.\u2019"  # the last one is the curly apostrophe


class ChosenFounder(BaseModel):
    """One founding citizen; None is "as drawn"."""

    first_name: str | None = None
    last_name: str | None = None
    age: int | None = Field(default=None, ge=YOUNGEST, le=OLDEST)
    sex: Sex | None = None

    @field_validator("first_name", "last_name")
    @classmethod
    def _tidy(cls, name: str | None) -> str | None:
        # Names go into events, conversations and what a model is told, so they
        # are held to what a name looks like. Letters of any script will do.
        name = " ".join(unicodedata.normalize("NFC", name or "").split())
        if not name:
            return None
        if len(name) > LONGEST_NAME:
            raise ValueError(f"A name can have {LONGEST_NAME} characters at most.")
        # Python note: every character has a Unicode category; those starting
        # with L are letters, those with M the marks that some scripts put on them.
        kinds = [unicodedata.category(ch)[0] for ch in name if ch not in ALSO_IN_NAMES]
        if "L" not in kinds or any(kind not in "LM" for kind in kinds):
            raise ValueError(
                "A name can have letters, spaces, hyphens, apostrophes and full stops only."
            )
        return name

    @property
    def full_name(self) -> tuple[str, str] | None:
        """First and last name if both were picked."""
        if self.first_name is None or self.last_name is None:
            return None
        return self.first_name, self.last_name


def check_founders(founders: list[ChosenFounder], population: int) -> None:
    """Raises ValueError if these cannot be the first people of the town."""
    if len(founders) > population:
        raise ValueError(f"{len(founders)} founders were picked for a town of {population}.")
    seen: list[tuple[str, str]] = []
    for founder in founders:
        name = founder.full_name
        if name is not None and name in seen:
            raise ValueError(f"Two founders are called {' '.join(name)}. Names have to differ.")
        if name is not None:
            seen.append(name)


class Naming:
    """Gives every founder a name nobody else has: the one picked for them, or
    the one drawn. If somebody's drawn name is taken, they get the next one on
    the list instead, without another draw."""

    def __init__(
        self,
        chosen: list[ChosenFounder],
        first_names: dict[Sex, list[str]],
        last_names: list[str],
    ) -> None:
        self.chosen = chosen
        self.first_names = first_names  # by sex
        self.last_names = last_names
        # Only looked up in, never iterated.
        self.taken = {f.full_name for f in chosen if f.full_name is not None}

    def name(self, index: int, first: str, last: str, sex: Sex) -> tuple[str, str]:
        """The name of the founder at `index`, of `sex`, for whom `first` and
        `last` were drawn."""
        choice = self.choice(index)
        if choice.full_name is not None:
            return choice.full_name  # kept free for them from the start
        first, last = choice.first_name or first, choice.last_name or last
        if (first, last) in self.taken:
            first, last = self._another(first, last, choice, sex)
        self.taken.add((first, last))
        return first, last

    def choice(self, index: int) -> ChosenFounder:
        return self.chosen[index] if index < len(self.chosen) else ChosenFounder()

    def _another(self, first: str, last: str, choice: ChosenFounder, sex: Sex) -> tuple[str, str]:
        # Whichever half was picked stays as it is.
        if choice.first_name is None:
            others = [(name, last) for name in _after(self.first_names[sex], first)]
        else:
            others = [(first, name) for name in _after(self.last_names, last)]
        for name in others:
            if name not in self.taken:
                return name
        n = 2
        while (first, f"{last} {n}") in self.taken:
            n += 1
        return first, f"{last} {n}"


def _after(names: list[str], name: str) -> list[str]:
    """The list from the entry behind `name` on, and round to it again."""
    start = names.index(name) + 1 if name in names else 0
    return names[start:] + names[:start]
