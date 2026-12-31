"""A citizen's sex, and the words that go with it."""

from __future__ import annotations

import hashlib
from enum import StrEnum

from republic.agents.names import FEMALE_NAMES, MALE_NAMES


class Sex(StrEnum):
    """Biological sex, set at founding, arrival or birth and never changed. It
    decides who can have a child with whom and who carries the pregnancy
    (demographics/births.py). Skills, traits and choices do not depend on it."""

    FEMALE = "female"
    MALE = "male"

    @property
    def they(self) -> str:
        return "she" if self is Sex.FEMALE else "he"

    @property
    def them(self) -> str:
        return "her" if self is Sex.FEMALE else "him"

    @property
    def their(self) -> str:
        return "her" if self is Sex.FEMALE else "his"

    def noun(self, adult: bool) -> str:
        """ "woman" or "man"; "girl" or "boy" for a child."""
        if self is Sex.FEMALE:
            return "woman" if adult else "girl"
        return "man" if adult else "boy"


def sex_for_old_save(first_name: str, citizen_id: str) -> Sex:
    """The sex of a citizen saved before citizens had one: by their first name
    where it is on one of the lists, else by their id (the same every time)."""
    if first_name in FEMALE_NAMES:
        return Sex.FEMALE
    if first_name in MALE_NAMES:
        return Sex.MALE
    digest = hashlib.sha256(citizen_id.encode()).digest()
    return Sex.FEMALE if digest[0] % 2 == 0 else Sex.MALE
