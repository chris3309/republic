"""Every kind of decision, in one place: importing this module registers them.

Python note: a module's code runs once, when it is first imported, and each of
the modules below calls `register` there. A new mechanic adds its module here.
"""

from __future__ import annotations

from republic.minds import (
    aims,
    business,
    civic,
    crime,
    crisis,
    family,
    home,
    lessons,
    morning,
    promises,
)
from republic.minds.registry import REGISTRY, DecisionKind

MODULES = (crisis, family, home, business, promises, civic, aims, morning, lessons, crime)
KINDS: dict[str, DecisionKind] = REGISTRY
