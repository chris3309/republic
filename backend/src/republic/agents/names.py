"""First and last names for citizens.

Each sex has its own list of first names, and both lists are the same length:
a draw from either uses the random stream in the same way, so picking a
founder's sex never changes the draws for anyone after them
(docs/SIMULATION_RULES.md §3).
"""

from __future__ import annotations

FEMALE_NAMES = [
    "Ada", "Alma", "Anya", "Bea", "Cara", "Clara", "Dara", "Edith", "Elsa", "Esme",
    "Faye", "Flora", "Greta", "Hana", "Ida", "Ines", "Isla", "Jada", "Juno", "Kira",
    "Lena", "Lila", "Mabel", "Mara", "Mira", "Nell", "Nora", "Olga", "Opal", "Pia",
    "Rhea", "Rosa", "Sela", "Suri", "Tess", "Uma", "Vera", "Wren", "Yara", "Zoe",
]  # fmt: skip

MALE_NAMES = [
    "Abel", "Amos", "Arlo", "Basil", "Bram", "Bruno", "Cedric", "Cole", "Cyrus", "Dell",
    "Dov", "Eli", "Emil", "Ezra", "Felix", "Gus", "Hal", "Hugo", "Ira", "Ivo",
    "Joel", "Jonas", "Kai", "Lars", "Levi", "Lio", "Milo", "Nico", "Odin", "Omar",
    "Otto", "Quinn", "Rafe", "Sami", "Silas", "Tam", "Theo", "Vito", "Yuri", "Zane",
]  # fmt: skip

LAST_NAMES = [
    "Alder", "Ashby", "Barrow", "Birch", "Bramley", "Calder", "Carrow", "Dunmore",
    "Ellery", "Fairley", "Fenn", "Garrick", "Hale", "Harlan", "Hollis", "Ivers",
    "Keld", "Larkin", "Lowe", "Marsh", "Mercer", "Norland", "Orme", "Pell",
    "Quarles", "Rook", "Sable", "Selby", "Thorne", "Tilney", "Varga", "Wick",
    "Yarrow", "Voss", "Brannock", "Cobb", "Dray", "Emberly", "Frost", "Gale",
]  # fmt: skip

# Every first name, women's first. No name is on both lists.
FIRST_NAMES = FEMALE_NAMES + MALE_NAMES
