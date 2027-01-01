"""Conversations: several turns between two or more citizens.

A conversation starts when one citizen talks to another and they accept (see
`Simulation._talk`), or when coworkers chat on shift. Free citizens nearby may
join, up to `max_group_size`. The whole exchange happens within the tick.

Each turn, one participant speaks. The speaker picks a structured *move* the
engine offers (greet, chat, share a fact they believe, give an opinion of
someone absent, ask for food, offer food, leave), who it is addressed to, a
tone, and a line of text. The lines come from a rule-based speaker (default,
deterministic) or, for a share of conversations when a real Tier 3 provider
is set up, from the model (`cognition/speech.py`).

The engine, not the text, decides what happens:

- `share` moves pass the speaker's belief to the listeners through the
  gossip rules (provenance, hops, distortion, trust);
- `opinion` moves shift listeners' views of the person discussed;
- `offer_food` moves transfer one unit of food through the ledger, if the
  giver still has it;
- `propose` moves put an engine-written deal on the table (agreements/); the
  person addressed answers next with `accept` or `decline`, and only an
  accepted deal becomes an agreement the engine then tracks;
- `word` moves pass on how an absent person kept or broke their word, which
  moves listeners' trust in them;
- `advise` moves pass on one of the speaker's insights, which listeners take
  on as evidence weighed by their trust in the speaker (agents/advice.py);
- the tone of the turns between two people drives how each updates their
  (directional) view of the other.

Running a conversation has two phases. `plan` decides every turn and reads
the world without changing it, so conversations voiced by a model can be
planned in parallel threads; `apply` then changes the world, conversation by
conversation and turn by turn, in a fixed order. Planning randomness comes
from a `random.Random` seeded from the `social` stream, so it does not depend
on thread timing.
"""

from __future__ import annotations

import random
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from republic.agents import advice, experience
from republic.agents.citizen import Activity, Citizen, LifeStage
from republic.agents.insight_choices import key as insight_key
from republic.agents.perception import citizen_context, visibly_starving
from republic.agents.social import willingness
from republic.agreements import keeping as agreements
from republic.agreements.models import CREDITS
from republic.agreements.offers import Offer, accept_probability, offers_for
from republic.cognition.provider import ProviderResult
from republic.cognition.service import NotAskedError, SpeechRound
from republic.cognition.speech import (
    EVERYONE,
    TONE_VALUE,
    Move,
    MoveKind,
    Participant,
    SpeechRequest,
    Tone,
    parse_speech,
)
from republic.cognition.triggers import sanitize
from republic.crime import accusations
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.memory.models import Belief, KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.minds import words
from republic.minds.assignment import in_use, uses_model
from republic.rumours import tracking
from republic.simulation.rng import derive_seed

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

SHAREABLE_PREFIXES = (
    "price:food:",
    "opening:",
    "wage:",
    "stock:food:",
    "wild_food:",
    "rent:",  # housing listings (only exist with the housing market on)
    "sale:",
    "free:",
    # Civic news: founding drives, councils and laws (institutions/civics.py).
    "drive:",
    "council:",
    "law:",
)
MAX_FACT_MOVES = 3
MAX_OPINION_MOVES = 2
HUNGRY = 60.0


@dataclass
class Turn:
    index: int
    speaker_id: str
    to_id: str | None  # None means everyone present
    move: MoveKind
    ref: str | None
    tone: float
    text: str
    by_model: bool
    listeners: list[str]  # who heard it (present at the time, not the speaker)


@dataclass
class ModelCall:
    request: SpeechRequest
    result: ProviderResult | Exception
    valid: bool
    error: str | None
    timeout_cost: int = 0


@dataclass
class Conversation:
    id: str
    location_id: str | None
    participants: list[str]
    at_work: bool = False
    seed: int = 0
    model_turns: int = 0  # how many lines the model may write
    voices: list[str] | None = None  # whose lines it writes; None means anyone's
    money_left: int = 0
    peak_cost: int = 0
    turns: list[Turn] = field(default_factory=list)
    calls: list[ModelCall] = field(default_factory=list)
    offers: dict[str, Offer] = field(default_factory=dict)


# -- opening and joining ----------------------------------------------------------


def free_to_join(sim: Simulation, c: Citizen, convo: Conversation) -> bool:
    if not c.alive or c.talked_tick == sim.clock.tick or c.id in convo.participants:
        return False
    if c.activity == Activity.SLEEPING or c.travel is not None:
        return False
    if c.life_stage == LifeStage.INFANT:
        return False
    return convo.at_work or c.activity != Activity.WORKING


def recruit(sim: Simulation, convo: Conversation) -> None:
    """Nearby free citizens may join, drawn by extraversion and liking."""
    cfg = sim.cfg.conversation
    rng = sim.rng.social
    first = sim.citizens[convo.participants[0]]
    candidates = [
        o for o in sim.nearby(first) if free_to_join(sim, o, convo) and sim.can_talk(first, o)
    ]
    for o in candidates:
        if len(convo.participants) >= cfg.max_group_size:
            break
        likes = [o.relationships[p].affinity for p in convo.participants if p in o.relationships]
        warmth = sum(likes) / len(likes) if likes else 0.0
        chance = cfg.join_chance * (0.4 + o.personality.extraversion) * (1.0 + 0.5 * warmth)
        if rng.random() < chance:
            convo.participants.append(o.id)
            o.talked_tick = sim.clock.tick


# -- planning (reads the world, changes nothing) -------------------------------


def _shareable(sim: Simulation, c: Citizen) -> list[Belief]:
    tick = sim.clock.tick
    facts = [
        b
        for b in c.beliefs.values()
        if b.key.startswith(SHAREABLE_PREFIXES)
        and tick - b.origin_tick < 2 * sim.clock.ticks_per_day
    ]
    facts.sort(key=lambda b: (-b.origin_tick, b.key))
    return facts[:MAX_FACT_MOVES]


def _opinions(c: Citizen, present: list[str]) -> list[tuple[str, float]]:
    found = [
        (r.target_id, r.affinity)
        for r in c.relationships.values()
        if r.target_id not in present and abs(r.affinity) >= 0.35 and r.familiarity >= 0.2
    ]
    found.sort(key=lambda t: (-abs(t[1]), t[0]))
    return found[:MAX_OPINION_MOVES]


@dataclass
class _Plan:
    """Planning state for one conversation (local copies, never the world)."""

    present: list[str]
    food: dict[str, int]
    spoken: list[str] = field(default_factory=list)
    asked_by: dict[str, str] = field(default_factory=dict)  # requester -> asked
    asked_already: list[str] = field(default_factory=list)
    # Facts and people already brought up here: not worth repeating.
    mentioned: list[str] = field(default_factory=list)
    money: dict[str, int] = field(default_factory=dict)
    # Deals on the table: responder -> offer id, until they answer.
    pending: dict[str, str] = field(default_factory=dict)
    proposals: dict[str, int] = field(default_factory=dict)  # speaker -> how many made
    dealt_pairs: list[str] = field(default_factory=list)  # "a|b": one offer per pair


def _pair(a: str, b: str) -> str:
    return f"{a}|{b}" if a < b else f"{b}|{a}"


def available_moves(
    sim: Simulation,
    c: Citizen,
    plan: _Plan,
    turn: int,
    convo: Conversation | None = None,
) -> list[Move]:
    moves: list[Move] = []

    def add(
        kind: MoveKind, description: str, ref: str | None = None, target: str | None = None
    ) -> None:
        moves.append(
            Move(
                id=f"m{len(moves) + 1}",
                kind=kind,
                description=description,
                ref=ref,
                target_name=target,
            )
        )

    others = [o for o in plan.present if o != c.id]
    pending = plan.pending.get(c.id)
    if pending is not None and convo is not None:
        offer = convo.offers[pending]
        proposer = sim.name_of(offer.proposer_id)
        add(MoveKind.ACCEPT, f"Accept {proposer}'s offer: {offer.summary}", ref=offer.id)
        add(MoveKind.DECLINE, f"Turn down {proposer}'s offer", ref=offer.id)
        wants_food = any(t.from_id == c.id and t.resource == FOOD for t in offer.terms)
        if wants_food and plan.food[c.id] >= 1:
            # Asked to sell or lend food, they can also simply give it.
            add(
                MoveKind.OFFER_FOOD,
                f"Give {proposer} one portion of your food for nothing "
                f"(you have {plan.food[c.id]})",
                ref=offer.proposer_id,
                target=proposer,
            )
        return moves
    if c.id not in plan.spoken:
        add(MoveKind.GREET, "Greet the others (introduce yourself to anyone new)")
    add(MoveKind.CHAT, "Chat: small talk, how you feel, your plans, or reply to what was said")
    for b in _shareable(sim, c):
        if b.key in plan.mentioned:
            continue
        add(MoveKind.SHARE, f"Tell them {sim.describe_belief(b.key, b.value)}", ref=b.key)
    for target_id, affinity in _opinions(c, plan.present):
        if target_id in plan.mentioned:
            continue
        view = "you like them" if affinity > 0 else "you dislike them"
        add(
            MoveKind.OPINION,
            f"Say what you think of {sim.name_of(target_id)} ({view})",
            ref=target_id,
        )
    if c.needs.hunger >= HUNGRY and plan.food[c.id] == 0 and c.id not in plan.asked_already:
        add(MoveKind.ASK_FOOD, "Ask for some food (you are hungry and have none)")
    for o in others:
        asked = plan.asked_by.get(o) == c.id
        starving = visibly_starving(sim.citizens[o])
        if plan.food[c.id] >= (1 if asked else 2) and (asked or starving):
            name = sim.name_of(o)
            add(
                MoveKind.OFFER_FOOD,
                f"Give {name} one portion of your food (you have {plan.food[c.id]})",
                ref=o,
                target=name,
            )
    if convo is not None and sim.cfg.crime.enabled:
        for key, what in accusations.to_tell(sim, c, others):
            if key not in plan.mentioned:
                add(MoveKind.ACCUSE, f"Tell them {what}", ref=key)
    for insight in advice.to_give(sim, c, plan.present):
        ref = insight_key(insight.topic, insight.about)
        if ref in plan.mentioned:
            continue
        add(
            MoveKind.ADVISE,
            f"Pass on what you have learned: {insight.text} ({advice.sure_words(sim, insight)})",
            ref=ref,
        )
    if convo is not None and sim.cfg.agreements.enabled:
        for key, value in agreements.word_facts(sim, c, plan.present):
            if key in plan.mentioned:
                continue
            subject = sim.name_of(key[len(agreements.WORD_PREFIX) :])
            verb = "broke their word" if value == "broke" else "kept their word"
            add(MoveKind.WORD, f"Tell them {subject} {verb}", ref=key)
        if plan.proposals.get(c.id, 0) < sim.cfg.agreements.max_proposals_per_speaker:
            excluded = [
                o for o in others if _pair(c.id, o) in plan.dealt_pairs or o in plan.pending
            ]
            for offer in offers_for(
                sim,
                c,
                plan.present,
                plan.food[c.id],
                plan.money[c.id],
                plan.asked_by,
                excluded,
                len(convo.offers),
            ):
                convo.offers[offer.id] = offer
                add(
                    MoveKind.PROPOSE,
                    offer.pitch,
                    ref=offer.id,
                    target=sim.name_of(offer.responder_id),
                )
    if turn >= 1:
        add(MoveKind.LEAVE, "Say goodbye and leave the conversation")
    return moves


def _next_speaker(sim: Simulation, convo: Conversation, plan: _Plan, rng: random.Random) -> Citizen:
    if not convo.turns:
        return sim.citizens[convo.participants[0]]
    last = convo.turns[-1]
    if last.to_id is not None and last.to_id in plan.present:
        return sim.citizens[last.to_id]  # someone spoken to answers
    options = [p for p in plan.present if p != last.speaker_id] or plan.present
    weights = []
    for pid in options:
        c = sim.citizens[pid]
        weights.append(0.3 + c.personality.extraversion + c.needs.social / 100.0)
    return sim.citizens[rng.choices(options, weights=weights, k=1)[0]]


def _rule_tone(c: Citizen, others: list[str], rng: random.Random) -> float:
    p = c.personality
    likes = [c.relationships[o].affinity for o in others if o in c.relationships]
    affinity = sum(likes) / len(likes) if likes else 0.0
    tone = (
        0.12
        + 0.35 * p.agreeableness
        + 0.25 * affinity
        + 0.1 * c.emotion.valence
        - 0.3 * p.aggressiveness
        + rng.gauss(0.0, 0.25)
    )
    return max(-1.0, min(1.0, tone))


def _tone_word(tone: float) -> Tone:
    if tone > 0.25:
        return Tone.WARM
    if tone > -0.2:
        return Tone.NEUTRAL
    if tone > -0.5:
        return Tone.COLD
    return Tone.HOSTILE


def _rule_turn(
    sim: Simulation,
    convo: Conversation,
    plan: _Plan,
    speaker: Citizen,
    moves: list[Move],
    rng: random.Random,
) -> tuple[Move, str | None, float]:
    """The rule-based speaker: weighted choice among the offered moves."""
    p = speaker.personality
    turn = len(convo.turns)
    others = [o for o in plan.present if o != speaker.id]
    strangers = [o for o in others if o not in speaker.relationships]
    weights: list[float] = []
    for m in moves:
        if m.kind == MoveKind.GREET:
            w = 8.0 if strangers else 0.6
        elif m.kind == MoveKind.CHAT:
            w = 1.0
        elif m.kind == MoveKind.SHARE:
            n_facts = sum(1 for x in moves if x.kind == MoveKind.SHARE)
            w = (0.3 + 0.4 * p.extraversion) / n_facts * 1.2
        elif m.kind == MoveKind.OPINION:
            w = 0.15 * (0.5 + p.extraversion)
        elif m.kind == MoveKind.ASK_FOOD:
            w = 4.0
        elif m.kind == MoveKind.OFFER_FOOD:
            w = 3.0 * max(0.0, willingness(speaker, m.ref or ""))
            if speaker.id in plan.pending:
                w *= 0.5  # asked to sell, giving it away is less expected
        elif m.kind == MoveKind.PROPOSE:
            w = convo.offers[m.ref or ""].weight
        elif m.kind in (MoveKind.ACCEPT, MoveKind.DECLINE):
            yes = accept_probability(
                sim,
                speaker,
                convo.offers[m.ref or ""],
                plan.food[speaker.id],
                plan.money[speaker.id],
            )
            w = yes if m.kind == MoveKind.ACCEPT else 1.0 - yes
        elif m.kind == MoveKind.WORD:
            belief = speaker.beliefs.get(m.ref or "")
            broke = belief is not None and belief.value == "broke"
            w = (
                0.35 * (0.6 + 0.4 * (1.0 - p.agreeableness))
                if broke
                else 0.15 * (0.5 + p.extraversion)
            )
        elif m.kind == MoveKind.ACCUSE:
            # News like that is hard to keep to oneself, above all for the victim.
            w = 1.1 * (0.5 + p.extraversion) * (0.7 + 0.6 * (1.0 - p.agreeableness))
        elif m.kind == MoveKind.ADVISE:
            n_advice = sum(1 for x in moves if x.kind == MoveKind.ADVISE)
            w = sim.cfg.advice.weight * (0.5 + p.extraversion) / n_advice
        else:  # LEAVE
            w = max(0.0, 0.2 * turn * (1.3 - p.extraversion))
            if speaker.needs.social < 15:
                w += 0.4
        weights.append(w)
    move = rng.choices(moves, weights=weights, k=1)[0]
    tone = _rule_tone(speaker, others, rng)
    if move.kind == MoveKind.OFFER_FOOD:
        to: str | None = move.ref
    elif move.kind in (MoveKind.PROPOSE, MoveKind.ACCEPT, MoveKind.DECLINE):
        to = _deal_addressee(convo, move)
    elif move.kind == MoveKind.ASK_FOOD:
        to = max(
            others,
            key=lambda o: (
                speaker.relationships[o].affinity if o in speaker.relationships else 0.0,
                o,
            ),
        )
    elif convo.turns and convo.turns[-1].to_id == speaker.id:
        to = convo.turns[-1].speaker_id  # answer whoever spoke to you
    else:
        to = others[0] if len(others) == 1 else None
    return move, to, tone


def _deal_addressee(convo: Conversation, move: Move) -> str:
    offer = convo.offers[move.ref or ""]
    return offer.responder_id if move.kind == MoveKind.PROPOSE else offer.proposer_id


def _rule_text(
    sim: Simulation,
    speaker: Citizen,
    move: Move,
    to: str | None,
    tone: float,
    plan: _Plan,
    rng: random.Random,
    convo: Conversation | None = None,
) -> str:
    to_name = sim.citizens[to].first_name if to else "everyone"
    word = _tone_word(tone)
    if move.kind == MoveKind.GREET:
        if any(o not in speaker.relationships for o in plan.present if o != speaker.id):
            return f"Hello, I'm {speaker.first_name}."
        return rng.choice([f"Hi {to_name}.", "Good to see you.", "Hello again."])
    if move.kind == MoveKind.SHARE:
        belief = speaker.beliefs.get(move.ref or "")
        value = belief.value if belief else "?"
        fact = sim.describe_belief(move.ref or "", value).removeprefix("that ")
        return rng.choice([f"I heard {fact}.", f"Did you know {fact}?", f"Word is {fact}."])
    if move.kind == MoveKind.OPINION:
        name = sim.name_of(move.ref or "")
        rel = speaker.relationships.get(move.ref or "")
        if rel is not None and rel.affinity > 0:
            return rng.choice([f"{name} is a good person.", f"I like {name}."])
        return rng.choice([f"I don't trust {name}.", f"{name} is trouble."])
    if move.kind == MoveKind.ASK_FOOD:
        return f"{to_name}, I haven't eaten. Could you spare some food?"
    if move.kind == MoveKind.OFFER_FOOD:
        return f"Here, {to_name}, take some of my food."
    if move.kind == MoveKind.PROPOSE and convo is not None:
        return convo.offers[move.ref or ""].line
    if move.kind == MoveKind.ACCEPT:
        return rng.choice(["Deal.", "All right, it's a deal.", "Agreed."])
    if move.kind == MoveKind.DECLINE:
        if word in (Tone.COLD, Tone.HOSTILE):
            return rng.choice(["No.", "Not a chance."])
        return rng.choice(["No, thanks.", "I'd rather not.", "Sorry, I can't do that."])
    if move.kind == MoveKind.WORD:
        belief = speaker.beliefs.get(move.ref or "")
        subject = sim.name_of((move.ref or "")[len(agreements.WORD_PREFIX) :])
        heard = belief is not None and belief.source == KnowledgeSource.HEARSAY
        if belief is not None and belief.value == "broke":
            if heard:
                return f"I heard {subject} doesn't keep their word."
            return rng.choice([f"{subject} broke a promise to me.", f"Don't trust {subject}."])
        if heard:
            return f"I heard {subject} keeps their word."
        return f"{subject} kept their word with me."
    if move.kind == MoveKind.ADVISE:
        insight = speaker.insights.get(move.ref or "")
        return advice.in_a_line(insight, rng.randrange(2)) if insight else "..."
    if move.kind == MoveKind.ACCUSE:
        what = accusations.in_words(sim, speaker, move.ref or "")
        first_hand = accusations.saw_it(speaker, move.ref or "")
        return f"I saw it myself: {what}." if first_hand else f"They say {what}."
    if move.kind == MoveKind.LEAVE:
        return "I'm done here." if word == Tone.HOSTILE else "I should get going."
    # CHAT
    if to is not None and plan.asked_by.get(to) == speaker.id:
        return "Sorry, I can't spare any."
    lines = {
        Tone.WARM: [
            "It's good to talk to you.",
            "What a day. How are you keeping?",
            "I'm glad we ran into each other.",
        ],
        Tone.NEUTRAL: ["Busy day.", "How are things?", "Not much new with me."],
        Tone.COLD: ["I don't have long.", "Hm. If you say so.", "Let's keep this short."],
        Tone.HOSTILE: ["You again?", "I've had enough of you.", "Mind your own business."],
    }
    return rng.choice(lines[word])


def _model_turn(
    sim: Simulation,
    convo: Conversation,
    plan: _Plan,
    speaker: Citizen,
    moves: list[Move],
    speech: SpeechRound,
) -> tuple[Move, str | None, float, str] | None:
    """Ask the provider for this line. None means fall back to the rules."""
    others = [o for o in plan.present if o != speaker.id]
    participants = []
    for o in others:
        rel = speaker.relationships.get(o)
        participants.append(
            Participant(
                name=sim.name_of(o),
                relationship=rel.label if rel else "stranger",
                affinity=round(rel.affinity, 2) if rel else 0.0,
                trust=round(rel.trust, 2) if rel else 0.5,
            )
        )
    transcript = []
    for t in convo.turns:
        to = f" (to {sim.name_of(t.to_id)})" if t.to_id else ""
        transcript.append(f"{sim.name_of(t.speaker_id)}{to}: {t.text}")
    tags = ["conversation", *others]
    request = SpeechRequest(
        citizen_id=speaker.id,
        tick=sim.clock.tick,
        trigger=f"speech:{convo.id}:{len(convo.turns)}",
        place=sim.locations[convo.location_id].name if convo.location_id else "outdoors",
        context=citizen_context(sim, speaker, tags=tags),
        participants=participants,
        transcript=transcript[-12:],
        turn=len(convo.turns),
        max_turns=max_turns(sim, convo),
        moves=moves,
    )
    if uses_model(sim, speaker):
        request.about = [*words.about(sim, speaker), *(words.bond(sim, speaker, o) for o in others)]
        request.seed = derive_seed(speaker.mind_seed, request.trigger) % 2**31
        request.max_tokens = 2 * sim.cfg.minds.max_answer_tokens
    reserve = max(convo.peak_cost, sim.cognition.reserve_for(request))
    if not convo.money_left or reserve > convo.money_left:
        return None
    try:
        result = speech.speak(request)
    except Exception as exc:  # any provider failure means: use the rules
        cost = reserve if isinstance(exc, TimeoutError) else 0
        convo.money_left -= cost
        convo.calls.append(
            ModelCall(
                request=request, result=exc, valid=False, error=str(exc)[:200], timeout_cost=cost
            )
        )
        return None
    convo.money_left = max(0, convo.money_left - result.cost_micro_usd)
    convo.peak_cost = max(convo.peak_cost, result.cost_micro_usd)
    try:
        response = parse_speech(result.raw_text)
    except ValueError as exc:
        convo.calls.append(
            ModelCall(request=request, result=result, valid=False, error=str(exc)[:200])
        )
        return None
    move = next((m for m in moves if m.id == response.move), None)
    names = {sim.name_of(o): o for o in others}
    error = None
    if move is None:
        error = f"move {response.move!r} was not offered"
    elif response.to != EVERYONE and response.to not in names:
        error = f"{response.to!r} is not in the conversation"
    if error is not None or move is None:
        convo.calls.append(ModelCall(request=request, result=result, valid=False, error=error))
        return None
    convo.calls.append(ModelCall(request=request, result=result, valid=True, error=None))
    if move.kind == MoveKind.OFFER_FOOD:
        to_id: str | None = move.ref
    elif move.kind in (MoveKind.PROPOSE, MoveKind.ACCEPT, MoveKind.DECLINE):
        to_id = _deal_addressee(convo, move)
    elif response.to == EVERYONE:
        to_id = others[0] if len(others) == 1 else None
    else:
        to_id = names[response.to]
    text = sanitize(response.text, 280) or "..."
    return move, to_id, TONE_VALUE[response.tone], text


def max_turns(sim: Simulation, convo: Conversation) -> int:
    cfg = sim.cfg.conversation
    extra = max(0, len(convo.participants) - 2) * cfg.turns_per_extra_member
    return cfg.max_turns + extra


def plan(sim: Simulation, convo: Conversation, speech: SpeechRound | None = None) -> None:
    """Decide every turn. Reads the world; writes only to `convo`.

    `speech` is where lines written by a model come from; without it every line
    comes from the rules.
    """
    rng = random.Random(convo.seed)
    state = _Plan(
        present=list(convo.participants),
        food={p: sim.citizens[p].food for p in convo.participants},
        money={p: sim.citizens[p].balance for p in convo.participants},
    )
    model_left = convo.model_turns
    for _ in range(max_turns(sim, convo)):
        if len(state.present) < 2:
            break
        speaker = _next_speaker(sim, convo, state, rng)
        moves = available_moves(sim, speaker, state, len(convo.turns), convo)
        voiced = None
        may_voice = convo.voices is None or speaker.id in convo.voices
        if speech is not None and model_left > 0 and may_voice:
            model_left -= 1
            voiced = _model_turn(sim, convo, state, speaker, moves, speech)
        if voiced is not None:
            move, to_id, tone, text = voiced
            by_model = True
        else:
            move, to_id, tone = _rule_turn(sim, convo, state, speaker, moves, rng)
            text = _rule_text(sim, speaker, move, to_id, tone, state, rng, convo)
            by_model = False
        # Everyone still in the conversation hears the line, even if it is
        # addressed to one person.
        listeners = [p for p in state.present if p != speaker.id]
        convo.turns.append(
            Turn(
                index=len(convo.turns),
                speaker_id=speaker.id,
                to_id=to_id,
                move=move.kind,
                ref=move.ref,
                tone=tone,
                text=text,
                by_model=by_model,
                listeners=listeners,
            )
        )
        if speaker.id not in state.spoken:
            state.spoken.append(speaker.id)
        said = (MoveKind.SHARE, MoveKind.OPINION, MoveKind.WORD, MoveKind.ACCUSE, MoveKind.ADVISE)
        if move.kind in said and move.ref:
            state.mentioned.append(move.ref)
        if move.kind == MoveKind.PROPOSE and move.ref:
            offer = convo.offers[move.ref]
            state.pending[offer.responder_id] = offer.id
            state.proposals[speaker.id] = state.proposals.get(speaker.id, 0) + 1
            state.dealt_pairs.append(_pair(offer.proposer_id, offer.responder_id))
        elif move.kind in (MoveKind.ACCEPT, MoveKind.DECLINE) and move.ref:
            state.pending.pop(speaker.id, None)
            if move.kind == MoveKind.ACCEPT:
                _plan_deal(state, convo.offers[move.ref])
        if move.kind == MoveKind.ASK_FOOD and to_id is not None:
            state.asked_by[speaker.id] = to_id
            state.asked_already.append(speaker.id)
        elif move.kind == MoveKind.OFFER_FOOD and move.ref is not None:
            state.food[speaker.id] -= 1
            state.food[move.ref] += 1
            state.asked_by.pop(move.ref, None)
            state.pending.pop(speaker.id, None)  # a gift answers a request to sell
        elif move.kind == MoveKind.LEAVE:
            state.present.remove(speaker.id)


def _plan_deal(state: _Plan, offer: Offer) -> None:
    """What an accepted deal hands over at once, in the planning copies."""
    for t in offer.terms:
        if not t.immediate:
            continue
        held = state.money if t.resource == CREDITS else state.food
        if held.get(t.from_id, 0) >= t.quantity:
            held[t.from_id] -= t.quantity
            held[t.to_id] = held.get(t.to_id, 0) + t.quantity


# -- applying (changes the world, in a fixed order) --------------------------------


def apply(sim: Simulation, convo: Conversation) -> None:
    tick = sim.clock.tick
    for call in convo.calls:
        sim.cognition.record_speech(
            call.request, call.result, call.valid, call.error, call.timeout_cost
        )
        who = sim.citizens[call.request.citizen_id]
        tracking.spoke(sim, who, call.request)
        who.model_calls += not isinstance(call.result, NotAskedError)  # True counts as 1
        who.model_fallbacks += not call.valid
    names = {p: sim.name_of(p) for p in convo.participants}
    for t in convo.turns:
        to = f" to {names[t.to_id]}" if t.to_id else ""
        sim.emit(
            EventType.UTTERANCE,
            f'{names[t.speaker_id]}{to}: "{t.text}"',
            [t.speaker_id, *([t.to_id] if t.to_id else [])],
            convo.location_id,
            data={
                "conversation": convo.id,
                "turn": t.index,
                "move": t.move.value,
                "tone": _tone_word(t.tone).value,
                "by_model": t.by_model,
            },
            # Small talk is hidden from the feed by default (below 0.2); lines
            # that carry information, requests or a model's words are shown.
            importance=(
                0.35
                if t.move not in (MoveKind.CHAT, MoveKind.GREET, MoveKind.LEAVE)
                else 0.3
                if t.by_model
                else 0.15
            ),
        )
        speaker = sim.citizens[t.speaker_id]
        if t.move == MoveKind.SHARE and t.ref:
            for listener in t.listeners:
                share_fact(sim, speaker, sim.citizens[listener], t.ref)
        elif t.move == MoveKind.OPINION and t.ref:
            for listener in t.listeners:
                share_opinion(sim, speaker, sim.citizens[listener], t.ref)
        elif t.move == MoveKind.OFFER_FOOD and t.ref:
            give_food(sim, speaker, sim.citizens[t.ref])
        elif t.move == MoveKind.WORD and t.ref:
            for listener in t.listeners:
                agreements.share_word(sim, speaker, sim.citizens[listener], t.ref)
        elif t.move == MoveKind.ACCUSE and t.ref:
            accusations.tell(sim, speaker, [sim.citizens[cid] for cid in t.listeners], t.ref)
        elif t.move == MoveKind.ADVISE and t.ref:
            advice.gave(sim)
            for listener in t.listeners:
                advice.take(sim, speaker, sim.citizens[listener], t.ref)
        elif t.move == MoveKind.ACCEPT and t.ref:
            form_offer(sim, convo, convo.offers[t.ref])
        elif t.move == MoveKind.DECLINE and t.ref:
            decline_offer(sim, convo, convo.offers[t.ref])
    _settle(sim, convo, tick)


def pair_tone(convo: Conversation, me: str, other: str) -> float | None:
    """Mean tone of the lines between two participants, or None if none."""
    tones = [
        t.tone
        for t in convo.turns
        if (t.speaker_id == other and me in t.listeners and t.to_id in (me, None))
        or (t.speaker_id == me and other in t.listeners and t.to_id in (other, None))
    ]
    return sum(tones) / len(tones) if tones else None


def _settle(sim: Simulation, convo: Conversation, tick: int) -> None:
    """Relationships, needs, mood, memories and the summary event."""
    relief = sim.cfg.social.conversation_social_relief
    people = [sim.citizens[p] for p in convo.participants]
    overall = sum(t.tone for t in convo.turns) / len(convo.turns) if convo.turns else 0.0
    first_meetings: list[tuple[str, str]] = []
    for i, a in enumerate(people):
        for b in people[i + 1 :]:
            ra, rb = a.relationships.get(b.id), b.relationships.get(a.id)
            if (ra is None or ra.familiarity == 0.0) and (rb is None or rb.familiarity == 0.0):
                first_meetings.append((a.id, b.id))

    # Each person builds about as much tie as in a one-to-one talk, spread
    # over everyone present.
    group_weight = 1.0 / (len(people) - 1)
    noise = sim.rng.social
    for me in people:
        heard = [
            q for o in people if o.id != me.id if (q := pair_tone(convo, me.id, o.id)) is not None
        ]
        mine = sum(heard) / len(heard) if heard else overall
        took_part = any(t.speaker_id == me.id or t.to_id == me.id for t in convo.turns)
        me.needs.social = max(
            0.0,
            me.needs.social - relief * (0.6 + 0.4 * max(mine, 0.0)) * (1.0 if took_part else 0.7),
        )
        me.emotion.valence = max(-1.0, min(1.0, me.emotion.valence + 0.08 * mine))
        experience.company(me, [o.id for o in people if o.id != me.id], mine)
        me.talked_tick = tick
        me.last_conversation_tick = tick
        me.activity = Activity.WORKING if convo.at_work else Activity.TALKING
        for other in people:
            if other.id == me.id:
                continue
            q = pair_tone(convo, me.id, other.id)
            # Ties form more slowly in a crowd, and more slowly still with
            # someone you never spoke to directly.
            weight = (1.0 if q is not None else 0.4) * group_weight
            # How the exchange *felt* to me, beyond the average tone of the lines.
            q = (overall if q is None else q) + noise.gauss(0.0, 0.18)
            q = max(-1.0, min(1.0, q))
            rel = me.relationship(other.id)
            rel.familiarity = min(1.0, rel.familiarity + 0.08 * weight * (1.0 - rel.familiarity))
            agree = me.personality.agreeableness
            rel.affinity = max(
                -1.0, min(1.0, rel.affinity + 0.12 * weight * q * (0.5 + 0.5 * agree))
            )
            rel.trust = max(
                0.0, min(1.0, rel.trust + 0.04 * weight * q * (0.5 + me.personality.empathy))
            )
            rel.interactions += 1
            rel.last_interaction_tick = tick
            if other.location_id is not None:
                believe(
                    me,
                    f"whereabouts:{other.id}",
                    other.location_id,
                    KnowledgeSource.OBSERVATION,
                    tick,
                )

    tone = (
        "a friendly chat"
        if overall > 0.25
        else "a polite talk"
        if overall > -0.2
        else "an argument"
    )
    names = [p.name for p in people]
    for a_id, b_id in first_meetings:
        sim.emit(
            EventType.INTRODUCED,
            f"{sim.name_of(a_id)} and {sim.name_of(b_id)} met for the first time.",
            [a_id, b_id],
            convo.location_id,
            data={"conversation": convo.id},
            importance=0.45,
        )
    who = (
        names[0] + " and " + names[1]
        if len(names) == 2
        else ", ".join(names[:-1]) + " and " + names[-1]
    )
    ev = sim.emit(
        EventType.CONVERSATION,
        f"{who} had {tone} ({len(convo.turns)} lines).",
        [p.id for p in people],
        convo.location_id,
        data={
            "conversation": convo.id,
            "quality": round(overall, 3),
            "turns": len(convo.turns),
            "size": len(people),
            "by_model": sum(1 for t in convo.turns if t.by_model),
        },
        importance=0.25 if overall > -0.2 and len(people) == 2 else 0.45,
    )
    met = {x for pair in first_meetings for x in pair}
    for me in people:
        others = [o for o in people if o.id != me.id]
        other_names = (
            " and ".join(o.name for o in others) if len(others) < 3 else f"{len(others)} people"
        )
        line = _notable_line(convo, me.id)
        quote = f' {sim.name_of(line.speaker_id)} said: "{line.text[:120]}"' if line else ""
        pair_q = pair_tone(convo, me.id, others[0].id) if len(others) == 1 else overall
        q = overall if pair_q is None else pair_q
        remember(
            me,
            tick,
            MemoryKind.CONVERSATION,
            f"Talked with {other_names} ({_tone_word(q).value}).{quote}",
            min(1.0, 0.2 + 0.4 * abs(q) + (0.2 if me.id in met else 0.0) + 0.1 * (len(people) > 2)),
            q * 0.6,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[o.id for o in others],
            tags=["conversation", *[o.id for o in others]],
            capacity=sim.cfg.memory.capacity,
        )


def _notable_line(convo: Conversation, me: str) -> Turn | None:
    rank = {
        MoveKind.OFFER_FOOD: 5,
        MoveKind.ACCEPT: 5,
        MoveKind.PROPOSE: 4,
        MoveKind.ASK_FOOD: 4,
        MoveKind.WORD: 3,
        MoveKind.ACCUSE: 4,
        MoveKind.ADVISE: 3,
        MoveKind.SHARE: 3,
        MoveKind.OPINION: 3,
        MoveKind.CHAT: 1,
    }
    heard = [t for t in convo.turns if t.speaker_id != me and me in t.listeners and t.move in rank]
    if not heard:
        return None
    return max(heard, key=lambda t: (rank[t.move] + abs(t.tone), -t.index))


# -- move effects ------------------------------------------------------------------


def share_fact(sim: Simulation, speaker: Citizen, listener: Citizen, key: str) -> None:
    fact = speaker.beliefs.get(key)
    if fact is None:
        return
    rng = sim.rng.social
    tick = sim.clock.tick
    trust = listener.relationship(speaker.id).trust
    before = listener.beliefs.get(key)
    value = fact.value
    distorted = False
    if isinstance(value, int) and not isinstance(value, bool) and value > 2:
        chance = sim.cfg.social.gossip_distortion * (1.0 - listener.personality.conscientiousness)
        if rng.random() < chance:
            value = max(0, round(value * rng.uniform(0.85, 1.15)))
            distorted = value != fact.value
    changed = believe(
        listener,
        fact.key,
        value,
        KnowledgeSource.HEARSAY,
        tick,
        confidence=fact.confidence * 0.85 * (0.5 + 0.5 * trust),
        source_citizen_id=speaker.id,
        origin_tick=fact.origin_tick,
        hops=fact.hops + 1,
        planted=fact.planted,
    )
    if fact.planted is not None:
        tracking.told(sim, fact.planted, speaker, listener, value, fact.value, before)
    if changed:
        sim.emit(
            EventType.GOSSIP,
            f"{speaker.name} told {listener.name} {sim.describe_belief(fact.key, value)}.",
            [speaker.id, listener.id],
            speaker.location_id,
            data={
                "kind": "fact",
                "key": fact.key,
                "value": value if not isinstance(value, float) else round(value, 2),
                "hops": fact.hops + 1,
                "distorted": distorted,
            },
            importance=0.3,
        )


def share_opinion(sim: Simulation, speaker: Citizen, listener: Citizen, about_id: str) -> None:
    about = speaker.relationships.get(about_id)
    if about is None or about_id == listener.id:
        return
    tick = sim.clock.tick
    trust = listener.relationship(speaker.id).trust
    listener_rel = listener.relationship(about_id)
    shift = 0.1 * about.affinity * trust
    was = listener_rel.affinity
    listener_rel.affinity = max(-1.0, min(1.0, was + shift))
    plant = tracking.opinion_behind(sim, speaker, about_id)
    if plant is not None:
        tracking.opinion_told(sim, plant, speaker, listener, listener_rel.affinity - was)
    third = sim.name_of(about_id)
    view = "well" if about.affinity > 0 else "badly"
    ev = sim.emit(
        EventType.GOSSIP,
        f"{speaker.name} spoke {view} of {third} to {listener.name}.",
        [speaker.id, listener.id, about_id],
        speaker.location_id,
        data={"kind": "opinion", "about": about_id, "shift": round(shift, 3)},
        importance=0.3,
    )
    remember(
        listener,
        tick,
        MemoryKind.SOCIAL,
        f"{speaker.name} spoke {view} of {third}.",
        0.3,
        0.1 * about.affinity,
        KnowledgeSource.HEARSAY,
        event_seq=ev.seq,
        others=[speaker.id, about_id],
        tags=["gossip", about_id],
        source_citizen_id=speaker.id,
        confidence=trust,
        capacity=sim.cfg.memory.capacity,
    )


def give_food(sim: Simulation, giver: Citizen, receiver: Citizen) -> None:
    """Validated against the real inventory: words alone cannot move food."""
    if giver.food < 1 or not receiver.alive:
        return
    sim.ledger.move_resource(giver.id, receiver.id, FOOD, 1, "gift")
    tick = sim.clock.tick
    receiver_rel = receiver.relationship(giver.id)
    receiver_rel.affinity = min(1.0, receiver_rel.affinity + 0.15)
    receiver_rel.trust = min(1.0, receiver_rel.trust + 0.1)
    giver.needs.purpose = min(100.0, giver.needs.purpose + 3.0)
    ev = sim.emit(
        EventType.FOOD_SHARED,
        f"{giver.name} gave {receiver.name} some food.",
        [giver.id, receiver.id],
        giver.location_id,
        data={"quantity": 1},
        importance=0.6,
    )
    remember(
        receiver,
        tick,
        MemoryKind.SOCIAL,
        f"{giver.name} gave me food when I was hungry.",
        0.7,
        0.7,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        others=[giver.id],
        tags=["food", "kindness", giver.id],
        capacity=sim.cfg.memory.capacity,
    )
    remember(
        giver,
        tick,
        MemoryKind.ACHIEVEMENT,
        f"I shared food with {receiver.name}.",
        0.45,
        0.4,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        others=[receiver.id],
        tags=["food", "kindness", receiver.id],
        capacity=sim.cfg.memory.capacity,
    )


def form_offer(sim: Simulation, convo: Conversation, offer: Offer) -> None:
    """An accepted offer becomes an agreement (or fails if a party cannot pay)."""
    description = offer.summary
    terms = [t.model_copy(deep=True) for t in offer.terms]
    agreements.make_agreement(
        sim,
        offer.kind,
        offer.proposer_id,
        terms,
        description,
        conversation_id=convo.id,
        location_id=convo.location_id,
    )


def decline_offer(sim: Simulation, convo: Conversation, offer: Offer) -> None:
    sim.state.agreements.stats.declined += 1
    proposer = sim.citizens[offer.proposer_id]
    rel = proposer.relationship(offer.responder_id)
    rel.affinity = max(-1.0, rel.affinity - 0.01)
    sim.emit(
        EventType.DEAL_DECLINED,
        f"{sim.name_of(offer.responder_id)} turned down {proposer.name}'s offer: {offer.summary}.",
        [offer.responder_id, offer.proposer_id],
        convo.location_id,
        data={"kind": offer.kind.value, "conversation": convo.id},
        importance=0.2,
    )


# -- the tick's conversations --------------------------------------------------------


def run_all(sim: Simulation, convos: list[Conversation]) -> None:
    """Recruit, plan (model-voiced ones in parallel) and apply in order."""
    if not convos:
        return
    cfg = sim.cfg.conversation
    service = sim.cognition
    can_voice = sim.cfg.cognition.enabled and service.speaks()
    allotted = 0
    # In a town with model minds the model speaks for them and nobody else.
    only_minds = in_use(sim)
    for convo in convos:
        recruit(sim, convo)
        convo.seed = sim.rng.social.getrandbits(64)
        # Minors' conversations are never voiced by a model (minors stay below Tier 3).
        adults_only = all(sim.citizens[p].is_adult for p in convo.participants)
        if only_minds:
            here = [p for p in convo.participants if uses_model(sim, sim.citizens[p])]
            convo.voices = here if adults_only else []
            voiced_draw = can_voice and bool(convo.voices)
        else:
            voiced_draw = can_voice and sim.rng.social.random() < cfg.model_share
        if voiced_draw and adults_only:
            room = service.speech_room(cfg.model_turns_per_day, allotted)
            convo.model_turns = min(max_turns(sim, convo), room)
            allotted += convo.model_turns
    voiced = [c for c in convos if c.model_turns > 0]
    for convo in convos:
        if convo.model_turns == 0:
            plan(sim, convo)
    # Each worker plans against its own share. Completion order cannot affect spending.
    for convo in voiced:
        convo.money_left = service.remaining_money() // len(voiced)
    if voiced:
        # All of them share one deadline, so together they add at most one
        # timeout to the tick. Lines it leaves out are said by the rules.
        # Where the town does not wait for model minds, talk gets less time, and
        # none while decisions are still waiting for the model.
        minds = sim.cfg.minds
        hurried = only_minds and not minds.wait
        with service.speech_round(
            minds.dialogue_seconds if hurried else None,
            queue_full=hurried and sim.minds.behind(),
        ) as speech:
            if len(voiced) > 1 and sim.cfg.cognition.max_concurrency > 1:
                with ThreadPoolExecutor(max_workers=sim.cfg.cognition.max_concurrency) as pool:
                    list(pool.map(lambda c: plan(sim, c, speech), voiced))
            else:
                for convo in voiced:
                    plan(sim, convo, speech)
    for convo in convos:
        said = [t for t in convo.turns if convo.voices and t.speaker_id in convo.voices]
        sim.state.minds.lines += len(said)
        sim.state.minds.lines_by_model += sum(1 for t in said if t.by_model)
        apply(sim, convo)
