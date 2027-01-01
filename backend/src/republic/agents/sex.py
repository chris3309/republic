"""A citizen's sex, and the words that go with it."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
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


def sexes_for_old_save(
    names: Mapping[str, str], couples: Iterable[tuple[str, str]]
) -> dict[str, Sex]:
    """Sexes for everyone in a town saved before citizens had one.

    `names` are first names by citizen id. `couples` are pairs who are partners
    or have a child together, the most important first: each is made a woman and
    a man, so that couples can go on having children. Within that, as many people
    as possible get the sex their name suggests. A pair that cannot be a woman
    and a man because of the pairs before it is left as it falls.
    """
    sexes = {cid: sex_for_old_save(name, cid) for cid, name in names.items()}
    # Everyone linked by couples forms a group, which splits into two sides of
    # opposite sexes. At first everyone is a group of their own.
    groups = {cid: ([cid], list[str]()) for cid in names}
    for a, b in couples:
        if a not in groups or b not in groups or groups[a] is groups[b]:
            continue
        one, two = groups[a], groups[b]
        a_side, b_side = int(a in one[1]), int(b in two[1])
        # b's side joins the side that a is not on.
        one[1 - a_side].extend(two[b_side])
        one[a_side].extend(two[1 - b_side])
        for cid in (*two[0], *two[1]):
            groups[cid] = one
    for cid in names:
        left, right = groups[cid]
        if cid != left[0] or not right:
            continue  # once for each group, and only where there is a couple
        women_left = sum(sexes[c] is Sex.FEMALE for c in left)
        men_right = sum(sexes[c] is Sex.MALE for c in right)
        fits = women_left + men_right
        others = len(left) + len(right) - fits
        # On a tie, whoever was linked first keeps the sex their name suggests.
        left_sex = sexes[cid] if fits == others else Sex.FEMALE if fits > others else Sex.MALE
        right_sex = Sex.MALE if left_sex is Sex.FEMALE else Sex.FEMALE
        sexes |= dict.fromkeys(left, left_sex) | dict.fromkeys(right, right_sex)
    return sexes
