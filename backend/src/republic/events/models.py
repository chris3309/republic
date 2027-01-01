"""Structured simulation events."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel


class EventCategory(StrEnum):
    SYSTEM = "system"
    ECONOMY = "economy"
    EMPLOYMENT = "employment"
    NEEDS = "needs"
    SOCIAL = "social"
    MOVEMENT = "movement"
    COGNITION = "cognition"
    LIFE = "life"
    HOUSING = "housing"
    POLITICS = "politics"
    CRIME = "crime"


class EventType(StrEnum):
    SIMULATION_STARTED = "simulation_started"
    DAY_STARTED = "day_started"
    FOOD_PURCHASED = "food_purchased"
    PURCHASE_FAILED = "purchase_failed"
    FOOD_EATEN = "food_eaten"
    STARVING = "starving"
    FELL_ASLEEP = "fell_asleep"
    WOKE_UP = "woke_up"
    COLLAPSED = "collapsed"
    DIED = "died"
    HIRED = "hired"
    APPLICATION_REJECTED = "application_rejected"
    QUIT_JOB = "quit_job"
    FIRED = "fired"
    LAID_OFF = "laid_off"
    SHIFT_MISSED = "shift_missed"
    WAGES_UNPAID = "wages_unpaid"
    WAGE_CHANGED = "wage_changed"
    PRICE_CHANGED = "price_changed"
    POSITION_OPENED = "position_opened"
    BUSINESS_REPORT = "business_report"
    STOCK_DEPLETED = "stock_depleted"
    WHOLESALE_TRADE = "wholesale_trade"
    FORAGED = "foraged"
    INTRODUCED = "introduced"
    CONVERSATION = "conversation"
    UTTERANCE = "utterance"  # one line said in a conversation
    GOSSIP = "gossip"
    FOOD_SHARED = "food_shared"
    ARRIVED = "arrived"
    TRAVEL_FAILED = "travel_failed"
    ACTION_REJECTED = "action_rejected"
    COGNITION_DECISION = "cognition_decision"
    COGNITION_FALLBACK = "cognition_fallback"
    NOTICE_POSTED = "notice_posted"
    PARTNERSHIP_PROPOSED = "partnership_proposed"
    PARTNERSHIP_DECLINED = "partnership_declined"
    PARTNERSHIP_FORMED = "partnership_formed"
    PARTNERSHIP_ENDED = "partnership_ended"
    MOVED_HOME = "moved_home"
    CHILD_EXPECTED = "child_expected"
    BIRTH = "birth"
    PREGNANCY_LOST = "pregnancy_lost"
    CHILD_FED = "child_fed"
    LIFE_STAGE_CHANGED = "life_stage_changed"
    CAME_OF_AGE = "came_of_age"
    INHERITED = "inherited"
    VENTURE_PLANNED = "venture_planned"
    BUSINESS_FOUNDED = "business_founded"
    VENTURE_FAILED = "venture_failed"
    OWNER_INVESTED = "owner_invested"
    BUSINESS_INHERITED = "business_inherited"
    BUSINESS_CLOSED = "business_closed"
    LEASE_SIGNED = "lease_signed"
    LEASE_ENDED = "lease_ended"
    RENT_PAID = "rent_paid"
    RENT_MISSED = "rent_missed"
    RENT_CHANGED = "rent_changed"
    EVICTED = "evicted"
    HOUSE_LISTED = "house_listed"
    HOUSE_SOLD = "house_sold"
    BECAME_HOMELESS = "became_homeless"
    DRIVE_STARTED = "drive_started"
    DRIVE_SIGNED = "drive_signed"
    DRIVE_LAPSED = "drive_lapsed"
    INSTITUTION_FOUNDED = "institution_founded"
    MEMBER_JOINED = "member_joined"
    MEMBER_LEFT = "member_left"
    MEETING_HELD = "meeting_held"
    MEETING_FAILED = "meeting_failed"
    LEADER_ELECTED = "leader_elected"
    LAW_ENACTED = "law_enacted"
    LAW_REPEALED = "law_repealed"
    PROPOSAL_REJECTED = "proposal_rejected"
    TAX_COLLECTED = "tax_collected"
    AID_PAID = "aid_paid"
    AGREEMENT_MADE = "agreement_made"
    DEAL_DECLINED = "deal_declined"
    DEAL_FAILED = "deal_failed"
    PROMISE_KEPT = "promise_kept"
    PROMISE_BROKEN = "promise_broken"
    PROMISE_LAPSED = "promise_lapsed"
    GOAL_SET = "goal_set"
    GOAL_ACHIEVED = "goal_achieved"
    GOAL_ABANDONED = "goal_abandoned"
    PLAN_MADE = "plan_made"
    PLAN_ENDED = "plan_ended"
    REFLECTED = "reflected"
    ADVICE_TAKEN = "advice_taken"  # advice or upbringing changed what someone thinks
    # Theft and justice (crime/).
    THEFT = "theft"
    THEFT_SEEN = "theft_seen"
    THEFT_DISCOVERED = "theft_discovered"
    THEFT_PUNISHED = "theft_punished"
    THEFT_FORGIVEN = "theft_forgiven"
    THEFT_WARNED = "theft_warned"
    LEFT_JAIL = "left_jail"
    EXECUTION_CALLED_OFF = "execution_called_off"
    GUARD_HIRED = "guard_hired"
    GUARD_LEFT = "guard_left"
    # What only an experiment brings to town (illness/, demographics/newcomers.py).
    FELL_ILL = "fell_ill"
    RECOVERED = "recovered"
    NEWCOMER = "newcomer"
    # A change made by an experiment mid-run (experiments/interventions.py).
    INTERVENTION = "intervention"


class Event(BaseModel):
    seq: int
    tick: int
    time: str
    type: EventType
    category: EventCategory
    message: str
    actor_ids: list[str] = []
    location_id: str | None = None
    data: dict[str, int | float | str | bool | None] = {}
    # 0..1: how noteworthy. The UI feed hides low-importance events by default.
    importance: float = 0.5
