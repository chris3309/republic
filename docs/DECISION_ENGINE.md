# Republic — Decision engine

How a citizen decides what to do. Code: `agents/routine.py` (Tier 1),
`agents/utility.py` (Tier 2), `cognition/` (Tier 3), `minds/` (citizens whose
bigger decisions a model makes, §7), `simulation/engine.py` (`_propose`,
`_validate`, `_apply`).

## 1. Intentions and actions

A citizen holds an **intention** across ticks ("buy food at the grocery",
"work my shift", "socialise in the park"). Each tick the intention is turned
into one **action**: move one tick towards the place, or, once there, the
terminal action (eat, buy, work, talk...). Intentions end when completed,
expired, or interrupted by a routine rule. Only then does the citizen decide
again, so decisions are a few per citizen per day, not one per tick.

### Inputs to a decision

The engine passes a small `RoutineObservation` to `pre_decision`.
The routine returns a proposed change or leaves the intention alone.
When a new choice is needed, `score_candidates` and `check_trigger` share
a read-only `CitizenObservation`. It contains personal needs, traits,
commitments, household responsibilities, known locations and estimates from
beliefs. Travel times are computed for those destinations before scoring.

A missing food price or wage uses the configured starting estimate
(`initial_retail_food_price` or `initial_wage_per_tick`). An unknown vacancy
creates no job option. A recent report can be wrong. Even an unaffordable
shop can be considered, and a trip can fail on arrival.

## 2. Tier 1: routines (no randomness, no model)

Every tick, before any new decision (`pre_decision`):

1. **Sleeping** citizens stay asleep until they wake: daytime with energy ≥ 80,
   or 09:00–20:00 with energy ≥ 50, or a shift within 90 minutes and energy ≥ 60,
   or hunger ≥ 90 and energy ≥ 40.
2. **Exhaustion** (energy ≤ 6): fall asleep on the spot.
3. **Urgent hunger** (≥ 65) with food in hand: eat now.
   **Infants** (see SIMULATION_RULES.md §8) never reach Tier 2: they eat food
   they hold when urgently hungry, otherwise go home and sleep (at night or
   with energy < 60) or rest there. Their meals come from carers.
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
| Eat (own food) | hunger `2.1 h^1.3`, restraint `−0.25 × conscientiousness`, children first `−0.35 (0.5 + empathy)` when a parent holds no more food than they have dependent children |
| Buy food (one per known shop) | shortage `0.9 × (1 − food/target)` with target `6 + 3 × dependent children`, quantity `2 + 4 × conscientiousness + 2 × dependent children`, hunger `0.8 h × shortage + 2.2 h² if no food`, planning, affordability (`−2` if they believe they cannot afford it), believed out of stock, shop hours, found closed recently, closing before arrival; with several known shops, price `−1.2 × (price ÷ cheapest − 1)` |
| Work shift | duty `0.5 + 1.1 × conscientiousness`, loyalty, money need, purpose, fatigue `−0.9 (1−e)²`, hunger `−0.9 h²`, unpaid wages |
| Quit job | grievance from unpaid wages, minus loyalty and risk aversion |
| Seek job | ambition, money need, purpose, confidence in the opening belief, wage; skipped if the believed wage is below the citizen's reservation wage (greed-dependent) |
| Read notice board | job search (more when job beliefs are stale), curiosity, house hunting (`+0.6` when the citizen decided today to look for a place and knows of nothing they could take, `+0.25` otherwise) |
| Socialise (park, square) | loneliness `1.4 s^1.2 (0.5 + extraversion)`, evening, `0.04` per other citizen here (up to six), zero for a distant venue |
| Visit a friend | loneliness, affinity, family; needs a fresh belief about where the friend is |
| Forage (wilds) | hunger (+`1.6 h²` with no food), money need, temperament, effort `−0.75`, food already held, believed scarcity; at night only when desperate |
| Keep an appointment | only near and during an agreement's window (SIMULATION_RULES.md §12). Debtors who meant it: promise `0.7 + 0.8 × honesty + 0.2 × loyalty`, reputation `0.25 × status desire` (0 if reputation-immune), window open `0.3`, company `0.3 × affinity` (meetings), missing goods `−0.9`. Beneficiaries collecting a delivery: expected `0.3 + 0.6 × trust`, value `0.4 × min(1, worth / 2 portions)`, window open `0.3`. Insincere debtors get no candidate. At the place they talk to the other party if present, otherwise wait |
| Found a business (site) | only with today's plan (below): plan `1.3`, ambition `0.3`, hunger `−0.9 h²`, fatigue `−0.6 (1−e)²`, own shift `−1.0` |
| Steal (from a shop, a home, a person) | only where people can (SIMULATION_RULES.md §18); see below |
| Patrol | town guards on duty: duty `0.6 + 1.0 × conscientiousness`, money need `0.6`, fatigue `−0.9 (1−e)²`, hunger `−0.9 h²` |
| Rest (home), wander (park) | tiredness, introversion, children `0.12 × min(children, 3) × (0.5 + empathy)` by day for parents; curiosity, openness |

**Minors** (under the adult age) get no work, quit, job-search or shopping
candidates, and children under the adolescent age cannot forage. The engine
also rejects those actions from minors ("too young"), and minors never
escalate to Tier 3.

A sincere debtor short of promised food also gets `promised_food`
`0.5 × (0.5 + honesty)` on foraging and `0.4 × (0.5 + honesty)` on buying
food, and one short of promised credits gets `debt` `0.3 × (0.5 + honesty)`
on working.

**Stealing** (`agents/crime_choices.py`) is weighed for the shops they believe to
be open and stocked, the two people within reach and the two homes of
acquaintances they like least (not where they believe somebody is in). Gain is `1 − exp(−worth / 4 meals)`; nobody can see
how much money someone carries, so they reckon with the usual.

| Factor | Weight |
|---|---|
| hunger | `1.8 h²` for food when they have none, else `0.2 h²` |
| money need, greed | `0.7 × money need × gain`, `0.8 × greed × gain` |
| honesty | `−1.5 × honesty` |
| empathy | `−0.7 × empathy × harm` (harm: 1 for a person, 0.6 for an owned shop, 0.35 for a founding shop) |
| affinity | `−0.6 × affinity` with the victim or the shop's owner |
| watched | `−0.8 × w × (1.2 − 0.6 × risk tolerance)`; `w` is the chance that someone around looks up (0.6 for a shop and 0.3 for a home they are not at yet) |
| guard | `−0.6` when they see one |
| punishment | `−1.6 × caught × hurts × (1.4 − 0.8 × risk tolerance)`; `hurts` is `1 − exp(−fine / 7 meals)`, plus more for jail and death (SIMULATION_RULES.md §18) |
| effort | `−0.2`, and `crime.baseline` (0) |

The punishment is the one they **believe** in: the fine, jail or death they heard the
law sets (0 if they know of none, also when there is one), and a chance of being caught
of 0.15, plus 0.12 for each case they heard was punished and 0.15 if they know of guards, at
most 0.8. If they believe the hungry are let off and are that hungry, it is 0.

**Goals** a citizen holds (SIMULATION_RULES.md §13) add one factor each,
named `goal_<kind>`, to the options that serve them
(`agents/goal_choices.py`). They never add or remove an option:

| Goal | Weight on |
|------|-----------|
| find work | seek job `0.4`, read board `0.25` |
| secure food | buy food `0.3`, forage `0.3` |
| make friends | socialise `0.3`, visit `0.35` |
| build savings | work `0.3`, seek job `0.25` |
| own a home | work `0.2`, seek job `0.2`, read board `0.2` |
| start a business | found a business `0.4`, work `0.2`, seek job `0.1` |

The factor is `weight × commitment × influence × focus`. Focus is
`min(1, energy / 40, (100 − hunger) / 50)`: hungry and exhausted people think
less about their goals. Hunger does not distract from securing food. Goals
pull towards the notice board only until the citizen has read that day's
notices. With the same options and the same random draw, goals change about
one Tier 2 decision in five (40 citizens, 10 days, seeds 2 and 7; measured
without plans).

**Plans** (SIMULATION_RULES.md §14) decide when a goal pulls. While a step is
due, its option gets a second factor, `plan_<goal>`:
`0.8 × commitment × (0.5 + conscientiousness) × focus`, scaled by both
`influence` settings. For a step about one business or place, only that option
gets it. Every other option keeps half of the goal's own factor
(`off_plan_pull`). Approaches and steps are worked out in `agents/planning.py`.

**Experience** (SIMULATION_RULES.md §15) adds one factor, `experience`, of
`0.4 × value × confidence × influence` to buying food, asking for work,
socialising, visiting, foraging and reading the notice board, for the shop,
employer, place or person the insight is about (`agents/insight_choices.py`).
Without experience of their own with it, half of a general insight counts. It
never adds or removes an option. With advice on (SIMULATION_RULES.md §22), an
insight can rest partly or wholly on what others told them; it weighs the same
way, but hearsay can bring it to a confidence of 0.5 at most. The same section
adds two kinds of insight outside Tier 2: what they learned about someone's word
scales what that person promises them later in a deal on credit
(`× (1 + 0.4 × leaning)`), and what they learned about the council adds a factor
`experience` (`0.4 × leaning`) to the daily civic view.

**Illness** (SIMULATION_RULES.md §20) adds one factor, `ill`, for those who have it
(`agents/illness_choices.py`): `+0.5 × severity` on sleep and rest, `−0.6 × severity`
on work and `−0.4 × severity` on everything else except eating and buying food. It
never adds or removes an option.

**Planted beliefs** (SIMULATION_RULES.md §19) have no factor of their own: they are
beliefs like any other. To say which decisions one had a part in, the factors are
worked out again without it and compared (`rumours/tracking.py`). This is done only in
towns where an experiment planted one.

All candidates with a destination pay a travel cost
`−0.05 × travel ticks × (1.2 − 0.4 × patience)`. A continuing intention
bypasses scoring until the routine ends or interrupts it.

Money need = `1 − balance / (7 × believed daily food cost)`, clipped to 0..1.
The daily food cost counts 3 meals for the citizen and 2 for each of their
dependent children.

### Family planning

Once a day each partnered adult in a fertile couple decides whether they
want a child now: `P(yes) = sigmoid(Σ factors / 0.25)` with factors baseline
`−0.2`, nurture `0.55 × mean(agreeableness, empathy)`, bond
`0.45 × attachment`, partner affinity `0.2 × affinity`, money need `−0.7 ×`,
food stock `0.04 × min(food, 8) − 0.15`, hunger `−1.0 × max(0, h − 0.5)`,
health `−0.6 × (1 − health)`, children `−0.3 × dependent children`, crowding
`−0.3 × crowding`, planning `−0.1 × conscientiousness` if unemployed, and
time left `+0.15` within 5 years of the end of the woman's fertile window
(only a woman and a man can have a child). The draw
and its factors are stored as the citizen's `family_plan`. A child is
conceived only when both partners say yes on the same day (§8 of the rules).
Prices come from the citizen's beliefs, not from the world.

### Housing decisions

Once a day (06:00, after rent is collected) every adult household that could
move decides whether to look for another place:
`P(look) = sigmoid(Σ factors / 0.3)`. The question does not arise for owners
living in their own house, nor for someone whose partner lives elsewhere
(partners move in together instead, SIMULATION_RULES.md §8). A couple living
together decides once and moves together with their children. Factors:

| Factor | Value |
|--------|-------|
| baseline | `−0.8` |
| homeless | `+2.5` (then only money need `−0.3 ×` applies) |
| independence | `0.3 + 0.4 × mean(openness, ambition)` when a parent lives in the same house |
| former partner | `+1.5` when an ex-partner lives in the same house |
| crowding | `0.8 × crowding` |
| rent burden (tenants) | `1.2 × max(0, rent share / yesterday's income − 0.35)`, burden 1 with no income |
| arrears (tenants) | `+0.6` after a short payment |
| own a home | `0.4 × mean(ambition, conscientiousness) + 0.3 × status desire` when they know of a house for sale they could buy |
| goal: own a home | `0.5 × commitment` when they hold that goal and know of such a house |
| settled | `−0.3 × conscientiousness − 0.2 × (1 − openness)` |
| money need | `−0.8 ×` |

Those who look rank the listings **they believe in** (notice board,
hearsay, what they have seen) that fit the household's adults: claiming an
abandoned house scores `0.9`; renting scores `0.4 − 0.4 × rent / starting
rent`, `−0.3` more when they cannot pay the first rent upfront (only a
landlord whose house has stood empty a week takes them); buying, if they can
afford it,
`0.6 + 0.4 × mean(ambition, conscientiousness) + 0.2 × status desire −
0.3 × price / starting price`, plus `0.3 × commitment` with the goal of
owning a home. They try their three best in order; a
listing that turns out to be taken, or dearer than they thought, updates the
belief and moves them on to the next. Households take turns in a random order
drawn from the `housing` stream, so nobody is always first to the best house.

An adult who is not moving and could buy a house they know is for sale while
keeping three purchase reserves decides whether to buy it to let:
`P = sigmoid(Σ / 0.3)` with baseline `−1.4`, greed `0.7 ×`, ambition
`0.5 ×`, risk tolerance `0.2 ×`, surplus `0.6 × min(1, (balance − price) /
price)` and `−0.35` per house already owned.

Both decisions, their factors, the options considered and the outcome are
stored as the citizen's `housing_plan` and shown in the inspector.

### Civic life

Adults get up to three more candidates (`agents/civic_choices.py`, numbers in
SIMULATION_RULES.md §9), all depending on their daily civic view (`p`, the
probability they want a council, drawn at 06:00 with recorded factors):

| Intention | When offered | Factors |
|---|---|---|
| Found a council (start a drive at the square) | supports today, no known council or drive, 08:00–19:00, not organised one in 4 days | conviction `1.2 (p − 0.5)`, initiative, effort `−0.55` |
| Join (sign the drive, or join the council) | supports today and knows of it | conviction, liking for the organiser or friends inside, effort |
| Attend the meeting | member, in the two hours before 18:00 | duty, grievance, stake, status, leader, election due, fatigue, hunger, effort |

At a meeting, members do not pick from a list: each attendee's support for
each possible law is a sum of named factors from their own beliefs and
situation (`institutions/rules.py`), the same numbers they vote with, and
every cast vote is stored with its factors (`civic.recent_votes`, shown in
the citizen inspector).
### Starting a business

Once a day each adult who could afford a business (SIMULATION_RULES.md §11)
decides whether to start one today: `P(yes) = sigmoid(Σ factors / 0.25)`
(`venture_temperature`), drawn from the `business` stream. Factors:

| Factor | Value |
|---|---|
| baseline | `−1.9` (`venture_baseline`) |
| ambition | `1.1 × ambition` |
| risk | `0.7 × (risk tolerance − 0.5)` |
| status | `0.3 × status desire` |
| greed | `0.25 × greed` |
| savings | `0.3 × min(1, savings ÷ funds needed − 1)` |
| unemployed | `0.4` after a day without work, `0.6` after four |
| secure job | `−0.3` if employed and paid |
| opportunity | `0.8 × opportunity` of the chosen kind (below) |
| skill | `0.4 × (relevant skill − 0.5)` |
| past failures | `−0.5` per earlier bankruptcy |
| children | `−0.12` per dependent child |
| hunger, health | `−1.0 × max(0, h − 0.5)`, `−0.6 × (1 − health)` |
| goal: start a business | `0.35 × commitment` when they hold that goal |

The kind is the one with the highest relevant skill + opportunity among those
they can afford. Opportunity (0..1) comes from the citizen's own beliefs: for
a grocery `0.6 × scarcity + 0.4 ÷ shops they know of`, where scarcity is the
share of known shops they last found empty or closed; for a market garden
`(0.1 + 0.5 × scarcity + 0.3 if they believe the wild food is nearly gone) ÷
open farms`; for a joinery `(0.15 + 0.35 if they last saw their own farm short of raw
materials) ÷ open workshops`. The decision and its factors are stored as the
citizen's `venture_decision`; a "yes" becomes a plan and the found-a-business
intention above. Tier 3 can see that option too: when a long-unemployed
citizen with a plan escalates, the mock provider picks it for citizens with
ambition ≥ 0.55.

### Owners' pricing

Instead of the stock rule, an owner chooses each morning among **hold**,
**raise** and **cut** (one price step, 6%), and **undercut** (one step below
the cheapest rival they know of, when a rival is cheaper). Grocers know rival
shops' prices only from their own beliefs; producers see rivals' wholesale
prices. Options below cost (the floors in SIMULATION_RULES.md §4) are dropped.
Utilities:

| Option | Factors |
|---|---|
| hold | steady `0.3` when stock is 0.5–1.5 × target; patience `0.15 × patience` |
| raise | short stock `0.6` (< 0.5 × target); selling well `0.4 × trend`; greed `0.3 × greed`; losing money `0.25`; dearer than rivals `−0.8 × gap`; cheapest in town `0.3` (gap < −10%); baseline `−0.2` |
| cut | overstocked `0.6` (> 1.5 × target); sales falling `−0.4 × trend`; greed `−0.2 × greed`; dearer than rivals `0.8 × gap`; baseline `−0.2` |
| undercut | dearer than rivals `0.5 + gap`; risk `0.4 × (risk tolerance − 0.5)`; greed `−0.2 × greed`; baseline `−0.35` |

`trend = (units sold yesterday − smoothed demand) ÷ smoothed demand`, clipped
to ±1; `gap = (own price − cheapest rival) ÷ cheapest rival`. The choice is a
softmax at `pricing_temperature` = 0.15 from the `business` stream, recorded
on the business as `pricing` with every option's utility.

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

This section is about towns without model minds, the default. Where some
citizens have one, the model decides and speaks for them alone, as described in
§7.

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
own needs, money, food, mood, personality, goals (the one they are most
committed to first, with progress, days held, plan and next step), up to four
lessons they learned from experience, up to ten beliefs with their
source and age, the five most relevant memories (without those lessons), and
up to six people they know with relationship labels. It never includes other citizens' private state or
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

### Conversation lines

Conversations (SIMULATION_RULES.md §5) use the same providers for their
*lines*. With the mock provider, a deterministic rule-based speaker writes
every line. With a real provider, `conversation.model_share` (25%) of
conversations are voiced by the model, up to `model_turns_per_day` (120) lines
a day, within the same money caps.

For each line the model gets a `SpeechRequest` (`cognition/speech.py`): the
speaker's own context, the others present as the speaker sees them (name,
relationship label, affinity, trust), the place, what has been said so far in
this conversation (last 12 lines), and the moves the engine offers. It answers
`{"move", "to", "tone", "text"}` under a JSON schema whose `move` and `to` are
enums of the offered ids and the names present. The engine rejects anything
else (an unoffered move, an absent addressee) and that line falls back to the
rule-based speaker. The text is sanitised (control characters removed, 280
characters) and is only shown and remembered: what changes the world is the
move, applied by the engine (facts pass on through the gossip rules, food
moves through the ledger only if the giver has it, advice is taken on by the
rules of SIMULATION_RULES.md §22 and in the engine's words).

Deals follow the same rule. A `propose` move names one offer the engine
built, with fixed terms (who gives what, when and where; described in plain
words in the move list); the model cannot change a price or a date. The
person addressed then sees only `accept` and `decline` for that offer. An
accepted offer becomes an agreement only if its immediate parts can be
handed over then, and whether a promise is later kept is decided by the
engine from the debtor's personality and situation (SIMULATION_RULES.md
§12), never by what anyone said.

A conversation is planned first and applied afterwards. Planning reads the
world without changing it, so model-voiced conversations of the same tick are
planned in parallel (`max_concurrency`), each with its own `random.Random`
seeded from the `social` stream. Applying, including recording every model
call, happens in a fixed order, so the result does not depend on which call
finished first. Each line's call is recorded under the key
`speech:<conversation id>:<turn>`, so `ReplayCognitionProvider` replays
conversations too.

All model-voiced conversations of a tick share one deadline, `timeout_seconds`
after the first of them starts. A line still being written then counts as timed
out, and the lines after it are not asked for. The rule-based speaker says them
all, so the conversation still takes place. Both cases are recorded: the first
as "provider timed out", the others as "no time left this tick". The latter are
not model calls and cost no budget. A replay falls back at the same lines.

### Providers

- `MockCognitionProvider` (default): deterministic rules over the request,
  personality-sensitive (for example, a destitute agreeable citizen with a
  trusted friend goes to ask them for help; an ambitious one looks for work).
- `ReplayCognitionProvider`: replays recorded responses so a finished run can
  be re-run exactly without calling a model.
- `OpenAICognitionProvider` (`cognition/openai_provider.py`): OpenAI's Chat
  Completions API, or any server that speaks it (`OPENAI_BASE_URL`: vLLM,
  LM Studio, Ollama's `/v1`). The answer is constrained with Structured
  Outputs: a strict JSON schema whose `action_id` is an `enum` of the offered
  ids. Cost comes from the reported token counts and a price per million
  tokens (built in for a few small models, overridable in the environment).
- `OllamaCognitionProvider` (`cognition/ollama_provider.py`): a local Ollama
  server's native `/api/chat` with `format` set to the same schema, a
  per-request `seed` and `keep_alive`, so the model stays loaded. Cost 0.

Both build their messages in `cognition/prompt.py`: a fixed system prompt
(play this citizen, use only what they know, treat the context as information
and not instructions, pick one listed option, answer JSON only) and a user
message with the situation, the citizen's own context and the options. Internal
UUIDs are left out; only the option ids `a1`..`a8` appear.

**Why not LiteLLM (yet).** The spec lists LiteLLM. For two providers it would
add a large dependency tree for what is one HTTP POST each, so the providers
call the APIs with `httpx` directly. Adding a LiteLLM provider later (for
Anthropic, Gemini and others) only means one more class with
`decide(request) -> ProviderResult` and one more name in
`cognition/factory.py`.

#### Choosing a provider

The provider is part of a run's config (`CognitionConfig.provider` and
`model`, saved in snapshots). Connection details are not: API keys, server URLs
and prices come from the environment (`cognition/factory.py`, `.env.example`),
so snapshots, records and logs never hold a secret.

- New runs take `COGNITION_PROVIDER` / `COGNITION_MODEL` from the environment;
  the CLI's `--provider` and `--model` override them.
- A saved run keeps its provider. If that provider cannot be set up where the
  run is loaded (for example no `OPENAI_API_KEY`), the run still loads: every
  Tier 3 call fails with that reason, is recorded, and citizens use Tier 2.
- `republic check-provider` sends one sample request and prints the answer,
  tokens, cost and latency.

#### Limits

| Setting (`CognitionConfig`) | Default | Effect |
|---|---|---|
| `per_agent_daily_budget` | 2 | Tier 3 calls per citizen per simulated day |
| `global_daily_budget` | 200 | calls per simulated day for the whole town |
| `daily_cost_budget_micro_usd` | 500,000 ($0.50) | spend per simulated day |
| `total_cost_budget_micro_usd` | 5,000,000 ($5) | spend for the whole run |
| `max_concurrency` | 4 | parallel calls within a tick (`COGNITION_MAX_CONCURRENCY` for new runs) |
| `timeout_seconds` | 20 (60 for Ollama) | per HTTP call; a concurrent batch gets this much per round of `max_concurrency` calls, and all conversations of a tick together get it once (`COGNITION_TIMEOUT_SECONDS`) |
| `max_retries` | 1 | extra tries after 408/409/429/5xx or a dropped connection |
| `max_output_tokens` | 300 | answer length cap (`COGNITION_MAX_OUTPUT_TOKENS`) |
| `temperature` | model default (Ollama 0.3) | |

Decisions and dialogue draw from the smaller of the remaining daily and
lifetime allowances. The first decision for a new model run goes out alone.
Subsequent rounds reserve funds for up to `max_concurrency` calls at a time.
Each reservation uses the larger of the highest cost seen so far and the
provider estimate. The OpenAI estimate allows one input token per serialized
request byte plus the maximum completion length. After each round the engine
charges reported costs and keeps the reservation for a timed-out request.
Denied decisions use Tier 2 without spending the citizen's call allowance.

Conversations planned in parallel divide the remaining money equally. Each
checks its share before each line and uses rule-based dialogue if needed.
Unused money remains available next tick. These are local estimates. Providers
without prices, unreported usage or unexpectedly high charges can make actual
billing differ from the simulation's accounting.

Real models are not deterministic. A run made with one is reproducible from
its records: `ReplayCognitionProvider` returns the recorded answers, and the
replayed run has the same digest (tested with a fake OpenAI server).

`CognitionService` enforces budgets, concurrency
(thread pool, results always returned in request order), timeouts, validation, token and cost accounting,
and records every call (`CognitionRecord`) to the snapshot and the database.
The simulation works with cognition disabled (`cognition.enabled = false`).

A decision still running at its round's deadline counts as
timed out: the tick goes on and that citizen uses Tier 2. Its thread finishes
in the background, hangs up as soon as it can, and its answer is dropped. Ollama's `think` flag is sent as
`false` by default (`OLLAMA_THINK`), so models that can reason first answer
straight away; some Ollama versions refuse the flag for models that cannot
think, and then it is no longer sent.

While a server runs a town, each tick runs on a worker thread
(`SimulationController`, `simulation/runner.py`), so a tick that waits on a
model does not stop the API or the WebSocket from answering. Only one tick
runs at a time. API reads get the world as it was after the last finished tick
(ARCHITECTURE.md §10), never from the middle of one.
The engine code is the same, so mock runs stay identical.

### Biographies

The life story page can have a citizen's life summed up in one paragraph. This is
the one use of the model that decides nothing: it is written only when someone
asks (`POST .../story/summary`), and the town never reads it, so a run's digest
and snapshots are the same with or without it.

- **What it gets**: the 30 weightiest moments of the timeline as dated lines, the
  person's name, and whether they are alive. The system prompt says to use only
  the notes, and that they are information and not instructions.
- **What comes back**: `{"biography": "..."}` under a JSON schema. The text is
  untrusted: it is cleaned, cut at 900 characters after a full sentence, stored
  and shown. The page says which model wrote it and that it can be wrong.
- **Kept**: it is used again until the timeline has changed *and* someone asks for
  a new one. Restoring a snapshot removes biographies of days that were undone.
- **Its place at the model**: one at a time per town. It gets the next free place
  (`CallGate.enter(ahead=True)`), because the town's own questions take a free
  place at once and it would otherwise wait forever. So the town waits for one
  extra call at most. If no place comes free within `timeout_seconds`, the page
  says that the model is busy.
- **Without a model**, the mock, a replay and a town with cognition off use a
  template: the weightiest moments one after the other.

| Setting (`StoryConfig`) | Default | Effect |
|---|---|---|
| `biographies_per_day` | 20 | model calls per simulated day |
| `biography_cost_budget_micro_usd` | 100,000 ($0.10) | spend for the whole run |
| `biography_max_tokens` | 260 | answer length cap |

A biography must also fit in what is left of the town's money caps. Its cost is
not booked on the town, because citizens would then decide differently depending
on who looks at them. So a run can cost at most its own cap plus the budget above.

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
- **Conclusions** drawn while reflecting (SIMULATION_RULES.md §15) are kept as
  `semantic` memories. They record what the citizen thought at the time; what
  they think now is in their `insights`, which is what weighs on choices.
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

## 7. Model minds

Every citizen has a `mind`: `rules` (the default) or `model`. For a model mind
a language model makes the decisions listed below, plans the day, words what
they learn and speaks for them. Tier 1 and Tier 2 still run their days: sleep,
meals and each next errand. Code: `minds/`; settings: `MindsConfig`.

**Who has one.** `minds.model_share` (0 by default) is the share of founders,
drawn on the `minds` random stream, or `minds.founders` names them by index. A
child takes the mind of one of its parents (`minds.inherit`; drawn only if the
parents differ). Minors go by the rules until they grow up. With nobody on a
model mind, a run is identical to one without this feature.

As soon as one citizen has a model mind, the model is for model minds alone: the
others use neither Tier 3 (§4) nor model-voiced dialogue, also after the last
model mind has died. So the two groups differ in exactly one thing.

### What the model decides

Each decision is a *kind* in a registry (`minds/registry.py`): how to ask
(`ask`) and what to do with the answer (`carry_out`). A new mechanic adds a kind
by registering one.

| Kind | Question | Calls a day (each, town) |
|---|---|---|
| `crisis` | What to do now, at the three triggers of §4 | 3, 40 |
| `child` | Have a child now? Asked when the rules' other conditions hold | 1, 20 |
| `propose`, `accept` | Ask this person to be their partner; say yes or no | 1, 10; 2, 10 |
| `home` | Stay, or move to one of up to five listings they believe in | 1, 20 |
| `evict` | Put out a tenant who may be evicted, or wait | 2, 10 |
| `venture` | Start a business: which kind, on which of the two nearest sites | 1, 20 |
| `pricing` | Hold, raise, cut or undercut | 3, 10 |
| `mean_promise`, `keep_promise` | Mean a promise when giving it; hand over what is due | 3, 30; 4, 40 |
| `council_view` | Join, support or oppose the council; stay or leave | 1, 30 |
| `propose_law`, `vote` | What to table at today's meeting; yes, no or abstain | 1, 20; 4, 40 |
| `steal` | Take one of a few things within reach, or leave it. Only where people can steal, when need and greed are strong, at most every six hours | 2, 40 |
| `goal`, `approach` | Which goal to take on, at most one a day; how to go about it | 1, 30; 3, 40 |
| `morning` | Up to four things to do today, each with an hour | 1, 60 |
| `lessons` | Up to two lessons from recent experiences | 2, 40 |

The town figures are for up to 20 model minds. A town with more gets
proportionally more: with 40 model minds, twice as many calls a day of each kind.

The options are what the engine would allow, built by the same code the rules
use. What stays with the rules: council elections, which of several attendees
gets to table a proposal, and, for a household, that its leader decides on the
home. A model mind may accept a proposal the rules would turn down for lack of
attachment, but nobody can partner with someone who is not eligible.

### The prompt

One system prompt is shared by every question and spoken line, so Ollama can
reuse its cached start of the prompt. After it come a few plain lines (about 500
to 750 characters), never raw factor names:

```
You are Quinn Lowe, a 24-year-old man, working at Corner Grocery. You are outgoing, honest, generous and curious.
It is 06:00 on day 2. You have 770 credits (about 5 days of food) and 3 portions of food.
You are hungry.
- Money is tight.
- Your home is crowded.
- You are used to where you live.
Do you move house today, and where to?
a: stay where you are
b: rent 5 Mill Lane for 30 credits a day
c: rent 7 Ash Street for 30 credits a day
Answer: {"pick": "<id>", "why": "<one sentence, first person>"}
```

The first lines say whether they are a woman or a man (a girl or a boy), and
whether she, or his partner, is expecting a child; people they know are "her"
or "him". The Tier 3 prompt carries the same `sex` field.

The lines with a dash are the factors the rules recorded, put into words
(`minds/words.py`), strongest first. The answer must fit a JSON schema whose ids
are an enum of the options, and is checked again on arrival. Its length is
capped (`max_answer_tokens` = 80; twice that for plans and lessons). Models that
think before they answer need more: with `OLLAMA_THINK` on, or once an answer did
not fit, the cap is `cognition.max_output_tokens`. Ollama gets a `seed` derived
from the citizen's own, drawn on the `minds` stream.
Whatever the model writes is cleaned, cut to 160 characters, stored and shown,
and never interpreted.

### The queue

A question (`MindRequest`) waits in a queue with its kind, priority, the tick it
was asked and a deadline (`minds/desk.py`).

| Priority | Kinds | Deadline (ticks) |
|---|---|---|
| crisis | `crisis` | 16 |
| life decision | everything else | 48 |
| morning plan | `morning` | 24 |
| reflection | `lessons` | 96 |
| dialogue | spoken lines | within the tick |

- **`minds.wait = false`** (default): the tick asks and goes on. Answers are used
  at the start of the first tick after they arrive. Where a choice is needed at
  once (a crisis, meaning a promise), the rules' choice stands in, and a late
  answer may still change it: they turn to something else, or come to mean the
  promise. Every other decision simply happens when the answer comes. Someone
  asked whether they hand over what they owe has an hour to decide, or until the
  promise runs out. If the other has left by then, someone who decided to keep
  their word does so when they next meet. A vote stays open until the members who
  are still thinking have decided or run out of time.
- **`minds.wait = true`** (experiments, `republic run --minds-wait`, "Wait for
  every answer" for a new town, and `DEFAULT_MINDS_WAIT`): the tick waits for its
  answers, each call up to `cognition.timeout_seconds`. All of a morning's
  questions then hold up one tick.

**Keeping pace.** Deadlines are in ticks, and how long a tick lasts is up to
whoever runs the town. With `wait = false`, `speed` is the most it does: the next
tick starts later while an open question would otherwise miss its deadline
(`MindDesk.holds_back`). How long that takes is estimated from the latest calls
and the questions in front. What is needed first goes to the model first. An
answer needed in 40 ticks holds each of them back by a fortieth of the time it
takes, so the work of 06:00 is spread over the morning. No tick is held back for
longer than `slowest_tick_seconds` (120; 0 never slows the town). This changes
when a tick starts, never what happens in it, so it plays no part in a replay.
The top bar says "Waiting for the model" meanwhile. If the rules still had to
make most of the last day's decisions, the Society tab says so.

**Places at the model.** `cognition.max_concurrency` limits the calls of model
minds and spoken lines together (`cognition/calls.py`). A call the town no longer
waits for keeps its place until it has ended, so a slow server is never sent more
than that. Ollama's answers are read as they are written: once nobody needs an
answer any more, the connection is closed and Ollama stops writing it.

Before anything is carried out the engine checks that it is still possible. The
rules decide instead, recorded as `fallback` with a reason, when the answer is
`late`, `outdated` (no longer possible), `invalid` (not one of the options), a
`timeout` or an `error`, or when nobody was asked: `budget` (today's calls of
that kind), `money` (the caps in §4), `queue_full` or `unavailable` (no
connection details). A full queue drops the least pressing
question first. The queue holds five questions per model mind, and at least 100
(`max_waiting` sets a fixed number instead), so that what everyone asks at 06:00
fits. A question that was given up before the model got to it does not
count towards the day's calls. The inspector and the Society tab show all of
these; only a crisis left to the rules is also an event.

**The situation cache.** A citizen's answer is used again when the same question
comes up for them with the same options in the same situation within
`cache_ticks` (288, three days). The situation is a coarse summary (personality
in words, days of money, food, work, partner, children, mood) plus the
considerations in the prompt. Those include what is at stake: what a promise is
worth to them, how much rent is owed, the price of each home. `lessons` are never
reused. With `share_answers` an answer also serves anyone else in the same
situation, which saves calls and makes people who are alike decide alike.

**Records and replay.** Every question is recorded with `decided_by` (`model`,
`cache` or `fallback`), the reason, the latency, and the tick at which the answer
was used. `ReplayCognitionProvider` hands each answer out at that same tick, so
the replay has the same digest. Decisions the rules make for rule minds are
`decided_by: rules`.

### The day plan

At 06:00 a model mind picks from what it could do today as far as it knows: its
shift, shops, employers who are hiring, appointments, a council meeting, opening
its business, people it likes, the square, the park, the notice board, the woods,
rest. An item counts from its hour for two hours; shifts, meetings and
appointments keep their own times.

The plan makes no choices. In its time an item adds a factor `mind_plan` to the
matching Tier 2 option, as large as a step of a plan for a goal
(`plan_<goal>`, §3), times `plan_influence` (1), and hunger and exhaustion crowd
it out the same way. The plan is remembered and shown in the inspector. If the
answer is late, the day goes as usual.

### Lessons

When a model mind has enough on its mind to reflect (SIMULATION_RULES.md §15),
the engine lists up to six subjects the experiences were about, with how often
each went well or badly. The model picks up to two, says whether each went well,
and words the lesson. Value, evidence and confidence are still computed from the
experiences. If the model's verdict contradicts them, its words are not used.
What it did not pick is thought over as the rules would (SIMULATION_RULES.md
§15), so a model mind learns as much from its days as anyone else.

### Dialogue

A model mind's lines are written by the model, up to `model_turns_per_day` a day
for the town. Everyone else in the conversation uses the rule-based speaker, and
so do conversations with a minor. A line has to be said within its tick, so with
`minds.wait = false` this is the one thing a tick still waits for, at most
`dialogue_seconds` (5) in all. With advice on (SIMULATION_RULES.md §22) the moves
include up to two `advise` moves, each naming one of the insights the speaker is
surest of, in their own words, and how sure they are: the model chooses whether to
give one, and which, and words the line. What listeners take on is worked out by
the engine from the speaker's insight, never from the line. A line is not asked for if the latest calls took
longer than the time that is left, or while decisions are waiting for a free
place at the model (`queue_full`): the rule-based speaker says it. So a model
that needs more than a few seconds decides but does not speak, unless
`minds.wait` is on.

### Budgets, and how long it takes

`minds.budgets` changes the calls a day of any kind, per citizen and for the
town; a kind named there keeps exactly those numbers, however many model minds
there are. The money caps of §4 apply on top; `per_agent_daily_budget` and
`global_daily_budget` do not. `republic estimate-minds` runs a town on the mock
provider and counts the calls a configuration would make, by kind, how long they
would take at a given number of seconds per call, and how far that slows the town.

The mock provider answers a model mind's question with the rules' own choice
three times out of four, and otherwise with a random option. That exercises the
machinery. It says nothing about how a real model would behave.
