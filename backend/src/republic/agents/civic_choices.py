"""Score civic actions from the citizen's own view and membership rights."""

from republic.agents.actions import Scored
from republic.agents.citizen import IntentionKind
from republic.agents.observation import CitizenObservation
from republic.institutions.models import InstitutionKind

RESOLVE = 0.8  # the pull of having decided to found or join a council


def civic_candidates(c: CitizenObservation) -> list[Scored]:
    view = c.civic
    if view is None:
        return []
    p = c.personality
    minute = c.clock.minute_of_day
    out: list[Scored] = []
    daytime = 8 * 60 <= minute < 19 * 60
    prob = view.probability

    # A model mind that has settled this for itself (minds/civic.py) goes, or does not.
    resolve = {"resolve": RESOLVE} if view.joins else {}
    willing = view.supports and view.joins is not False

    if view.council_id is None and willing and daytime:
        if view.may_start:
            out.append(
                Scored(
                    kind=IntentionKind.FOUND_INSTITUTION,
                    location_id=c.square_id,
                    institution_id=InstitutionKind.COUNCIL.value,
                    factors={
                        "conviction": 1.2 * (prob - 0.5),
                        "initiative": 0.4 * (p.ambition + p.status_desire + p.extraversion) / 3,
                        "effort": -0.55,
                        **resolve,
                    },
                    duration_ticks=c.clock.ticks_for_minutes(120),
                )
            )
        elif view.drive_id is not None:
            out.append(
                Scored(
                    kind=IntentionKind.JOIN_INSTITUTION,
                    location_id=c.square_id,
                    institution_id=view.drive_id,
                    factors={
                        "conviction": 1.0 * (prob - 0.4),
                        "organizer": 0.35 * view.organizer_affinity,
                        "effort": -0.35,
                        **resolve,
                    },
                    duration_ticks=c.clock.ticks_for_minutes(120),
                )
            )

    if view.council_id is None:
        return out
    if not view.member and willing and daytime:
        out.append(
            Scored(
                kind=IntentionKind.JOIN_INSTITUTION,
                location_id=c.square_id,
                institution_id=view.council_id,
                factors={
                    "conviction": 0.9 * (prob - 0.45),
                    "friends_inside": view.friends_inside,
                    "effort": -0.4,
                    **resolve,
                },
                duration_ticks=c.clock.ticks_for_minutes(120),
            )
        )
    start = view.meeting_minute - view.meeting_call_minutes
    if view.can_attend and start <= minute < view.meeting_minute:
        h = c.needs.hunger / 100
        e = c.needs.energy / 100
        out.append(
            Scored(
                kind=IntentionKind.ATTEND_MEETING,
                location_id=c.square_id,
                institution_id=view.council_id,
                factors={
                    "duty": 0.25 + 0.35 * p.conscientiousness,
                    "grievance": 0.4 * view.grievance,
                    "stake": 0.6 * view.stake,
                    "status": 0.25 * p.status_desire,
                    "leader": 0.35 if view.leader else 0.0,
                    "election": 0.2 * p.ambition if view.election_due else 0.0,
                    "fatigue": -0.6 * (1 - e) ** 2,
                    "hunger": -0.7 * h**2,
                    "effort": -0.25,
                },
                duration_ticks=max(1, (view.meeting_minute - minute) // c.clock.tick_minutes + 1),
            )
        )
    return out
