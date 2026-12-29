"""Social interaction: who agrees to talk.

A conversation needs two awake citizens within interaction distance (or in the
same building or area) who have not already talked this tick. The target may
decline. What happens once they talk (turns, gossip, opinions, food sharing,
relationship changes) is in `agents/conversation.py`.

Information moves only through conversations, the notice board and direct
observation.
"""

from __future__ import annotations

from republic.agents.citizen import Activity, Citizen


def acceptance_probability(target: Citizen, initiator: Citizen) -> float:
    p = target.personality
    rel = target.relationships.get(initiator.id)
    affinity = rel.affinity if rel else 0.0
    busy = 0.2 if target.activity == Activity.WORKING else 0.0
    prob = 0.35 + 0.4 * p.extraversion + 0.3 * affinity + 0.1 * target.emotion.valence - busy
    return max(0.05, min(0.95, prob))


def willingness(giver: Citizen, receiver_id: str) -> float:
    rel = giver.relationships.get(receiver_id)
    p = giver.personality
    affinity = rel.affinity if rel else 0.0
    family = 0.35 if rel is not None and (rel.is_family or rel.is_partner) else 0.0
    return 0.5 * p.empathy + 0.35 * affinity + family - 0.3 * p.greed
