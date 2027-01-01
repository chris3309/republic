"""Tier 3 cognition: the provider interface and its request/response schemas.

A provider is asked to choose *one of the actions the engine lists*. It never
sees global state: the request carries only what this citizen perceives,
believes and remembers. Its answer is raw text that must parse as
`CognitionResponse`; the engine validates the choice again before acting.

Providers implement `decide(request) -> ProviderResult`. The mock provider is
deterministic; the OpenAI and Ollama providers send the prompt built in
`prompt.py` to a model and return its raw JSON text.
"""

from __future__ import annotations

import hashlib
import json
from typing import Protocol

from pydantic import BaseModel, Field, field_validator


class AllowedAction(BaseModel):
    id: str
    kind: str
    description: str
    location_id: str | None = None
    target_citizen_id: str | None = None
    business_id: str | None = None


class KnownPerson(BaseModel):
    id: str
    name: str
    relationship: str
    affinity: float
    trust: float


class CitizenContext(BaseModel):
    """Everything the citizen may legitimately know. Nothing global."""

    name: str
    age: int
    sex: str = ""  # "female" or "male"
    occupation: str
    personality: dict[str, float]
    needs: dict[str, float]
    emotion: dict[str, float]
    balance: int
    food: int
    location: str | None
    time_of_day: str
    beliefs: list[str]
    memories: list[str]
    known_people: list[KnownPerson]
    goals: list[str]
    # What experience taught them, surest first (agents/reflection.py).
    lessons: list[str] = []


class CognitionRequest(BaseModel):
    citizen_id: str
    tick: int
    trigger: str
    situation: str
    context: CitizenContext
    allowed_actions: list[AllowedAction]

    def prompt_payload(self) -> str:
        return self.model_dump_json()

    def request_hash(self) -> str:
        return hashlib.sha256(self.prompt_payload().encode()).hexdigest()[:24]


class CognitionResponse(BaseModel):
    action_id: str = Field(min_length=1, max_length=64)
    rationale: str = Field(default="", max_length=600)

    @field_validator("rationale", mode="before")
    @classmethod
    def _trim_rationale(cls, value: object) -> object:
        # A long-winded model should not lose a valid choice; keep the start.
        return value[:600] if isinstance(value, str) else value


class ProviderResult(BaseModel):
    raw_text: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_micro_usd: int = 0
    latency_ms: int = 0


class CognitionProvider(Protocol):
    name: str

    def decide(self, request: CognitionRequest) -> ProviderResult: ...


def estimate_tokens(text: str) -> int:
    """Rough token estimate (about 4 characters per token)."""
    return max(1, len(text) // 4)


def parse_response(raw_text: str) -> CognitionResponse:
    """Parse and validate a provider's raw output. Raises ValueError."""
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("response must be a JSON object")
    return CognitionResponse.model_validate(data)
