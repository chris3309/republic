"""Multi-turn and group conversations (agents/conversation.py)."""

from __future__ import annotations

import json
import random
import threading
import time
from collections import Counter

from republic.agents import conversation
from republic.agents.citizen import Activity, Citizen
from republic.cognition.mock import MockCognitionProvider
from republic.cognition.provider import CognitionRequest, ProviderResult
from republic.cognition.service import OUT_OF_TIME, CognitionRecord, ReplayCognitionProvider
from republic.cognition.speech import MoveKind, SpeechRequest
from republic.events.models import Event
from republic.memory.models import KnowledgeSource
from republic.memory.store import believe
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants


class Speaker:
    """A fake model: `choose` picks the move; decisions go to the mock."""

    def __init__(self, choose: object = None, name: str = "fake") -> None:
        self.name = name
        self.requests: list[SpeechRequest] = []
        self._mock = MockCognitionProvider()
        self._choose = choose
        self._lock = threading.Lock()

    def decide(self, request: CognitionRequest) -> ProviderResult:
        return self._mock.decide(request)

    def speak(self, request: SpeechRequest) -> ProviderResult:
        with self._lock:
            self.requests.append(request)
        if callable(self._choose):
            answer = self._choose(request)
        else:
            answer = {
                "move": request.moves[0].id,
                "to": "everyone",
                "tone": "warm",
                "text": f"Line {request.turn}.",
            }
        return ProviderResult(raw_text=json.dumps(answer), tokens_in=100, tokens_out=10)


def town(seed: int = 21, population: int = 30, **conv: object) -> SimulationConfig:
    config = SimulationConfig(population=population, seed=seed)
    for key, value in conv.items():
        setattr(config.conversation, key, value)
    return config


def gather(sim: Simulation, people: list[Citizen]) -> None:
    """Put citizens together, awake and free, in the first one's location."""
    square = next(loc for loc in sim.state.town.locations if loc.kind.value == "square")
    for c in people:
        c.location_id = square.id
        c.position = square.entrance
        c.activity = Activity.IDLE
        c.travel = None
        c.needs.energy = 90.0
    sim._build_indexes()


def total_money(sim: Simulation) -> int:
    return sum(c.balance for c in sim.state.citizens) + sum(b.balance for b in sim.state.businesses)


def total_food(sim: Simulation) -> int:
    return sum(c.food for c in sim.state.citizens) + sum(
        b.inventory.get("food", 0) for b in sim.state.businesses
    )


def test_conversations_have_several_turns_and_groups_form() -> None:
    sim = Simulation.create(town())
    events: list[Event] = []
    sim.log.add_sink(events.append)
    sim.run(96 * 4)
    summaries = [e for e in events if e.type == "conversation"]
    lines = [e for e in events if e.type == "utterance"]
    assert summaries and lines
    assert max(int(e.data["turns"] or 0) for e in summaries) >= 4
    sizes = Counter(int(e.data["size"] or 0) for e in summaries)
    assert sizes[2] > 0 and any(size >= 3 for size in sizes)
    assert max(sizes) <= sim.cfg.conversation.max_group_size
    # Every line belongs to a conversation that was summed up.
    assert {e.data["conversation"] for e in lines} <= {e.data["conversation"] for e in summaries}
    assert not check_invariants(sim)


def test_conversations_are_deterministic() -> None:
    a = Simulation.create(town(seed=4))
    b = Simulation.create(town(seed=4))
    a.run(96 * 2)
    b.run(96 * 2)
    assert a.digest == b.digest


def test_a_shared_fact_spreads_to_everyone_listening() -> None:
    def share_first(req: SpeechRequest) -> dict[str, str]:
        move = next((m for m in req.moves if m.kind == MoveKind.SHARE), req.moves[0])
        return {"move": move.id, "to": "everyone", "tone": "warm", "text": "News!"}

    sim = Simulation.create(town(join_chance=0.0, model_share=1.0), provider=Speaker(share_first))
    a, b, c = sim.state.citizens[:3]
    gather(sim, [a, b, c])
    key = "opening:biz-farm"
    tick = sim.clock.tick
    believe(a, key, True, KnowledgeSource.OBSERVATION, tick)
    for other in (b, c):
        other.beliefs.pop(key, None)
    convo = conversation.Conversation(
        id="t", location_id=a.location_id, participants=[a.id, b.id, c.id]
    )
    conversation.run_all(sim, [convo])
    assert convo.turns and convo.turns[0].move == MoveKind.SHARE
    for listener in (b, c):
        belief = listener.beliefs[key]
        assert belief.source == KnowledgeSource.HEARSAY
        assert belief.source_citizen_id == a.id and belief.hops == 1


def test_each_speaker_sees_only_what_they_know() -> None:
    speaker = Speaker()
    sim = Simulation.create(town(join_chance=0.0, model_share=1.0), provider=speaker)
    a, b = sim.state.citizens[:2]
    gather(sim, [a, b])
    believe(a, "secret:a", 1, KnowledgeSource.OBSERVATION, sim.clock.tick)
    convo = conversation.Conversation(id="t", location_id=a.location_id, participants=[a.id, b.id])
    conversation.run_all(sim, [convo])
    assert len(speaker.requests) >= 2
    timings = sim.cognition.monitor.snapshot(speaker.name)
    assert len(timings.recent) == len(speaker.requests)
    assert all(row.kind == "speech" for row in timings.recent)
    for req in speaker.requests:
        me = sim.citizens[req.citizen_id]
        assert req.context.name == me.name
        assert [p.name for p in req.participants] == [
            sim.name_of(x) for x in convo.participants if x != me.id
        ]
        if me.id == b.id:
            assert not any("secret:a" in belief for belief in req.context.beliefs)
    # Later speakers see what was said before them, and nothing else.
    assert speaker.requests[1].transcript == [f"{a.name} (to {b.name}): Line 0."]


def test_the_model_cannot_move_food_it_does_not_have_or_talk_to_absent_people() -> None:
    def bad(req: SpeechRequest) -> dict[str, str]:
        if req.turn == 0:
            return {"move": "m99", "to": "everyone", "tone": "warm", "text": "Take my gold!"}
        return {"move": req.moves[0].id, "to": "Nobody Here", "tone": "warm", "text": "Hi"}

    sim = Simulation.create(town(join_chance=0.0, model_share=1.0), provider=Speaker(bad))
    a, b = sim.state.citizens[:2]
    gather(sim, [a, b])
    money, food = total_money(sim), total_food(sim)
    convo = conversation.Conversation(id="t", location_id=a.location_id, participants=[a.id, b.id])
    conversation.run_all(sim, [convo])
    records = sim.state.cognition.records
    assert records and not any(r.valid for r in records)
    assert {r.error for r in records} >= {"move 'm99' was not offered"}
    # Every line fell back to the rule-based speaker.
    assert convo.turns and not any(t.by_model for t in convo.turns)
    assert (total_money(sim), total_food(sim)) == (money, food)


def test_offered_food_moves_through_the_ledger() -> None:
    def generous(req: SpeechRequest) -> dict[str, str]:
        ask = next((m for m in req.moves if m.kind == MoveKind.ASK_FOOD), None)
        offer = next((m for m in req.moves if m.kind == MoveKind.OFFER_FOOD), None)
        move = offer or ask or req.moves[0]
        to = move.target_name or req.participants[0].name
        return {"move": move.id, "to": to, "tone": "warm", "text": "..."}

    sim = Simulation.create(town(join_chance=0.0, model_share=1.0), provider=Speaker(generous))
    hungry, giver = sim.state.citizens[:2]
    gather(sim, [hungry, giver])
    hungry.needs.hunger = 75.0
    hungry.inventory["food"] = 0
    giver.inventory["food"] = 3
    food = total_food(sim)
    convo = conversation.Conversation(
        id="t", location_id=hungry.location_id, participants=[hungry.id, giver.id]
    )
    conversation.run_all(sim, [convo])
    moves = [t.move for t in convo.turns]
    assert moves[:2] == [MoveKind.ASK_FOOD, MoveKind.OFFER_FOOD]
    assert hungry.food >= 1 and total_food(sim) == food
    assert sim.log.counts.get("food_shared", 0) >= 1


def test_model_lines_are_capped_per_day() -> None:
    speaker = Speaker()
    config = town(model_share=1.0, model_turns_per_day=10)
    sim = Simulation.create(config, provider=speaker)
    sim.run(96)
    assert 0 < len(speaker.requests) <= 10
    assert sim.state.cognition.stats.speech_calls == len(speaker.requests)


def test_parallel_model_conversations_are_reproducible() -> None:
    def slow(req: SpeechRequest) -> dict[str, str]:
        # Finish in a random order; the outcome must not depend on it.
        time.sleep(random.random() * 0.002)
        move = req.moves[len(req.transcript) % len(req.moves)]
        return {"move": move.id, "to": "everyone", "tone": "neutral", "text": move.kind.value}

    digests = []
    for _ in range(2):
        config = town(model_share=1.0)
        config.cognition.max_concurrency = 4
        sim = Simulation.create(config, provider=Speaker(slow))
        sim.run(96 * 2)
        digests.append(sim.digest)
    assert digests[0] == digests[1]


def test_rule_based_lines_are_used_with_the_mock_provider() -> None:
    sim = Simulation.create(town())
    events: list[Event] = []
    sim.log.add_sink(events.append)
    sim.run(96 * 2)
    lines = [e for e in events if e.type == "utterance"]
    assert lines and not any(e.data["by_model"] for e in lines)
    assert sim.state.cognition.stats.speech_calls == 0


def test_parallel_dialogue_shares_remaining_decision_budget() -> None:
    class PaidSpeaker(Speaker):
        def cost_reserve(self, request: SpeechRequest | CognitionRequest) -> int:
            return 100

        def speak(self, request: SpeechRequest) -> ProviderResult:
            result = super().speak(request)
            result.cost_micro_usd = 100
            return result

    config = town(model_share=1.0)
    config.cognition.total_cost_budget_micro_usd = 300
    provider = PaidSpeaker()
    sim = Simulation.create(config, provider=provider)
    sim.cognition.state.stats.cost_micro_usd = 100
    people = sim.alive[:4]
    gather(sim, people)
    convos = [
        conversation.Conversation(
            id=str(i),
            location_id=people[i].location_id,
            participants=[people[i].id, people[i + 1].id],
        )
        for i in (0, 2)
    ]
    conversation.run_all(sim, convos)
    assert len(provider.requests) == 2
    assert all(len(c.calls) == 1 for c in convos)
    assert sim.cognition.remaining_money() == 0


def _speak_after(seconds: float) -> Speaker:
    def choose(req: SpeechRequest) -> dict[str, str]:
        time.sleep(seconds)
        return {"move": req.moves[0].id, "to": "everyone", "tone": "warm", "text": "At last."}

    return Speaker(choose)


def test_model_lines_share_one_deadline_per_tick() -> None:
    config = town(join_chance=0.0, model_share=1.0)
    config.cognition.timeout_seconds = 0.5
    config.cognition.max_concurrency = 2
    speaker = _speak_after(0.2)
    sim = Simulation.create(config, provider=speaker)
    people = sim.alive[:6]
    gather(sim, people)
    convos = [
        conversation.Conversation(
            id=str(i),
            location_id=people[i].location_id,
            participants=[people[i].id, people[i + 1].id],
        )
        for i in (0, 2, 4)
    ]
    started = time.monotonic()
    conversation.run_all(sim, convos)
    # One after another the lines would take 0.2 s each, and a timeout per
    # conversation 1 s. Together they stop at the one deadline.
    assert time.monotonic() - started < 0.9
    turns = [t for c in convos for t in c.turns]
    records = sim.state.cognition.records
    late = [r for r in records if r.error == "provider timed out"]
    unasked = [r for r in records if r.error == OUT_OF_TIME]
    assert any(t.by_model for t in turns) and not all(t.by_model for t in turns)
    # Every line was meant for the model, and is recorded whatever became of it.
    assert len(records) == len(turns)
    assert late and unasked
    assert sum(t.by_model for t in turns) == sum(r.valid for r in records)
    # Lines the model was never asked for use up no budget.
    stats = sim.state.cognition.stats
    assert stats.speech_calls == stats.speech_calls_today == len(records) - len(unasked)
    assert stats.speech_calls == len(speaker.requests)


def test_a_run_that_ran_out_of_time_replays_exactly() -> None:
    def config() -> SimulationConfig:
        made = town(population=12, model_share=1.0, model_turns_per_day=30)
        made.cognition.timeout_seconds = 0.02
        return made

    def sometimes_slow(req: SpeechRequest) -> dict[str, str]:
        if req.turn % 3 == 1:
            time.sleep(0.03)
        return {"move": req.moves[-1].id, "to": "everyone", "tone": "cold", "text": "Hm."}

    original = Simulation.create(config(), provider=Speaker(sometimes_slow))
    original.run(96)
    # Through JSON, as they come back from the database.
    records = [
        CognitionRecord.model_validate_json(r.model_dump_json())
        for r in original.state.cognition.records
    ]
    errors = {r.error for r in records}
    assert {OUT_OF_TIME, "provider timed out", None} <= errors
    replay = Simulation.create(config(), provider=ReplayCognitionProvider(records))
    replay.run(96)
    assert replay.digest == original.digest
    assert replay.state.cognition.stats == original.state.cognition.stats
