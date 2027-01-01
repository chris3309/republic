"""Forming agreements, and checking every tick whether terms are kept.

Agreements are formed by `make_agreement` (conversations call it through
`form_offer`; other systems can call it directly). The engine then runs
`tick` once per tick, after the tick's conversations:

1. A term whose party has died is void.
2. A deferred delivery can be handed over whenever the debtor and the
   beneficiary are within talking distance and awake, from the moment it is
   agreed until the end of its window. The debtor decides at most once an
   hour, with a probability shaped by whether they meant it (drawn when the
   deal was made), honesty, loyalty, greed and how much they need what they
   would give. Goods move only through the ledger.
3. During a window, the engine notes who is at the agreed place.
4. When a window ends, an open term is resolved: kept (for meetings: they
   were there), broken, or lapsed (the debtor came with the goods and the
   beneficiary did not). The beneficiary's own view of the debtor changes,
   they remember it, and they come to believe something about the debtor's
   word (`word:<id>`) that they can pass on in conversation.

Formulas are in docs/SIMULATION_RULES.md §12; keep the two in sync.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents import advice
from republic.agents.citizen import Activity, Citizen
from republic.agents.knowledge import believed_food_price, money_need
from republic.agreements.models import (
    CREDITS,
    Agreement,
    AgreementKind,
    Term,
    TermKind,
    TermStatus,
)
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.minds.assignment import uses_model
from republic.minds.desk import Case, decide_later, decide_now, is_waiting
from republic.minds.registry import Data

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

WORD_PREFIX = "word:"
DEAL_REASON = "deal"  # ledger reason for every movement an agreement makes
# What a model mind can choose (minds/promises.py).
MEANT, PRETENDED = "mean", "pretend"
KEEP, HOLD_BACK = "keep", "hold_back"


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def is_immune(sim: Simulation, citizen_id: str) -> bool:
    """The Ring of Gyges: broken promises leave this citizen's standing untouched."""
    names = sim.cfg.agreements.reputation_immune
    if not names:
        return False
    c = sim.citizens.get(citizen_id)
    return citizen_id in names or (c is not None and c.name in names)


def handover_window(sim: Simulation) -> tuple[int, int]:
    """Today's handover window if it is early enough, otherwise tomorrow's."""
    cfg = sim.cfg.agreements
    minute = sim.clock.minute_of_day
    delta = (cfg.handover_minute - minute) % (24 * 60)
    if minute >= cfg.same_day_cutoff_minute and minute < cfg.handover_minute:
        delta += 24 * 60
    if delta == 0:
        delta = 24 * 60
    start = sim.clock.tick + delta // sim.clock.tick_minutes
    return start, start + max(1, sim.clock.ticks_for_minutes(cfg.window_minutes))


def when_text(sim: Simulation, tick: int) -> str:
    """'today at 18:00' or 'tomorrow at 18:00' for a future tick."""
    then = sim.clock.time_at(tick)
    now = sim.clock.now
    day = (
        "today"
        if then.date() == now.date()
        else "tomorrow"
        if (then.date() - now.date()).days == 1
        else f"on {then:%A}"
    )
    return f"{day} at {then:%H:%M}"


# -- personality: meaning it, and keeping it ---------------------------------------


def sincerity_probability(sim: Simulation, debtor: Citizen, creditor_id: str) -> float:
    """Chance that the debtor means a promise when they make it."""
    p = debtor.personality
    rel = debtor.relationships.get(creditor_id)
    liking = max(0.0, rel.affinity) if rel is not None else 0.0
    reputation = 0.0 if is_immune(sim, debtor.id) else 0.15 * p.status_desire
    x = (
        0.4
        + 0.5 * p.honesty
        + 0.2 * p.loyalty * liking
        + reputation
        - 0.3 * p.greed * (1.0 - p.honesty)
    )
    return _clamp(x, 0.03, 0.99)


def _need_for(sim: Simulation, c: Citizen, term: Term) -> float:
    """0..1: how much the debtor needs what they would hand over."""
    if term.resource == CREDITS:
        return money_need(sim, c)
    hunger = c.needs.hunger / 100.0
    return hunger if c.food - term.quantity < 1 else 0.3 * hunger


def keep_probability(sim: Simulation, debtor: Citizen, term: Term) -> float:
    """Chance, at one encounter, that the debtor hands over what they owe."""
    p = debtor.personality
    reputation = 0.0 if is_immune(sim, debtor.id) else 0.15 * p.status_desire
    if term.sincere:
        need = _need_for(sim, debtor, term)
        x = 0.75 + 0.25 * p.honesty + 0.1 * p.loyalty + reputation - 0.6 * p.greed * need
    else:
        # They never meant it, but face to face some give in anyway.
        x = 0.05 + 0.2 * p.honesty + reputation
    return _clamp(x, 0.02, 0.99)


def can_hand_over(c: Citizen, term: Term) -> bool:
    if term.resource == CREDITS:
        return c.balance >= term.quantity
    return c.inventory.get(term.resource or "", 0) >= term.quantity


def owed(sim: Simulation, c: Citizen, resource: str) -> int:
    """What this citizen still means to hand over (sincere open deliveries)."""
    if not sim.cfg.agreements.enabled:
        return 0
    total = 0
    for ag in sim.state.agreements.agreements:
        for t in ag.terms:
            if (
                t.status == TermStatus.OPEN
                and t.kind == TermKind.DELIVER
                and t.from_id == c.id
                and t.resource == resource
                and t.sincere
            ):
                total += t.quantity
    return total


def appointments(sim: Simulation, c: Citizen) -> list[tuple[Agreement, Term, str]]:
    """Open terms with a place that concern this citizen: ("owe", ...) for their
    own deliveries and meetings, ("collect", ...) for deliveries owed to them."""
    found: list[tuple[Agreement, Term, str]] = []
    if not sim.cfg.agreements.enabled:
        return found
    for ag in sim.state.agreements.agreements:
        for t in ag.terms:
            if t.status != TermStatus.OPEN or t.location_id is None:
                continue
            if t.from_id == c.id:
                found.append((ag, t, "owe"))
            elif t.to_id == c.id and t.kind == TermKind.DELIVER:
                found.append((ag, t, "collect"))
    return found


# -- forming ------------------------------------------------------------------------


def _hand_over(sim: Simulation, term: Term) -> bool:
    giver = sim.citizens[term.from_id]
    if not can_hand_over(giver, term):
        return False
    if term.resource == CREDITS:
        tx = sim.ledger.transfer(term.from_id, term.to_id, term.quantity, DEAL_REASON, term.id)
    else:
        tx = sim.ledger.move_resource(
            term.from_id, term.to_id, term.resource or "", term.quantity, DEAL_REASON, term.id
        )
    term.transaction_seqs.append(tx.seq)
    return True


def describe_term(sim: Simulation, term: Term, *, deadline: bool = True) -> str:
    who = sim.name_of(term.from_id)
    if term.kind == TermKind.ATTEND:
        place = sim.name_of(term.location_id or "")
        return f"{who} meets {sim.name_of(term.to_id)} at {place}"
    what = (
        f"{term.quantity} credits"
        if term.resource == CREDITS
        else f"{term.quantity} {'portion' if term.quantity == 1 else 'portions'} of {term.resource}"
    )
    text = f"{who} gives {sim.name_of(term.to_id)} {what}"
    if not term.immediate and deadline:
        place = f" at {sim.name_of(term.location_id)}" if term.location_id else ""
        text += f"{place} by {sim.clock.time_at(term.window_end):%a %H:%M}"
    return text


def worth(sim: Simulation, c: Citizen, term: Term) -> int:
    """What is owed, in credits, at prices the debtor knows of."""
    if term.kind != TermKind.DELIVER:
        return 0
    if term.resource == CREDITS:
        return term.quantity
    return term.quantity * believed_food_price(sim, c)


def make_agreement(
    sim: Simulation,
    kind: AgreementKind,
    proposer_id: str,
    terms: list[Term],
    description: str,
    *,
    conversation_id: str | None = None,
    location_id: str | None = None,
) -> Agreement | None:
    """Form an agreement. Immediate terms are handed over now, all or nothing;
    if any party cannot hand over, nothing moves and the deal fails (None).
    For each deferred term, the engine draws whether the debtor means it."""
    tick = sim.clock.tick
    store = sim.state.agreements
    parties: list[str] = []
    for t in terms:
        for pid in (t.from_id, t.to_id):
            if pid not in parties:
                parties.append(pid)
    if any(pid not in sim.citizens or not sim.citizens[pid].alive for pid in parties):
        return None
    now = [t for t in terms if t.immediate]
    if not all(can_hand_over(sim.citizens[t.from_id], t) for t in now):
        store.stats.failed += 1
        sim.emit(
            EventType.DEAL_FAILED,
            f"The deal fell through: {description} ({sim.name_of(proposer_id)}'s offer), "
            "but one of them could not hand over.",
            parties,
            location_id,
            data={"kind": kind.value},
            importance=0.3,
        )
        return None
    ag_id = f"agr-{store.next_id}"
    store.next_id += 1
    rng = sim.rng.agreements
    for i, t in enumerate(terms):
        t.id = f"{ag_id}-t{i}"
        t.next_decision_tick = tick
    for t in now:
        _hand_over(sim, t)
        t.status = TermStatus.KEPT
        t.settled_tick = tick
    deferred = [t for t in terms if not t.immediate]
    for t in deferred:
        p_mean = sincerity_probability(sim, sim.citizens[t.from_id], t.to_id)
        t.sincere = rng.random() < p_mean
    thought_over = [t for t in deferred if uses_model(sim, sim.citizens[t.from_id])]
    cases = [
        Case(
            sim.citizens[t.from_id],
            MEANT if t.sincere else PRETENDED,
            {
                "term": t.id,
                "to": t.to_id,
                "what": describe_term(sim, t),
                "worth": worth(sim, sim.citizens[t.from_id], t),
            },
        )
        for t in thought_over
    ]
    for t, verdict in zip(thought_over, decide_now(sim, "mean_promise", cases), strict=True):
        t.sincere = verdict.choice == MEANT
    ag = Agreement(
        id=ag_id,
        kind=kind,
        proposer_id=proposer_id,
        parties=parties,
        made_tick=tick,
        description=description,
        terms=terms,
        conversation_id=conversation_id,
        location_id=location_id,
    )
    if not ag.open:
        ag.closed_tick = tick
    store.agreements.append(ag)
    store.stats.made += 1
    store.stats.by_kind[kind.value] = store.stats.by_kind.get(kind.value, 0) + 1
    ev = sim.emit(
        EventType.AGREEMENT_MADE,
        f"{' and '.join(sim.name_of(p) for p in parties)} agreed: {description}.",
        parties,
        location_id,
        data={
            "agreement": ag_id,
            "kind": kind.value,
            "deferred_terms": sum(1 for t in terms if not t.immediate),
        },
        importance=0.45 if ag.open else 0.35,
    )
    if ag.open:
        for pid in parties:
            others = [o for o in parties if o != pid]
            remember(
                sim.citizens[pid],
                tick,
                MemoryKind.PROMISE,
                f"Agreed with {' and '.join(sim.name_of(o) for o in others)}: {description}.",
                0.5,
                0.1,
                KnowledgeSource.EXPERIENCE,
                event_seq=ev.seq,
                others=others,
                tags=["promise", ag_id, *others],
                capacity=sim.cfg.memory.capacity,
            )
    return ag


# -- every tick ---------------------------------------------------------------------


def _awake(c: Citizen) -> bool:
    return c.alive and c.activity != Activity.SLEEPING


def tick(sim: Simulation) -> None:
    if not sim.cfg.agreements.enabled:
        return
    now = sim.clock.tick
    for ag in sim.state.agreements.agreements:
        if not ag.open:
            continue
        for t in ag.terms:
            if t.status != TermStatus.OPEN:
                continue
            debtor = sim.citizens[t.from_id]
            other = sim.citizens[t.to_id]
            if not debtor.alive or not other.alive:
                _resolve(sim, ag, t, TermStatus.VOID)
                continue
            in_window = t.window_start <= now < t.window_end
            if in_window and t.location_id is not None:
                if debtor.location_id == t.location_id and (
                    t.kind == TermKind.ATTEND or can_hand_over(debtor, t)
                ):
                    t.debtor_attended = True
                if other.location_id == t.location_id:
                    t.creditor_attended = True
            # A one-off delivery can be handed over early; a repeating one only
            # in its window.
            may_settle = in_window or (t.periods == 1 and now < t.window_end)
            if (
                t.kind == TermKind.DELIVER
                and may_settle
                and (now >= t.next_decision_tick or t.will_keep)
                and _awake(debtor)
                and _awake(other)
                and sim.can_talk(debtor, other)
            ):
                t.next_decision_tick = now + max(1, sim.clock.ticks_for_minutes(60))
                if can_hand_over(debtor, t) and _keeps_now(sim, debtor, t):
                    _hand_over(sim, t)
                    _period_done(sim, ag, t)
                    continue
            if (
                t.kind == TermKind.ATTEND
                and in_window
                and t.debtor_attended
                and (t.creditor_attended or now == t.window_end - 1)
            ):
                _period_done(sim, ag, t)
                continue
            if now >= t.window_end - 1:
                _expire(sim, ag, t)
        if not ag.open and ag.closed_tick is None:
            ag.closed_tick = now


def _keeps_now(sim: Simulation, debtor: Citizen, t: Term) -> bool:
    if t.will_keep:
        return True
    data: Data = {"term": t.id, "to": t.to_id}
    thinks = uses_model(sim, debtor)
    if thinks and is_waiting(sim, debtor, "keep_promise", data):
        return False
    keeps = sim.rng.agreements.random() < keep_probability(sim, debtor, t)
    if not thinks:
        return keeps
    rule = KEEP if keeps else HOLD_BACK
    last = t.window_end - 1  # after this tick the promise is broken
    if sim.cfg.minds.wait:
        [verdict] = decide_now(sim, "keep_promise", [Case(debtor, rule, data)])
        return verdict.choice == KEEP
    if sim.clock.tick >= last:
        return keeps  # no time left to think
    # What is handed over cannot be taken back, so nothing changes hands before
    # they have made up their mind (`made_up_mind`).
    by_tick = min(last, t.next_decision_tick)
    decide_later(sim, debtor, "keep_promise", rule, data, by_tick)
    return False


# -- answers of model minds that come after the moment (minds/promises.py) ---------


def open_term(sim: Simulation, c: Citizen, term_id: str) -> tuple[Agreement, Term] | None:
    """The unsettled term with this id, if this citizen owes it."""
    for ag in sim.state.agreements.agreements:
        for t in ag.terms:
            if t.id == term_id and t.from_id == c.id and t.status == TermStatus.OPEN:
                return ag, t
    return None


def made_up_mind(sim: Simulation, c: Citizen, term_id: str, choice: str) -> bool:
    """They decided whether to give what they owe. If the other has left in the
    meantime, someone who means to keep their word does so when they next meet."""
    found = open_term(sim, c, term_id)
    if found is None:
        return False
    if choice != KEEP:
        return True
    ag, t = found
    other = sim.citizens[t.to_id]
    in_time = sim.clock.tick < t.window_end and (t.periods == 1 or sim.clock.tick >= t.window_start)
    if not in_time:
        return False
    together = _awake(c) and _awake(other) and sim.can_talk(c, other)
    if not (together and can_hand_over(c, t)):
        t.will_keep = True
        return True
    _hand_over(sim, t)
    _period_done(sim, ag, t)
    if not ag.open and ag.closed_tick is None:
        ag.closed_tick = sim.clock.tick
    return True


def _period_done(sim: Simulation, ag: Agreement, t: Term) -> None:
    t.periods_done += 1
    t.will_keep = False  # the next time is another decision
    if t.periods_done >= t.periods:
        _resolve(sim, ag, t, TermStatus.KEPT)
        return
    # A repeating term: the next period's window.
    _consequences(sim, ag, t, TermStatus.KEPT)
    t.window_start += t.period_ticks
    t.window_end += t.period_ticks
    t.debtor_attended = False
    t.creditor_attended = False


def _expire(sim: Simulation, ag: Agreement, t: Term) -> None:
    if (
        t.kind == TermKind.DELIVER
        and t.location_id is not None
        and t.debtor_attended
        and not t.creditor_attended
    ):
        _resolve(sim, ag, t, TermStatus.LAPSED)
        return
    if t.kind == TermKind.ATTEND and t.debtor_attended:
        _period_done(sim, ag, t)
        return
    _resolve(sim, ag, t, TermStatus.BROKEN)


def _resolve(sim: Simulation, ag: Agreement, t: Term, status: TermStatus) -> None:
    t.status = status
    t.settled_tick = sim.clock.tick
    stats = sim.state.agreements.stats
    if status == TermStatus.KEPT:
        stats.terms_kept += 1
        sim.citizens[t.from_id].promises_kept += 1
    elif status == TermStatus.BROKEN:
        stats.terms_broken += 1
        sim.citizens[t.from_id].promises_broken += 1
    elif status == TermStatus.LAPSED:
        stats.terms_lapsed += 1
    else:
        stats.terms_void += 1
    _consequences(sim, ag, t, status)
    for pid in (t.from_id, t.to_id):
        c = sim.citizens[pid]
        if c.intention is not None and c.intention.term_id == t.id:
            c.intention = None


def _consequences(sim: Simulation, ag: Agreement, t: Term, status: TermStatus) -> None:
    cfg = sim.cfg.agreements
    tick = sim.clock.tick
    debtor = sim.citizens[t.from_id]
    other = sim.citizens[t.to_id]
    what = describe_term(sim, t, deadline=False)
    data: dict[str, int | float | str | bool | None] = {
        "agreement": ag.id,
        "term": t.id,
        "kind": t.kind.value,
        "sincere": t.sincere,
    }
    if status == TermStatus.VOID:
        sim.emit(
            EventType.PROMISE_LAPSED,
            f"A promise came to nothing because someone died: {what}.",
            [debtor.id, other.id],
            t.location_id,
            data={**data, "status": "void"},
            importance=0.2,
        )
        return
    if status == TermStatus.LAPSED:
        rel = debtor.relationship(other.id)
        rel.affinity = max(-1.0, rel.affinity - 0.03)
        sim.emit(
            EventType.PROMISE_LAPSED,
            f"{debtor.name} came to hand over as agreed, but {other.name} never showed up.",
            [debtor.id, other.id],
            t.location_id,
            data={**data, "status": "lapsed"},
            importance=0.35,
        )
        remember(
            debtor,
            tick,
            MemoryKind.SOCIAL,
            f"I waited for {other.name} at {sim.name_of(t.location_id or '')} but they never came.",
            0.35,
            -0.2,
            KnowledgeSource.EXPERIENCE,
            others=[other.id],
            tags=["promise", ag.id, other.id],
            capacity=sim.cfg.memory.capacity,
        )
        return
    if status == TermStatus.KEPT:
        if t.kind == TermKind.ATTEND and not t.creditor_attended:
            # They came; the other did not. Nothing to thank them for, but no blame.
            sim.emit(
                EventType.PROMISE_KEPT,
                f"{debtor.name} came to meet {other.name} at {sim.name_of(t.location_id or '')}.",
                [debtor.id, other.id],
                t.location_id,
                data={**data, "status": "kept", "met": False},
                importance=0.25,
            )
            return
        ev = sim.emit(
            EventType.PROMISE_KEPT,
            f"{debtor.name} kept their word: {what}.",
            [debtor.id, other.id],
            t.location_id or debtor.location_id,
            data={**data, "status": "kept", "met": t.kind == TermKind.ATTEND},
            importance=0.45,
        )
        weight = 0.5 if t.kind == TermKind.ATTEND else 1.0
        rel = other.relationship(debtor.id)
        rel.trust = _clamp(rel.trust + weight * cfg.kept_trust_gain * (1.0 - rel.trust))
        rel.affinity = _clamp(rel.affinity + weight * cfg.kept_affinity_gain, -1.0, 1.0)
        rel.promises_kept += 1
        if t.kind == TermKind.DELIVER:
            advice.word(sim, other, debtor, kept=True)
            # Turning up to meet a friend is expected; a delivered promise is news.
            believe(other, f"{WORD_PREFIX}{debtor.id}", "kept", KnowledgeSource.EXPERIENCE, tick)
        remember(
            other,
            tick,
            MemoryKind.PROMISE,
            f"{debtor.name} kept their word: {what}.",
            0.45,
            0.4,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[debtor.id],
            tags=["promise", "kept", ag.id, debtor.id],
            capacity=sim.cfg.memory.capacity,
        )
        debtor.needs.purpose = min(100.0, debtor.needs.purpose + 2.0)
        return
    # Broken.
    immune = is_immune(sim, debtor.id)
    # Missing a meeting the other side also missed changes nobody's view.
    noticed = t.kind == TermKind.DELIVER or t.creditor_attended
    ev = sim.emit(
        EventType.PROMISE_BROKEN,
        f"{debtor.name} broke their word to {other.name}: {what}"
        + (" (nobody held it against them)" if immune and noticed else "")
        + ".",
        [debtor.id, other.id],
        t.location_id or debtor.location_id,
        data={**data, "status": "broken", "noticed": noticed, "unseen": immune},
        importance=0.55 if noticed else 0.3,
    )
    remember(
        debtor,
        tick,
        MemoryKind.PROMISE,
        f"I did not keep my word to {other.name}: {what}.",
        0.4,
        -0.4 * debtor.personality.honesty,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        others=[other.id],
        tags=["promise", "broken", ag.id, other.id],
        capacity=sim.cfg.memory.capacity,
    )
    if not noticed:
        return
    if immune:
        sim.state.agreements.stats.broken_unseen += 1
        return
    weight = 0.5 if t.kind == TermKind.ATTEND else 1.0
    temper = 0.6 + 0.4 * (1.0 - other.personality.agreeableness)
    rel = other.relationship(debtor.id)
    rel.trust = _clamp(rel.trust - weight * cfg.broken_trust_loss * temper)
    rel.affinity = _clamp(rel.affinity - weight * cfg.broken_affinity_loss * temper, -1.0, 1.0)
    rel.promises_broken += 1
    advice.word(sim, other, debtor, kept=False)
    believe(other, f"{WORD_PREFIX}{debtor.id}", "broke", KnowledgeSource.EXPERIENCE, tick)
    remember(
        other,
        tick,
        MemoryKind.GRIEVANCE,
        f"{debtor.name} broke their word to me: {what}.",
        0.65,
        -0.6,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        others=[debtor.id],
        tags=["promise", "broken", ag.id, debtor.id],
        capacity=sim.cfg.memory.capacity,
    )


# -- word of mouth ------------------------------------------------------------------


def word_facts(sim: Simulation, c: Citizen, present: list[str]) -> list[tuple[str, str]]:
    """(belief key, value) about absent people's word, fresh enough to pass on."""
    if not sim.cfg.agreements.enabled:
        return []
    cfg = sim.cfg.agreements
    horizon = cfg.word_days * sim.clock.ticks_per_day
    found = [
        (b.key, str(b.value))
        for b in c.beliefs.values()
        if b.key.startswith(WORD_PREFIX)
        and b.key[len(WORD_PREFIX) :] not in present
        and sim.clock.tick - b.origin_tick < horizon
        and b.hops < cfg.word_max_hops
    ]
    found.sort(key=lambda kv: (kv[1] != "broke", kv[0]))
    return found[:2]


def share_word(sim: Simulation, speaker: Citizen, listener: Citizen, key: str) -> None:
    """Tell a listener how someone kept or broke their word. The listener's
    trust in that person moves, scaled by how much they trust the speaker,
    unless they already know better (fresher knowledge is never overridden)."""
    fact = speaker.beliefs.get(key)
    subject_id = key[len(WORD_PREFIX) :]
    if fact is None or subject_id == listener.id or subject_id not in sim.citizens:
        return
    cfg = sim.cfg.agreements
    tick = sim.clock.tick
    trust = listener.relationship(speaker.id).trust
    changed = believe(
        listener,
        key,
        fact.value,
        KnowledgeSource.HEARSAY,
        tick,
        confidence=fact.confidence * 0.85 * (0.5 + 0.5 * trust),
        source_citizen_id=speaker.id,
        origin_tick=fact.origin_tick,
        hops=fact.hops + 1,
    )
    if not changed:
        return
    broke = fact.value == "broke"
    rel = listener.relationship(subject_id)
    shift = (-cfg.word_broke_trust_shift if broke else cfg.word_kept_trust_shift) * trust
    rel.trust = _clamp(rel.trust + shift)
    if broke:
        rel.affinity = _clamp(rel.affinity - 0.4 * cfg.word_broke_trust_shift * trust, -1.0, 1.0)
    sim.state.agreements.stats.word_passed += 1
    subject = sim.name_of(subject_id)
    verb = "breaks their word" if broke else "keeps their word"
    ev = sim.emit(
        EventType.GOSSIP,
        f"{speaker.name} told {listener.name} that {subject} {verb}.",
        [speaker.id, listener.id, subject_id],
        speaker.location_id,
        data={
            "kind": "word",
            "about": subject_id,
            "value": str(fact.value),
            "hops": fact.hops + 1,
            "trust_shift": round(shift, 3),
        },
        importance=0.35,
    )
    remember(
        listener,
        tick,
        MemoryKind.SOCIAL,
        f"{speaker.name} told me {subject} {verb}.",
        0.35,
        -0.3 if broke else 0.1,
        KnowledgeSource.HEARSAY,
        event_seq=ev.seq,
        others=[speaker.id, subject_id],
        tags=["promise", "gossip", subject_id],
        source_citizen_id=speaker.id,
        confidence=trust,
        capacity=sim.cfg.memory.capacity,
    )


# -- daily --------------------------------------------------------------------------


def daily(sim: Simulation) -> None:
    """Drop closed agreements older than `history_days` (the counters keep them)."""
    store = sim.state.agreements
    horizon = sim.cfg.agreements.history_days * sim.clock.ticks_per_day
    now = sim.clock.tick
    store.agreements = [
        a for a in store.agreements if a.closed_tick is None or now - a.closed_tick <= horizon
    ]


def keep_rate(sim: Simulation) -> float:
    s = sim.state.agreements.stats
    total = s.terms_kept + s.terms_broken
    return round(s.terms_kept / total, 4) if total else 0.0
