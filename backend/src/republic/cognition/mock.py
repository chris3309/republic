"""A deterministic stand-in for an LLM.

It reads only the request (the citizen's own context and the allowed
actions) and picks an action with simple, personality-sensitive rules. It
returns JSON text exactly as a real model would, so the whole Tier 3 path
(parsing, validation, budgets, recording, replay) is exercised without any
model or API key.
"""

from __future__ import annotations

import json

from republic.cognition.provider import (
    AllowedAction,
    CognitionRequest,
    ProviderResult,
    estimate_tokens,
)


class MockCognitionProvider:
    name = "mock"

    def decide(self, request: CognitionRequest) -> ProviderResult:
        action, why = self._choose(request)
        raw = json.dumps({"action_id": action.id, "rationale": why})
        return ProviderResult(
            raw_text=raw,
            tokens_in=estimate_tokens(request.prompt_payload()),
            tokens_out=estimate_tokens(raw),
            cost_micro_usd=0,
            latency_ms=0,
        )

    def _choose(self, request: CognitionRequest) -> tuple[AllowedAction, str]:
        actions = request.allowed_actions
        p = request.context.personality

        def first(kind: str) -> AllowedAction | None:
            return next((a for a in actions if a.kind == kind), None)

        if request.trigger == "destitute":
            friends = [k for k in request.context.known_people if k.affinity > 0.2]
            friends.sort(key=lambda k: (-k.affinity, k.id))
            for friend in friends:
                visit = next(
                    (a for a in actions if a.kind == "visit" and a.target_citizen_id == friend.id),
                    None,
                )
                if visit is not None and p.get("agreeableness", 0.5) + friend.trust > 0.8:
                    return visit, f"I have nothing to eat. {friend.name} may help me."
            job = first("seek_job")
            if job is not None and p.get("ambition", 0.5) >= 0.4:
                return job, "I need income before I can buy food."
            forage = first("forage")
            if forage is not None:
                return forage, "I will look for food in the woods."
        elif request.trigger == "long_unemployed":
            venture = first("found_business")
            if venture is not None and p.get("ambition", 0.5) >= 0.55:
                return venture, "Nobody is hiring me, but I have savings and a plan of my own."
            job = first("seek_job")
            if job is not None:
                return job, "There is an opening I know about. I should apply."
            board = first("read_board")
            if board is not None and p.get("curiosity", 0.5) + p.get("ambition", 0.5) > 0.6:
                return board, "The notice board may list work."
            forage = first("forage")
            if forage is not None and request.context.food <= 1:
                return forage, "Until I find work, the woods can feed me."
        elif request.trigger == "unpaid_wages":
            quit_job = first("quit_job")
            work = first("work")
            loyal = p.get("loyalty", 0.5) + p.get("patience", 0.5) * 0.5
            if quit_job is not None and loyal < 0.75:
                return quit_job, "My employer is not paying me. I will leave."
            if work is not None:
                return work, "Things are hard for them; I will keep working for now."
        # Default: the first listed action (the engine orders them by utility).
        return actions[0], "Nothing better comes to mind."
