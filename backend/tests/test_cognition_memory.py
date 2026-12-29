"""Tier 3 cognition (mock, invalid output, replay, budgets) and memory."""

from __future__ import annotations

import json

from conftest import make_sim
from republic.cognition.provider import CognitionRequest, ProviderResult
from republic.cognition.service import ReplayCognitionProvider
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, daily_forgetting, remember, retrieve
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation


class GarbageProvider:
    name = "garbage"

    def __init__(self) -> None:
        self.calls = 0

    def decide(self, request: CognitionRequest) -> ProviderResult:
        self.calls += 1
        if self.calls % 2:
            return ProviderResult(raw_text="not json at all")
        # Valid JSON, but tries an action the engine did not offer.
        return ProviderResult(raw_text=json.dumps({"action_id": "mint_money", "rationale": "x"}))


def test_mock_cognition_is_used_and_recorded() -> None:
    sim = make_sim(population=30, seed=21)
    sim.run(96 * 4)
    stats = sim.state.cognition.stats
    assert stats.calls > 0
    assert sim.log.counts.get("cognition_decision", 0) > 0
    rec = sim.state.cognition.records[0]
    assert rec.valid and rec.provider == "mock"
    tier3 = [d for c in sim.state.citizens for d in c.recent_decisions if d.tier == 3]
    assert tier3 and all(d.rationale is not None for d in tier3)


def test_invalid_model_output_falls_back_safely() -> None:
    config = SimulationConfig(population=30, seed=21)
    provider = GarbageProvider()
    sim = Simulation.create(config, provider=provider)
    money = sim.ledger.totals.genesis_money
    sim.run(96 * 4)
    assert provider.calls > 0
    assert sim.log.counts.get("cognition_fallback", 0) == provider.calls
    assert sim.log.counts.get("cognition_decision", 0) == 0
    assert all(not r.valid for r in sim.state.cognition.records)
    total = sum(c.balance for c in sim.state.citizens) + sum(
        b.balance for b in sim.state.businesses
    )
    assert total == money


def test_replay_reproduces_a_run_without_the_provider() -> None:
    config = SimulationConfig(population=30, seed=21)
    original = Simulation.create(config)
    original.run(96 * 3)
    records = list(original.state.cognition.records)
    assert records
    replayed = Simulation.create(config, provider=ReplayCognitionProvider(records))
    replayed.run(96 * 3)
    assert replayed.digest == original.digest


def test_budgets_limit_calls() -> None:
    config = SimulationConfig(population=30, seed=21)
    config.cognition.global_daily_budget = 3
    sim = Simulation.create(config)
    sim.run(96 * 3)
    assert sim.state.cognition.stats.calls <= 3 * 4
    per_day: dict[tuple[str, int], int] = {}
    for r in sim.state.cognition.records:
        key = (r.citizen_id, r.tick // 96)
        per_day[key] = per_day.get(key, 0) + 1
    assert max(per_day.values()) <= config.cognition.per_agent_daily_budget


def test_simulation_runs_with_cognition_disabled() -> None:
    config = SimulationConfig(population=20, seed=5)
    config.cognition.enabled = False
    sim = Simulation.create(config)
    sim.run(96 * 2)
    assert sim.state.cognition.stats.calls == 0
    assert sim.log.counts.get("food_purchased", 0) > 0


def test_cognition_request_only_holds_personal_knowledge() -> None:
    config = SimulationConfig(population=30, seed=21)
    seen: list[CognitionRequest] = []

    class Spy:
        name = "spy"

        def decide(self, request: CognitionRequest) -> ProviderResult:
            seen.append(request)
            return ProviderResult(raw_text=json.dumps({"action_id": request.allowed_actions[0].id}))

    sim = Simulation.create(config, provider=Spy())
    sim.run(96 * 4)
    assert seen
    req = seen[0]
    payload = req.prompt_payload()
    # No other citizen's balance or the true world state leaks in.
    for other in sim.state.citizens:
        if other.id != req.citizen_id:
            leaked = f'"balance":{other.balance},' in payload
            assert not leaked or other.balance == req.context.balance
    assert "inventory" not in payload


def test_memories_fade_and_important_ones_last() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    c.memories.clear()
    remember(c, 0, MemoryKind.OBSERVATION, "trivial", 0.05, 0.0, KnowledgeSource.OBSERVATION)
    remember(c, 0, MemoryKind.LIFE_EVENT, "my wedding", 0.95, 0.9, KnowledgeSource.EXPERIENCE)
    for day in range(1, 15):
        daily_forgetting(c, day * 96, sim.cfg.memory)
    descriptions = [m.description for m in c.memories]
    assert "my wedding" in descriptions
    assert "trivial" not in descriptions


def test_retrieval_prefers_relevant_and_important() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    c.memories.clear()
    remember(c, 10, MemoryKind.EPISODIC, "saw a bird", 0.1, 0.0, KnowledgeSource.OBSERVATION)
    remember(
        c,
        10,
        MemoryKind.GRIEVANCE,
        "not paid",
        0.8,
        -0.7,
        KnowledgeSource.EXPERIENCE,
        tags=["wages"],
    )
    top = retrieve(c, 20, k=1, tags=["wages"])
    assert top[0].description == "not paid"


def test_hearsay_does_not_override_fresher_observation() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    believe(c, "price:food:biz-grocery", 70, KnowledgeSource.OBSERVATION, tick=50)
    changed = believe(
        c,
        "price:food:biz-grocery",
        40,
        KnowledgeSource.HEARSAY,
        tick=60,
        origin_tick=10,
        source_citizen_id="someone",
    )
    assert not changed
    assert c.beliefs["price:food:biz-grocery"].value == 70


def test_a_slow_call_times_out_without_holding_up_the_batch() -> None:
    import time

    from republic.cli import sample_request
    from republic.cognition.service import CognitionService, CognitionState
    from republic.simulation.config import CognitionConfig

    class Slow:
        name = "slow"

        def decide(self, request: CognitionRequest) -> ProviderResult:
            if request.citizen_id == "slow":
                time.sleep(1.5)
            return ProviderResult(raw_text='{"action_id": "a1", "rationale": "ok"}')

    cfg = CognitionConfig(max_concurrency=2, timeout_seconds=0.2)
    service = CognitionService(Slow(), cfg, CognitionState())
    requests = [
        sample_request().model_copy(update={"citizen_id": cid}) for cid in ("a", "slow", "b")
    ]
    started = time.monotonic()
    outcomes = service.decide_batch(requests)
    assert time.monotonic() - started < 1.0  # did not wait for the slow call
    assert [o.request.citizen_id for o in outcomes] == ["a", "slow", "b"]  # request order
    assert outcomes[0].response is not None and outcomes[2].response is not None
    assert outcomes[1].response is None and outcomes[1].error == "provider timed out"
    timings = service.monitor.snapshot("slow")
    assert not timings.active and timings.failures == 1
    assert {row.citizen_id: row.status for row in timings.recent} == {
        "a": "returned",
        "slow": "timeout",
        "b": "returned",
    }
