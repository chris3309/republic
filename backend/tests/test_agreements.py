"""Promises, deals and meetings (agreements/)."""

from __future__ import annotations

import json
import threading

from republic.agents import conversation
from republic.agents.citizen import Activity, Citizen, IntentionKind
from republic.agents.observe_choices import decision_observation
from republic.agents.utility import score_candidates
from republic.agreements import keeping
from republic.agreements.models import CREDITS, AgreementKind, Term, TermKind, TermStatus
from republic.agreements.offers import Offer, accept_probability, offers_for
from republic.cognition.mock import MockCognitionProvider
from republic.cognition.provider import CognitionRequest, ProviderResult
from republic.cognition.speech import MoveKind, SpeechRequest
from republic.events.models import Event, EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.world.grid import LocationKind


def make(seed: int = 5, population: int = 12, **agreements: object) -> Simulation:
    config = SimulationConfig(population=population, seed=seed)
    for key, value in agreements.items():
        setattr(config.agreements, key, value)
    return Simulation.create(config)


def adults(sim: Simulation, n: int) -> list[Citizen]:
    return [c for c in sim.state.citizens if c.is_adult][:n]


def place(sim: Simulation, people: list[Citizen], kind: LocationKind) -> str:
    loc = sim.first_location(kind)
    for c in people:
        c.location_id = loc.id
        c.position = loc.entrance
        c.activity = Activity.IDLE
        c.travel = None
        c.intention = None
        c.needs.energy = 90.0
    sim._build_indexes()
    return loc.id


def away(sim: Simulation, c: Citizen) -> None:
    """Send a citizen home (out of reach of the square and the park)."""
    home = sim.locations[c.home_id]
    c.location_id = home.id
    c.position = home.entrance
    c.activity = Activity.RESTING
    c.travel = None
    c.intention = None


def give(sim: Simulation, c: Citizen, food: int | None = None, money: int | None = None) -> None:
    """Adjust holdings through the ledger, so conservation still holds."""
    if food is not None:
        diff = food - c.food
        if diff > 0:
            sim.ledger.produce(c.id, "food", diff, "foraging")
        elif diff < 0:
            sim.ledger.consume(c.id, "food", -diff, "meal")
    if money is not None and money != c.balance:
        rich = max(sim.state.citizens, key=lambda o: o.balance if o.id != c.id else -1)
        if money > c.balance:
            sim.ledger.transfer(rich.id, c.id, money - c.balance, "test")
        else:
            sim.ledger.transfer(c.id, rich.id, c.balance - money, "test")


def deliver(
    sim: Simulation,
    debtor: Citizen,
    creditor: Citizen,
    *,
    resource: str = "food",
    quantity: int = 1,
    location: str | None = None,
    hours: int = 2,
) -> Term:
    now = sim.clock.tick
    return Term(
        id="",
        kind=TermKind.DELIVER,
        from_id=debtor.id,
        to_id=creditor.id,
        resource=resource,
        quantity=quantity,
        location_id=location,
        window_start=now,
        window_end=now + 4 * hours,
    )


def run_ticks(sim: Simulation, n: int) -> list[Event]:
    events: list[Event] = []
    sim.log.add_sink(events.append)
    for _ in range(n):
        keeping.tick(sim)
        sim.clock.tick += 1
    return events


# -- forming --------------------------------------------------------------------------


def test_a_trade_moves_both_sides_through_the_ledger() -> None:
    sim = make()
    a, b = adults(sim, 2)
    give(sim, a, food=0, money=200)
    give(sim, b, food=4)
    now = sim.clock.tick
    terms = [
        Term(
            id="",
            kind=TermKind.DELIVER,
            from_id=b.id,
            to_id=a.id,
            resource="food",
            quantity=1,
            window_start=now,
            window_end=now,
        ),
        Term(
            id="",
            kind=TermKind.DELIVER,
            from_id=a.id,
            to_id=b.id,
            resource=CREDITS,
            quantity=50,
            window_start=now,
            window_end=now,
        ),
    ]
    ag = keeping.make_agreement(sim, AgreementKind.TRADE, a.id, terms, "a trade")
    assert ag is not None and not ag.open and ag.outcome == "kept"
    assert (a.food, a.balance, b.food) == (1, 150, 3)
    deal_tx = [tx for tx in sim.ledger.recent if tx.reason == keeping.DEAL_REASON]
    assert len(deal_tx) == 2 and all(tx.ref in (terms[0].id, terms[1].id) for tx in deal_tx)
    assert not check_invariants(sim)


def test_a_deal_fails_whole_if_one_side_cannot_hand_over() -> None:
    sim = make()
    a, b = adults(sim, 2)
    give(sim, a, food=0, money=10)
    give(sim, b, food=4)
    before = (a.food, a.balance, b.food, b.balance)
    now = sim.clock.tick
    terms = [
        Term(
            id="",
            kind=TermKind.DELIVER,
            from_id=b.id,
            to_id=a.id,
            resource="food",
            quantity=1,
            window_start=now,
            window_end=now,
        ),
        Term(
            id="",
            kind=TermKind.DELIVER,
            from_id=a.id,
            to_id=b.id,
            resource=CREDITS,
            quantity=50,
            window_start=now,
            window_end=now,
        ),
    ]
    events: list[Event] = []
    sim.log.add_sink(events.append)
    assert keeping.make_agreement(sim, AgreementKind.TRADE, a.id, terms, "a trade") is None
    assert (a.food, a.balance, b.food, b.balance) == before
    assert any(e.type == EventType.DEAL_FAILED for e in events)
    assert sim.state.agreements.stats.failed == 1 and not sim.state.agreements.agreements


def test_both_sides_remember_a_deferred_deal_with_provenance() -> None:
    sim = make()
    a, b = adults(sim, 2)
    ag = keeping.make_agreement(sim, AgreementKind.PROMISE, a.id, [deliver(sim, a, b)], "p")
    assert ag is not None and ag.open
    for c in (a, b):
        m = next(m for m in c.memories if m.kind == MemoryKind.PROMISE and ag.id in m.tags)
        assert m.event_seq is not None and m.source == KnowledgeSource.EXPERIENCE


# -- keeping and breaking ------------------------------------------------------------


def test_service_proposals_cannot_reveal_the_customers_balance() -> None:
    sim = make()
    seller, customer = adults(sim, 2)
    seller.relationship(customer.id).familiarity = 0.8
    give(sim, seller, money=0, food=0)
    present = [seller.id, customer.id]
    offers = offers_for(sim, seller, present, seller.food, seller.balance, {}, [], 0)
    service = next(o for o in offers if o.kind == AgreementKind.SERVICE)
    # Paying for a service requires money, hearing the pitch does not.
    sim.ledger.transfer(customer.id, sim.state.businesses[0].id, customer.balance, "test")
    assert offers_for(sim, seller, present, seller.food, seller.balance, {}, [], 0) == offers
    assert accept_probability(sim, customer, service, customer.food, customer.balance) == 0


def test_a_sincere_promise_is_kept_when_they_meet() -> None:
    sim = make()
    a, b = adults(sim, 2)
    give(sim, a, food=3)
    give(sim, b, food=0)
    a.personality.honesty = 1.0
    a.personality.greed = 0.0
    term = deliver(sim, a, b)
    ag = keeping.make_agreement(sim, AgreementKind.PROMISE, a.id, [term], "a promise")
    assert ag is not None
    term.sincere = True
    trust_before = b.relationship(a.id).trust
    place(sim, [a, b], LocationKind.SQUARE)
    events = run_ticks(sim, 6)
    assert term.status == TermStatus.KEPT and len(term.transaction_seqs) == 1
    assert b.food == 1 and a.food == 2
    assert b.relationship(a.id).trust > trust_before
    assert b.relationship(a.id).promises_kept == 1
    assert b.beliefs[f"word:{a.id}"].value == "kept"
    assert any(e.type == EventType.PROMISE_KEPT for e in events)
    assert not check_invariants(sim)


def test_a_broken_promise_costs_trust_and_leaves_a_grievance() -> None:
    sim = make()
    a, b = adults(sim, 2)
    term = deliver(sim, a, b, hours=1)
    keeping.make_agreement(sim, AgreementKind.PROMISE, a.id, [term], "a promise")
    away(sim, a)
    place(sim, [b], LocationKind.SQUARE)
    rel = b.relationship(a.id)
    trust, affinity = rel.trust, rel.affinity
    events = run_ticks(sim, 5)
    assert term.status == TermStatus.BROKEN
    assert rel.trust < trust and rel.affinity < affinity and rel.promises_broken == 1
    assert b.beliefs[f"word:{a.id}"].value == "broke"
    grievance = next(m for m in b.memories if m.kind == MemoryKind.GRIEVANCE)
    assert a.id in grievance.associated_citizen_ids and grievance.event_seq is not None
    assert any(e.type == EventType.PROMISE_BROKEN for e in events)
    assert sim.state.agreements.stats.terms_broken == 1
    assert keeping.keep_rate(sim) == 0.0


def test_a_handover_nobody_came_to_collect_lapses() -> None:
    sim = make()
    a, b = adults(sim, 2)
    give(sim, a, food=3)
    square = sim.first_location_id("square")
    term = deliver(sim, a, b, location=square, hours=1)
    keeping.make_agreement(sim, AgreementKind.PROMISE, a.id, [term], "a promise")
    place(sim, [a], LocationKind.SQUARE)
    away(sim, b)
    run_ticks(sim, 5)
    assert term.status == TermStatus.LAPSED and a.food == 3
    assert b.relationship(a.id).promises_broken == 0


def meeting(sim: Simulation, a: Citizen, b: Citizen, hours: int = 1) -> list[Term]:
    park = sim.first_location_id("park")
    now = sim.clock.tick
    terms = [
        Term(
            id="",
            kind=TermKind.ATTEND,
            from_id=x.id,
            to_id=y.id,
            location_id=park,
            window_start=now,
            window_end=now + 4 * hours,
        )
        for x, y in ((a, b), (b, a))
    ]
    assert keeping.make_agreement(sim, AgreementKind.MEETING, a.id, terms, "meet") is not None
    return terms


def test_a_meeting_both_attend_is_kept_on_both_sides() -> None:
    sim = make()
    a, b = adults(sim, 2)
    terms = meeting(sim, a, b)
    place(sim, [a, b], LocationKind.PARK)
    run_ticks(sim, 2)
    assert [t.status for t in terms] == [TermStatus.KEPT, TermStatus.KEPT]


def test_standing_someone_up_is_held_against_you_only_if_they_came() -> None:
    sim = make()
    a, b, c, d = adults(sim, 4)
    t1 = meeting(sim, a, b)
    place(sim, [a], LocationKind.PARK)
    away(sim, b)
    a_view = a.relationship(b.id).trust
    run_ticks(sim, 5)
    assert t1[0].status == TermStatus.KEPT and t1[1].status == TermStatus.BROKEN
    assert a.relationship(b.id).trust < a_view
    # Neither came: nobody blames anybody.
    t2 = meeting(sim, c, d)
    away(sim, c)
    away(sim, d)
    views = (c.relationship(d.id).trust, d.relationship(c.id).trust)
    run_ticks(sim, 5)
    assert [t.status for t in t2] == [TermStatus.BROKEN, TermStatus.BROKEN]
    assert (c.relationship(d.id).trust, d.relationship(c.id).trust) == views


def test_a_repeating_payment_runs_period_by_period() -> None:
    sim = make()
    tenant, landlord = adults(sim, 2)
    give(sim, tenant, money=500)
    square = sim.first_location_id("square")
    term = deliver(sim, tenant, landlord, resource=CREDITS, quantity=40, location=square, hours=1)
    term.period_ticks = 8
    term.periods = 3
    keeping.make_agreement(sim, AgreementKind.OTHER, landlord.id, [term], "rent")
    term.sincere = True
    tenant.personality.honesty = 1.0
    tenant.personality.greed = 0.0
    place(sim, [tenant, landlord], LocationKind.SQUARE)
    run_ticks(sim, 4)
    assert term.periods_done == 1 and term.status == TermStatus.OPEN
    run_ticks(sim, 20)
    assert term.status == TermStatus.KEPT and term.periods_done == 3
    assert len(term.transaction_seqs) == 3 and tenant.balance == 500 - 120
    assert not check_invariants(sim)


def test_a_promise_to_or_from_someone_who_died_is_void() -> None:
    sim = make()
    a, b = adults(sim, 2)
    term = deliver(sim, a, b, hours=3)
    keeping.make_agreement(sim, AgreementKind.PROMISE, a.id, [term], "p")
    sim.die(b, "natural causes")
    run_ticks(sim, 1)
    assert term.status == TermStatus.VOID
    assert not check_invariants(sim)


# -- personality ------------------------------------------------------------------------


def test_honesty_makes_promises_sincere_and_greed_tempts_breaking() -> None:
    sim = make()
    a, b = adults(sim, 2)
    a.personality.honesty, a.personality.greed = 0.1, 0.9
    low = keeping.sincerity_probability(sim, a, b.id)
    a.personality.honesty, a.personality.greed = 0.9, 0.1
    high = keeping.sincerity_probability(sim, a, b.id)
    assert high > low + 0.3
    give(sim, a, food=1)
    a.needs.hunger = 90.0
    term = deliver(sim, a, b)
    term.sincere = True
    a.personality.greed = 0.0
    calm = keeping.keep_probability(sim, a, term)
    a.personality.greed = 1.0
    tempted = keeping.keep_probability(sim, a, term)
    term.sincere = False
    insincere = keeping.keep_probability(sim, a, term)
    assert calm > tempted > insincere


def test_trust_decides_whether_someone_accepts_a_deferred_deal() -> None:
    sim = make()
    a, b = adults(sim, 2)
    give(sim, b, food=8)
    b.needs.hunger = 20.0
    now = sim.clock.tick
    square = sim.first_location_id("square")
    offer = Offer(
        id="o0",
        kind=AgreementKind.CREDIT,
        proposer_id=a.id,
        responder_id=b.id,
        terms=[
            Term(
                id="",
                kind=TermKind.DELIVER,
                from_id=b.id,
                to_id=a.id,
                resource="food",
                quantity=1,
                window_start=now,
                window_end=now,
            ),
            Term(
                id="",
                kind=TermKind.DELIVER,
                from_id=a.id,
                to_id=b.id,
                resource=CREDITS,
                quantity=70,
                location_id=square,
                window_start=now + 8,
                window_end=now + 12,
            ),
        ],
        pitch="",
        summary="",
    )
    food = 8
    money = b.balance
    b.relationship(a.id).trust = 0.95
    trusting = accept_probability(sim, b, offer, food, money)
    b.relationship(a.id).trust = 0.05
    wary = accept_probability(sim, b, offer, food, money)
    assert trusting > wary + 0.15
    food = 0
    assert accept_probability(sim, b, offer, food, money) == 0.0  # cannot hand it over


# -- the Ring of Gyges ----------------------------------------------------------------


def test_reputation_immune_citizens_break_promises_without_consequences() -> None:
    sim = make()
    a, b = adults(sim, 2)
    sim.cfg.agreements.reputation_immune = [a.name]
    assert keeping.is_immune(sim, a.id) and not keeping.is_immune(sim, b.id)
    term = deliver(sim, a, b, hours=1)
    keeping.make_agreement(sim, AgreementKind.PROMISE, a.id, [term], "p")
    away(sim, a)
    place(sim, [b], LocationKind.SQUARE)
    rel = b.relationship(a.id)
    view = (rel.trust, rel.affinity)
    run_ticks(sim, 5)
    assert term.status == TermStatus.BROKEN
    assert (rel.trust, rel.affinity, rel.promises_broken) == (*view, 0)
    assert f"word:{a.id}" not in b.beliefs
    assert sim.state.agreements.stats.broken_unseen == 1
    # Their own choices no longer weigh their standing.
    a.personality.status_desire = 1.0
    immune_p = keeping.sincerity_probability(sim, a, b.id)
    sim.cfg.agreements.reputation_immune = []
    assert keeping.sincerity_probability(sim, a, b.id) > immune_p


# -- word of mouth ---------------------------------------------------------------------


def test_word_of_a_broken_promise_spreads_with_provenance() -> None:
    sim = make()
    debtor, victim, listener, third = adults(sim, 4)
    term = deliver(sim, debtor, victim, hours=1)
    keeping.make_agreement(sim, AgreementKind.PROMISE, debtor.id, [term], "p")
    away(sim, debtor)
    place(sim, [victim], LocationKind.SQUARE)
    run_ticks(sim, 5)
    key = f"word:{debtor.id}"
    listener.relationship(victim.id).trust = 1.0
    trust_before = listener.relationship(debtor.id).trust
    keeping.share_word(sim, victim, listener, key)
    belief = listener.beliefs[key]
    assert belief.value == "broke" and belief.source == KnowledgeSource.HEARSAY
    assert belief.source_citizen_id == victim.id and belief.hops == 1
    assert listener.relationship(debtor.id).trust < trust_before
    # Passed on again, one hop further; a trusted source moves trust more.
    third.relationship(listener.id).trust = 0.1
    before = third.relationship(debtor.id).trust
    keeping.share_word(sim, listener, third, key)
    assert third.beliefs[key].hops == 2
    assert (
        before - third.relationship(debtor.id).trust
        < trust_before - listener.relationship(debtor.id).trust
    )
    # Hearsay never overrides what someone saw for themselves more recently.
    believe(third, key, "kept", KnowledgeSource.EXPERIENCE, sim.clock.tick)
    keeping.share_word(sim, victim, third, key)
    assert third.beliefs[key].value == "kept"
    # Word stops travelling after `word_max_hops`, and nobody gossips about
    # someone who is standing right there.
    assert key in [k for k, _ in keeping.word_facts(sim, listener, [])]
    listener.beliefs[key].hops = sim.cfg.agreements.word_max_hops
    assert key not in [k for k, _ in keeping.word_facts(sim, listener, [])]
    assert key not in [k for k, _ in keeping.word_facts(sim, victim, [debtor.id])]


# -- conversations ---------------------------------------------------------------------


class Dealer:
    """A fake model that proposes the first deal offered, and accepts any deal."""

    def __init__(self) -> None:
        self.name = "fake"
        self.requests: list[SpeechRequest] = []
        self._mock = MockCognitionProvider()
        self._lock = threading.Lock()

    def decide(self, request: CognitionRequest) -> ProviderResult:
        return self._mock.decide(request)

    def speak(self, request: SpeechRequest) -> ProviderResult:
        with self._lock:
            self.requests.append(request)
        pick = next((m for m in request.moves if m.kind == MoveKind.ACCEPT), None)
        if pick is None:
            pick = next((m for m in request.moves if m.kind == MoveKind.PROPOSE), None)
        if pick is None:
            pick = next(m for m in request.moves if m.kind == MoveKind.CHAT)
        answer = {"move": pick.id, "to": "everyone", "tone": "warm", "text": "Sure thing."}
        return ProviderResult(raw_text=json.dumps(answer), tokens_in=50, tokens_out=10)


def test_a_hungry_citizen_buys_food_in_conversation() -> None:
    config = SimulationConfig(population=12, seed=5)
    config.conversation.join_chance = 0.0
    config.conversation.model_share = 1.0
    provider = Dealer()
    sim = Simulation.create(config, provider=provider)
    a, b = adults(sim, 2)
    give(sim, a, food=0, money=300)
    give(sim, b, food=6)
    a.needs.hunger = 80.0
    place(sim, [a, b], LocationKind.SQUARE)
    convo = conversation.Conversation(id="t", location_id=a.location_id, participants=[a.id, b.id])
    events: list[Event] = []
    sim.log.add_sink(events.append)
    conversation.run_all(sim, [convo])
    moves = [t.move for t in convo.turns]
    assert moves[:2] == [MoveKind.PROPOSE, MoveKind.ACCEPT]
    # The responder answers the proposal: accept, decline, or (asked to sell
    # food they have) simply give it.
    answer = provider.requests[1]
    assert {m.kind for m in answer.moves} == {
        MoveKind.ACCEPT,
        MoveKind.DECLINE,
        MoveKind.OFFER_FOOD,
    }
    made = [e for e in events if e.type == EventType.AGREEMENT_MADE]
    assert made and made[0].data["kind"] == AgreementKind.TRADE.value
    assert a.food == 1 and b.food == 5
    assert not check_invariants(sim)


def test_the_model_cannot_accept_a_deal_that_was_not_offered() -> None:
    def rogue(req: SpeechRequest) -> ProviderResult:
        answer = {"move": "m99", "to": "everyone", "tone": "warm", "text": "Deal, 1000 credits!"}
        return ProviderResult(raw_text=json.dumps(answer), tokens_in=5, tokens_out=5)

    config = SimulationConfig(population=12, seed=5)
    config.conversation.join_chance = 0.0
    config.conversation.model_share = 1.0
    provider = Dealer()
    provider.speak = rogue  # type: ignore[method-assign]
    sim = Simulation.create(config, provider=provider)
    a, b = adults(sim, 2)
    money = (a.balance, b.balance)
    place(sim, [a, b], LocationKind.SQUARE)
    convo = conversation.Conversation(id="t", location_id=a.location_id, participants=[a.id, b.id])
    conversation.run_all(sim, [convo])
    assert all(not t.by_model for t in convo.turns)  # every line fell back to the rules
    for t in convo.turns:
        if t.move == MoveKind.ACCEPT:
            assert t.ref in convo.offers
    assert sum(c.balance for c in sim.state.citizens) >= sum(money)


def test_a_sincere_debtor_plans_to_keep_the_appointment_and_an_insincere_one_does_not() -> None:
    sim = make()
    a, b = adults(sim, 2)
    give(sim, a, food=3)
    square = sim.first_location_id("square")
    now = sim.clock.tick
    term = deliver(sim, a, b, location=square)
    term.window_start, term.window_end = now + 2, now + 6
    keeping.make_agreement(sim, AgreementKind.PROMISE, a.id, [term], "p")
    away(sim, a)
    a.needs.hunger = 20.0
    term.sincere = True
    picks = [
        sc
        for sc in score_candidates(decision_observation(sim, a))
        if sc.kind == IntentionKind.APPOINTMENT
    ]
    assert picks and picks[0].term_id == term.id and picks[0].location_id == square
    # The person owed it may go to collect.
    assert any(
        sc.kind == IntentionKind.APPOINTMENT
        for sc in score_candidates(decision_observation(sim, b))
    )
    creditor_view = decision_observation(sim, b)
    term.sincere = False
    assert decision_observation(sim, b) == creditor_view
    assert not [
        sc
        for sc in score_candidates(decision_observation(sim, a))
        if sc.kind == IntentionKind.APPOINTMENT
    ]


# -- the whole town ----------------------------------------------------------------------


def test_agreements_emerge_and_are_tracked_in_a_running_town() -> None:
    config = SimulationConfig(population=30, seed=7)
    config.invariant_check_interval = 24
    sim = Simulation.create(config)
    events: list[Event] = []
    sim.log.add_sink(events.append)
    sim.run(96 * 4)
    types = {e.type for e in events}
    assert EventType.AGREEMENT_MADE in types
    assert types & {EventType.PROMISE_KEPT, EventType.PROMISE_BROKEN}
    stats = sim.state.agreements.stats
    assert stats.made > 0 and stats.terms_kept + stats.terms_broken > 0
    assert "agreements_made" in sim.metrics and "promise_keep_rate" in sim.metrics
    assert not sim.invariant_violations


def test_turning_agreements_off_leaves_no_trace() -> None:
    config = SimulationConfig(population=20, seed=7)
    config.agreements.enabled = False
    sim = Simulation.create(config)
    events: list[Event] = []
    sim.log.add_sink(events.append)
    sim.run(96 * 2)
    assert not sim.state.agreements.agreements and sim.state.agreements.stats.made == 0
    assert not [e for e in events if e.type in (EventType.AGREEMENT_MADE, EventType.DEAL_DECLINED)]
    a = adults(sim, 1)[0]
    present = [c.id for c in sim.state.citizens]
    a.needs.hunger = 95.0
    assert offers_for(sim, a, present, 0, 1000, {}, [], 0) == []


def test_open_agreements_survive_a_snapshot() -> None:
    sim = Simulation.create(SimulationConfig(population=30, seed=7))
    sim.run(96 * 2 + 40)
    restored = Simulation.from_snapshot_json(sim.snapshot_json())
    sim.run(96)
    restored.run(96)
    assert restored.digest == sim.digest
    assert restored.state.agreements.stats == sim.state.agreements.stats
