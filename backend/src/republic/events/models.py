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
