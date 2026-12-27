# Republic — Decision engine

How a citizen decides what to do. Code: `agents/routine.py` (Tier 1),
`agents/utility.py` (Tier 2), `cognition/` (Tier 3), `simulation/engine.py`
(`_propose`, `_validate`, `_apply`).

## 1. Intentions and actions

A citizen holds an **intention** across ticks ("buy food at the grocery",
"work my shift", "socialise in the park"). Each tick the intention is turned
into one **action**: move one tick towards the place, or, once there, the
terminal action (eat, buy, work, talk...). Intentions end when completed,
expired, or interrupted by a routine rule. Only then does the citizen decide
again, so decisions are a few per citizen per day, not one per tick.

## 2. Tier 1: routines (no randomness, no model)

Every tick, before any new decision (`pre_decision`):

1. **Sleeping** citizens stay asleep until they wake: daytime with energy ≥ 80,
   or 09:00–20:00 with energy ≥ 50, or a shift within 90 minutes and energy ≥ 60,
   or hunger ≥ 90 and energy ≥ 40.
2. **Exhaustion** (energy ≤ 6): fall asleep on the spot.
3. **Urgent hunger** (≥ 65) with food in hand: eat now.
4. **Completion**: the intention expired; a work shift ended (or the job was
   lost); leisure at nightfall; walking home to sleep after daybreak with
   energy > 50.
5. **Re-evaluation**: every hour while an employed citizen's shift is near or
   on and they are doing something else; every hour for hungry citizens with no
   food who are doing something leisurely.

Travel, sleeping, working through a shift and waiting for the shop to open are
all Tier 1 continuations of an intention.

## 3. Tier 2: utility scoring

`score_candidates` builds the list of intentions available **right now**, given
the citizen's beliefs, job, food, money, the time and the map. Unreachable
places are excluded. Each candidate's utility is a sum of named factors, all
recorded:

| Intention | Main factors |
|-----------|--------------|
| Sleep (home) | fatigue `1.7 (1−e)^1.5`, night `0.9`, evening `0.35`, routine `0.3 × conscientiousness` at night; only at night or when energy < 45 |
| Eat (own food) | hunger `2.1 h^1.3`, restraint `−0.25 × conscientiousness` |
| Buy food | shortage `0.9 × (1 − food/6)`, hunger `0.8 h × shortage + 2.2 h² if no food`, planning, affordability (`−2` if they believe they cannot afford it), believed out of stock, shop hours, found closed recently, closing before arrival |
| Work shift | duty `0.5 + 1.1 × conscientiousness`, loyalty, money need, purpose, fatigue `−0.9 (1−e)²`, hunger `−0.9 h²`, unpaid wages |
| Quit job | grievance from unpaid wages, minus loyalty and risk aversion |
| Seek job | ambition, money need, purpose, confidence in the opening belief, wage; skipped if the believed wage is below the citizen's reservation wage (greed-dependent) |
| Read notice board | job search (more when job beliefs are stale), curiosity |
| Socialise (park, square) | loneliness `1.4 s^1.2 (0.5 + extraversion)`, evening, crowd size |
| Visit a friend | loneliness, affinity, family; needs a fresh belief about where the friend is |
| Forage (wilds) | hunger (+`1.6 h²` with no food), money need, temperament, effort `−0.75`, food already held, believed scarcity; at night only when desperate |
| Rest (home), wander (park) | tiredness, introversion; curiosity, openness |

All candidates with a destination pay a travel cost
`−0.05 × travel ticks × (1.2 − 0.4 × patience)`. Continuing the current
intention gets a small momentum bonus.

Money need = `1 − balance / (7 × believed daily food cost)`, clipped to 0..1.
Prices come from the citizen's beliefs, not from the world.

### Selection: bounded rationality

The choice is sampled from a softmax over utilities:

```
p_i = exp((U_i − U_max) / τ) / Σ_j exp((U_j − U_max) / τ)
τ = 0.10 + 0.22 × (1 − conscientiousness) + 0.08 × neuroticism
```

Conscientious, calm citizens nearly always take their best option; others
sometimes do something else. The draw comes from the `decisions` RNG stream.

Every decision is stored on the citizen (the last 25): tick, tier, trigger, the
top six candidates with utility, probability and factor breakdown, and the
three factors that weighed most on the choice. The UI shows these.

## 4. Tier 3: cognition

Tier 3 is reserved for significant, unusual situations
(`cognition/triggers.py`):

| Trigger | Condition |
|---------|-----------|
| `destitute` | no food, cannot afford the believed price, hunger ≥ 55 |
| `long_unemployed` | unemployed 2+ days, between 07:00 and 12:00 |
| `unpaid_wages` | employed and unpaid for 8+ ticks |

Each trigger fires at most once per citizen per day, within a per-agent daily
budget (default 2) and a global daily budget (default 200). Over budget, the
citizen falls back to Tier 2.

The request (`CognitionRequest`) holds only what the citizen may know: their
own needs, money, food, mood, personality, goals, up to ten beliefs with their
source and age, the five most relevant memories, and up to six people they know
with relationship labels. It never includes other citizens' private state or
the true world state.

The provider must answer JSON `{"action_id": "...", "rationale": "..."}`
choosing one of up to eight **allowed actions** the engine listed (the top
Tier 2 candidates). The engine:

1. parses and validates the JSON against the schema,
2. rejects any `action_id` it did not offer,
3. turns the chosen candidate into an intention, which is then validated again
   tick by tick like any other.

A provider cannot create money, invent resources, change relationships or
declare success: it can only pick from options the engine already considers
legal. Rationale text is untrusted: control characters are stripped, it is
truncated to 300 characters, and it is stored for display only. Any failure
(bad JSON, unknown action, exception, timeout) is recorded and the citizen
falls back to Tier 2.

### Providers

- `MockCognitionProvider` (default): deterministic rules over the request,
  personality-sensitive (for example, a destitute agreeable citizen with a
  trusted friend goes to ask them for help; an ambitious one looks for work).
- `ReplayCognitionProvider`: replays recorded responses so a finished run can
  be re-run exactly without calling a model.
- A LiteLLM provider (OpenAI-compatible, Ollama, others) is the first roadmap
  item. It only needs to implement `decide(request) -> ProviderResult`.

`CognitionService` enforces budgets, concurrency (thread pool, results always
returned in request order), timeouts, validation, token and cost accounting,
and records every call (`CognitionRecord`) to the snapshot and the database.
The simulation works with cognition disabled (`cognition.enabled = false`).

## 5. Validation and conflict resolution

Every action, whatever its tier or origin (including actions injected by tests),
is validated against the authoritative state before it is applied: the citizen
must be at the right place, employed there, within shift hours, have the food,
target someone awake and close enough, and so on. Invalid actions are rejected
with a recorded reason and no state change.

Simultaneous decisions use start-of-tick information. Conflicts are resolved
in a per-tick random priority order (see `ARCHITECTURE.md` §4): grocery stock,
job openings, conversation partners, wild food and wage payments from a short
business all go to claimants in that order, each claim validated against the
state left by earlier ones.

## 6. Memory

Memories (`memory/models.py`) carry: id, owner, tick, event reference,
description, importance, emotional significance, confidence, source (observed,
experienced, hearsay, notice board, innate), the citizen who told them,
associated citizens, tags and an optional embedding (unused for now).

- **Formation**: notable experiences only (meeting people, conversations,
  being hired or fired, unpaid wages, not affording food, finding an empty shop,
  price changes, kindness received or given, deaths of people they knew).
- **Retrieval** score:
  `0.35 recency + 0.30 importance + 0.20 |emotion| + 0.25 relevance + 0.15 relationship`,
  scaled by `0.5 + 0.5 × confidence`. Recency halves every two days; relevance
  is tag overlap with the query.
- **Forgetting**: daily, confidence falls by `0.04 × (1 − importance)`.
  Memories whose retention (confidence × weighted importance, emotion and
  recency) drops below 0.12 are forgotten; above 80 memories, the least retained
  go first. Life events are never forgotten by decay.
- **Beliefs** are separate from memories: one current value per key with
  source, provenance and confidence. Observation overwrites; hearsay and notice
  board entries never override fresher knowledge.

Embeddings will be added only when a retrieval need justifies them (for
example, free-text conversations with an LLM).
