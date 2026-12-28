# Republic — Simulation rules

These are the rules of the world as the engine enforces them today. Every
number here is a field of `SimulationConfig`
(`backend/src/republic/simulation/config.py`) unless marked *fixed*. Rates are
given per 15-minute tick; other tick lengths rescale them.

None of these rules is a prediction about real people. They are assumptions,
kept explicit so experiments can change them.

## 1. Time

- One tick = 15 simulated minutes (96 ticks per day). The run starts at
  06:00 on 1 March 2030.
- A simulated day begins at 06:00, when daily rules run (§7).
- Night is 22:00–06:00 (*fixed*, `agents/utility.py`).

## 2. The town

Generated from the seed (`world/generation.py`):

- A grid of road blocks. The central block is the **town square** (with the
  notice board), beside it the **grocery** and the **park**. A block on the west
  edge holds the **workshop**. Other blocks hold four 3×3 **houses** each, or
  stay **empty land**.
- West of town: **the Old Wood** (woodland, trees, a pond): wild food and
  timber. East of town: **farm fields** with the **barn** on the east road.
- Houses: `ceil(population / 3)`; each holds up to 3 residents. Housemates who
  share a surname are family. House capacity counts adults only: children born
  into a house live there even when it is full (there is no housing market
  yet), which makes the house count as crowded (§8).

Movement:

- 4-directional A* pathfinding. Entering a tile costs: road, paving, doorway 1;
  grass, park 2; field, woodland 3. Building footprints, trees and water are
  impassable.
- Each tick a walking citizen gets 10 movement points (unused points carry over,
  up to 3). Crossing the 20-citizen town takes roughly 4–8 ticks.
- To use a place a citizen must stand at it: a building's door tile, or any
  tile inside an open area (park, square, wilds).

## 3. Citizens

- Identity: UUID, unique name, age (founders 18–74), home, household,
  generated biography and appearance. Founders get a birth date spread through
  their year of age; citizens born during the run are described in §8.
- Personality: Big Five plus ambition, risk tolerance, honesty, empathy,
  patience, greed, curiosity, loyalty, aggressiveness and desire for status.
  Each is drawn from a normal distribution (mean 0.5, sd 0.18) clipped to 0..1.
  Traits shift probabilities; they never fix behaviour.
- Skills: farming, crafting, retail, each 0.2–0.8 at start; +0.002 per tick of
  relevant work (max 1).
- Starting wealth: lognormal with mean 1,500 credits (σ = 0.6) by default;
  `equal` and `uniform` are also available. Starting food: 2–6 units.

### Needs (0..100)

| Need | Direction | Per tick |
|------|-----------|----------|
| Hunger | higher is worse | +1.2 awake, +0.45 asleep (×0.5 infants, ×0.7 children, ×0.9 adolescents); a meal removes 34 |
| Energy | higher is better | −1.05 awake, −0.35 extra while working, +2.4 asleep, +0.4 resting |
| Social | higher is worse | +0.7 × (0.5 + extraversion) while awake and not talking; a conversation removes 22 × (0.6 + 0.4 × quality) (see §5) |
| Health | higher is better | see below |
| Purpose | higher is better | +0.6 working; −0.12 × (0.5 + ambition) idle (×0.3 if employed; minors lose none) |

Health:

- Hunger ≥ 85 (starving): −0.35 × (0.5 + severity) per tick.
- Energy ≤ 6 (exhausted): −0.15 per tick, and the citizen collapses asleep
  where they stand.
- Otherwise, with hunger < 50 and energy > 25: +0.08 per tick.
- Health 0: the citizen dies. People who knew them form a memory, and their
  estate passes to their family (§8); with no heirs it stays where it is
  (still counted in the money supply).

Mood (valence −1..1) drifts towards a target set by needs; neuroticism amplifies
the negative side.

## 4. Economy

### Accounting

- Currency is integer credits. Money is created only once, at genesis, and is
  never destroyed. Every later movement is a recorded transfer.
- Resources: `food`, `raw_materials`. They are created by production
  (`farming`, `harvesting`, `foraging`) and destroyed by consumption
  (`meal`, `farm_input`, `spoilage`). Every movement is recorded.
- Nothing may go negative. A purchase checks both sides before anything moves.
- Invariants checked in tests and the benchmark: total money = genesis;
  for each resource, holdings = genesis + produced − consumed; no negatives;
  employment records agree on both sides.

### Businesses

| Business | Sells | Staff slots | Shift | Production per worker-tick |
|----------|-------|-------------|-------|----------------------------|
| Greenacre Farm | food, wholesale | 0.30 × population | 07:00–15:00 | 0.40 × skill food (×0.3 without raw materials); uses 0.2 raw per food |
| Timberworks | raw materials | 0.08 × population | 07:00–15:00 | 0.45 × skill raw, taken from the timber stock in the wilds |
| Corner Grocery | food, retail | 0.15 × population | 10:00–18:00 | none: staff keep the shop open |

skill factor = 0.6 + 0.8 × relevant skill. 85% of slots are filled at start
by the most skilled citizens.

Per tick:

- A worker at their workplace during their shift produces (if a producer) and
  is paid the wage for that tick, if the business can pay it. If it cannot, the
  worker is not paid, the business records the shortfall and the worker forms a
  grievance memory. Payment order follows the tick's priority permutation.
- The grocery is **open** only while one of its employees is on the premises
  during shift hours.

Daily at 06:00, in this order:

1. Yesterday's figures are reported; demand is smoothed
   (`ema = 0.7 × ema + 0.3 × units sold yesterday`).
2. Businesses lose 4% of stored food to spoilage.
3. Attendance: an employee who did not work yesterday's shift gets a missed
   shift; two in a row and they are fired.
4. Prices (step = 6% of price, at least 1):
   - Target stock: grocery 2 × demand, farm 1.5 × demand, workshop 2 × demand.
   - Producers: raise the price when stock < ½ target, lower it when stock >
     1.5 × target, never below 85% of unit cost (wage ÷ output per tick, plus
     the farm's raw-material cost).
   - Grocery: cost-plus. It moves towards wholesale × (1 + 0.6 markup), +0.3
     when shelves are short and −0.25 when they overflow, never below 1.1 ×
     wholesale.
5. Wholesale restocking (between businesses, no travel needed): the farm buys
   raw materials for two days of expected production; the grocery buys food up
   to 1.25 × its target. Buyers keep one day of payroll in reserve.
6. Wages: cut 5% when cash covers less than 2 days of payroll; raised 5% when
   it covers more than 10 days and yesterday's revenue exceeded wages plus
   purchases.
7. Staffing: lay off the newest hire when cash covers less than a day and wages
   went unpaid; producers lay off a quarter of staff when stock exceeds 3 ×
   target. Open positions when another worker would still leave 5 days of cash
   and (producers) output is below demand or stock is low, or (grocery) sales
   need more staff. A business with no staff and 3 days of one wage always
   opens one position.
8. The notice board in the square is rewritten with every business's openings,
   wage and the grocery's food price.

Also daily: wild food (capacity 6 per citizen) regrows 0.8 per citizen; timber
(30 per citizen) regrows 3 per citizen.

### Citizens in the market

- Buying food: at the open grocery, a citizen buys up to the quantity they
  planned (2 + 4 × conscientiousness), limited by stock and by what they can
  afford at the current price, which may differ from what they believed.
- Foraging in the wilds gathers 0.3 food per tick while wild food lasts.
- Applying for a job: everyone who applies to the same business in the same tick
  is ranked by relevant skill; ties follow the tick's priority order. The
  business hires while it has openings; the rest are turned away.
- Quitting is always allowed.

## 5. Social interaction

- Two citizens can talk when they are in the same place or within 2 tiles in
  the open, both awake, and neither has talked this tick.
- The target accepts with probability
  `0.35 + 0.4 × extraversion + 0.3 × affinity_to_initiator + 0.1 × mood − 0.2 if working`
  (clamped 0.05–0.95).
- A conversation then runs for several **turns** within the tick
  (`agents/conversation.py`): up to 6 lines for two people, 2 more per extra
  person.
- **Groups.** Free citizens nearby (awake, not travelling, not working unless
  it is a workplace chat, not already talking) may join, each with chance
  `0.12 × (0.4 + extraversion) × (1 + 0.5 × mean affinity to the speakers)`,
  up to 5 people.
- **Turn-taking.** The initiator speaks first. Someone spoken to answers
  next; otherwise the next speaker is drawn among the others (not the last
  speaker), weighted `0.3 + extraversion + social need / 100`. The
  conversation ends at the turn limit or when fewer than two remain.
- **Moves.** Each line is one move the engine offers the speaker:
  greet (before their first line), chat, share one of up to 3 fresh facts
  they believe (price, stock, opening, wage, wild food; not one already
  raised here), give an opinion of up to 2 absent people they feel strongly
  about (|affinity| ≥ 0.35, familiarity ≥ 0.2), ask for food (hunger ≥ 60, no
  food, once), offer one portion of food (to someone who asked them, if they
  have ≥ 1, or to someone visibly starving, hunger ≥ 80, if they have ≥ 2),
  propose a deal, promise or meeting, answer one (accept or decline), say
  how someone absent kept or broke their word (all three in §9), or leave
  (from the second line). Each line also has an addressee (one
  person or everyone), a tone and text.
- **Who writes the lines.** The rule-based speaker (default) picks the move
  with weights (greet 8 if strangers are present, chat 1, sharing
  `(0.3 + 0.4 × extraversion) × 1.2` split over the facts, opinions
  `0.15 × (0.5 + extraversion)`, asking for food 4, offering food
  `3 × willingness`, leaving `0.2 × turn × (1.3 − extraversion)` + 0.4 if social
  need < 15). Its tone is `0.12 + 0.35 × agreeableness + 0.25 × mean affinity
  to the others + 0.1 × mood − 0.3 × aggressiveness + N(0, 0.25)`, and the text
  comes from templates. With a real Tier 3 provider, 25% of conversations have
  their lines written by the model (at most 120 lines a day for the town);
  see DECISION_ENGINE.md §4.
- **Effects** (the engine applies them; the text alone changes nothing):
  - Everyone still present hears every line, even one addressed to someone.
  - Shared facts arrive as hearsay with provenance (who said it, how many
    hops, when it was first observed), lower confidence, and a chance of
    numeric distortion of up to ±15% per listener (more likely for less
    conscientious listeners). Hearsay never overrides fresher knowledge.
  - Opinions shift each listener's affinity towards the person discussed by
    0.1 × the speaker's opinion × trust in the speaker.
  - Offered food moves one unit through the ledger, if the giver still has
    it. Willingness to give is
    `0.5 × empathy + 0.35 × affinity + 0.35 if family − 0.3 × greed`.
- **Afterwards**, for every pair, each side updates **its own** view using
  the pair's quality `q` (the mean tone of the lines between them, or of the
  whole conversation if they never spoke directly, plus N(0, 0.18)): weight
  `w = 1 / (people − 1)` (× 0.4 if they never spoke directly), familiarity
  + 8% × w of the remainder, affinity + 0.12 × w × q × (0.5 + 0.5 × agreeableness),
  trust + 0.04 × w × q × (0.5 + empathy). Each participant's social need drops
  by `22 × (0.6 + 0.4 × max(q̄, 0))` (× 0.7 if they neither spoke nor were
  spoken to), and their mood moves by 0.08 × q̄.
- Each participant remembers the conversation, including the most notable
  line someone said to them.
- Labels derive from the numbers: family; friend (familiarity ≥ 0.25 and
  affinity ≥ 0.35); rival (familiarity ≥ 0.15 and affinity ≤ −0.25);
  acquaintance; stranger.
- Co-workers chat occasionally during shifts (the same conversation rules,
  without outsiders).

## 6. Information

Citizens never read the world state. They know what they:

- observe at their location (prices, stock, openings, whether a shop is open,
  wild food, who is nearby),
- read on the notice board in the square,
- hear in conversations (shared facts and opinions, with who said them),
- know innately at start (home, employer, the grocery's starting price).

Beliefs keep their source and confidence; memories fade (see
`DECISION_ENGINE.md` §6). A citizen can walk to the grocery expecting food at a
price that changed yesterday, and find it empty.

## 7. Known dynamics in the default world

These emerge from the rules above; they are not scripted. They are worth
knowing before reading results:

- Food is the only consumer good, so workers earn more than they can spend and
  savings pile up with the employed, while the unemployed spend down. Wealth
  inequality (Gini) rises steadily.
- Farm labour is more than food demand needs, so producers shed staff early.
  Unemployment then settles high; the unemployed forage, and the wild food runs
  out after three to four weeks in the 100-citizen benchmark, when hunger rises
  and some citizens starve.
- Workplace friendships and gossip networks form within days. Group
  conversations spread facts and opinions to several listeners at once: in
  the 100-citizen benchmark, gossip events tripled and friendships rose from
  226 to 698 when conversations became multi-turn, and fewer citizens starved
  (1 instead of 7) because hungry citizens now ask for food.

- Over long runs (§8 is on by default) starvation from the food economy, not
  births, sets the population. In a 360-day run of 40 citizens (seed 7), 30
  of 39 deaths were starvation, most of them before day 100, and only 2
  children were born: the founders are old (18–74) and money need weighs on
  every family plan. With hunger rates halved, the same town held at 34–40
  citizens for 270 days with 9 births and 6 children coming of age, until the
  businesses lost their last workers and starvation returned.

- Promises and deals (§9) are made several times a day. In the 100-citizen
  benchmark (seed 7, 30 days) citizens made 546 agreements, mostly meetings,
  food trades and food on credit; 63% of the promises falling due were kept.
  Credit is the weak spot: with most of the town unemployed, borrowers
  rarely have the money when the handover comes, so lenders lose food and
  trust. Broken promises and word of them cost affinity, so there were
  fewer friendships than without agreements (501 against about 675 in the
  same run with `agreements.enabled = false`). Across eight 40-citizen
  towns over 90 days, starvation deaths were about the same with and
  without agreements (21.1 against 20.0 on average): deals move food to the
  hungry, and a request to sell can be answered with a gift.

Future systems (taxation, more goods, housing costs, charity institutions,
loans) are the natural levers for experiments on these dynamics.

## 8. Life course and families

All numbers are fields of `DemographicsConfig` (`config.demographics`).
`enabled = False` turns the whole section off; runs are then identical to the
engine without it. Draws use the `demographics` RNG stream.

### Ages and stages

- **Life-course compression**: one year of age lasts `days_per_year` = 12
  simulated days, so a child born on day 10 comes of age around day 226.
  Daily life (shifts, meals, sleep) keeps its normal pace. Life-course rates
  below are per year of age and are converted to daily chances.
- Ages update daily at 06:00. Stages: **infant** (under 3), **child** (3–12),
  **adolescent** (13–17), **adult** (18+). Moving between stages is an event;
  reaching adulthood is *came of age*.
- Children pick up `0.01 × (0.5 + conscientiousness)` of each skill per day
  while growing up, up to 0.5.
- **Old-age mortality** (Gompertz): yearly chance of dying =
  `0.00005 × e^(0.095 × age)` (about 0.1% at 30, 6% at 75, 13% at 83).
  Deaths after 60 are recorded as old age, earlier ones as natural causes.

### Attachment and partnerships

- Attachment (0..1) is a directional part of a relationship. It only exists
  between two **adults** who are not close kin (recorded family, parents,
  children, siblings). Children never gain attachment and cannot be proposed
  to; the invariant checks enforce this.
- After each conversation (§5), for every eligible pair present, the
  quality is the mean tone of the lines between them, weighted like the
  conversation's other relationship updates (1 / (people − 1), or 0.4 of that
  with the overall tone if they never spoke to each other directly). Each
  side that is not partnered with someone else gains
  `0.12 × quality × compatibility × (0.6 + 0.4 × openness) × (1 − attachment)`
  when quality > 0, and loses `0.06 × |quality|` after an argument
  (quality < −0.2). Compatibility = personality similarity
  `max(0, 1 − 2.5 × mean |difference|)` over the Big Five, times an age fit
  `max(0, 1 − age gap / 20)`.
- Attachment fades by 1% a day.
- **Proposal**: after a conversation between two unpartnered eligible adults,
  the initiator proposes when *their own* attachment ≥ 0.4, affinity ≥ 0.35 and
  trust ≥ 0.55, with chance `0.3 × (0.5 + 0.5 × risk tolerance + 0.3 ×
  extraversion)`. The other accepts (90%) only if *their own* view of the
  proposer passes the same thresholds; otherwise they decline, and the
  proposer's attachment drops by 0.15 and affinity by 0.05.
- **Moving in**: a new couple moves into whichever of their two houses has
  more room for another adult (the mover's own minor children come along).
  If neither has room they live apart and try again each day.
- **Separation**: a partnership ends when either side's attachment falls below
  0.1 or their affinity below −0.1. Former partners keep their homes (there is
  no housing market to move out into). A partner's death ends it too.
- Housemates at home and awake (idle, resting or eating) talk with chance
  `0.05 × (0.5 + extraversion)` per tick, using the usual conversation rules.

### Children

- A couple can conceive only when both partners are adults aged 18–45,
  neither is already expecting, their youngest child is at least 1.5 years
  old, and **both** decide that day that they want a child (DECISION_ENGINE.md
  §3, family planning). Conception then happens with a daily chance equal to
  a yearly 85%. Pregnancy is recorded for the couple; who carries is not
  modelled.
- Birth comes 0.75 years later (9 days by default), at day start. If both
  parents have died, the pregnancy is lost.
- The newborn starts with no money and no food (nothing is created), lives in
  the first living parent's house, takes one parent's surname, and is linked
  as family to parents, siblings and grandparents.
- Inherited traits: each trait = `0.5 + 0.5 × (mean of parents − 0.5) +
  N(0, 0.12)`, clipped to 0..1 (regression towards the mean plus noise).
  Skin, hair and trousers colours come from one parent or the other.
- **Care**: minors do not work, shop or look for jobs. A minor with no food and
  hunger ≥ 45 is fed by a carer who is at the same place, awake and has food:
  a parent always does; another adult of the household does with chance
  `0.3 + 0.5 × empathy + 0.3 × affinity − 0.3 × greed`. The food moves from
  the carer to the child (ledger reason `care`) and is eaten (`meal`). A child
  with nobody to feed them goes hungry and can starve.
- Food sharing in conversations counts partners like family. Infants do not
  join conversations, and a conversation with a minor in it is never voiced
  by a model.

### Estates

- When a citizen dies their money and food pass, through the ledger (reason
  `inheritance`), to their living partner; failing that, split equally among
  their living children (any age); failing that, among the adults of their
  household. With no heirs the estate stays with the deceased.

### Metrics

`births`, `children`, `adults`, `partnerships`, `pregnancies`, `mean_age`,
`households`, `mean_household_size`, `deaths_old_age` (old age and natural
causes) and `deaths_starvation`. `unemployment_rate` counts adults only.

## 9. Promises, deals and appointments

All numbers are fields of `AgreementsConfig` (`config.agreements`), except
the weights marked *fixed* (`agreements/`). `enabled = False` turns the
section off; runs are then identical to the engine without it. Draws use the
`agreements` RNG stream (forming and keeping) and the conversation's own
generator (who proposes and who accepts).

### Agreements and terms

An **agreement** is a set of **terms**. Each term is one thing one citizen
owes another:

- **deliver**: hand over a number of credits or portions of food, either at
  once (when the deal is struck) or by the end of a window;
- **attend**: be at a place during a window (a meeting).

Deferred handovers and meetings use a one-hour window starting at 18:00
(`handover_minute`, `window_minutes`), today if the deal is made before
15:00 (`same_day_cutoff_minute`), otherwise tomorrow. Handovers are at the
town square, meetings at the park. Every movement goes through the ledger
with the reason `deal` and the term id as reference. A term can repeat
(`period_ticks`, `periods`): this is how other systems can express a lease
(rent every week) or a job (wages against attendance); see
`agreements.keeping.make_agreement`.

### Making them in conversation

A conversation (§5) offers each adult speaker up to 3 proposals, one per
other adult present, never to someone they already have an open agreement
of the same kind with, and at most one proposal per speaker per
conversation (`max_proposals_per_speaker`). Prices come from the speaker's
belief about the grocery price *P*:

| Offer | When it is offered | Terms | Rule-based weight (*fixed*) |
|---|---|---|---|
| trade | speaker has ≤ 1 food and is hungry (urgency > 0) and can pay | 1 food to the speaker now; `0.9 P` credits back now | `2.5 × urgency` |
| credit | as trade, but the speaker cannot pay | 1 food now; `1.15 P` credits at the handover | `1.8 × urgency × (0.6 + 0.4 risk tolerance) × (1 − 0.7 honesty (1 − ability))`, ability = `min(1, (money + a day's wages if employed) / owed)` |
| promise | the other asked the speaker for food and the speaker has none | 1 food at the handover | `1.5 × willingness + 0.6 (1 − honesty) agreeableness` |
| service | speaker's money need ≥ 0.3, holds fewer portions than promised, knows the other, who can pay | the other pays `0.75 P × 2` now; 2 food at the handover | `0.5 × money need × (0.5 + ambition) × (0.7 + 0.6 (1 − honesty) greed [+ 0.3 greed if reputation-immune])` |
| meeting | speaker's affinity ≥ 0.25, familiarity ≥ 0.15 | both attend the park in the window | `0.15 × affinity × (0.5 + extraversion)` |

urgency = `max(0, (hunger − 40) / 60) + 0.5 if no food` (only when holding
at most 1 portion). The person addressed speaks next and can only **accept**
or **decline**, or, when asked to sell or lend food they have, give a
portion for nothing (the usual food gift, at half its usual weight). The
rule-based speaker weighs accepting with the probability
`sigmoid(2.5 x + 0.4 affinity + kindness − 0.2)` and declining with its
complement, where `x` is the deal's
net worth to them in portions of food at their believed price:

- food received is worth `P (0.6 + 0.8 hunger) (× 1.4 if they have none)`;
  food given costs `P (0.6 + 0.8 hunger)` × 1.6 if they would keep fewer
  than 2, × 1.0 below 5, × 0.8 otherwise;
- credits are worth their face value; paying costs `(1 + 0.6 × money need)`
  per credit;
- something received *later* is discounted by their trust in the proposer
  × `(0.7 + 0.3 risk tolerance)`; something they themselves promise to give
  later costs `(0.3 + 0.7 honesty)` of its value (a dishonest citizen counts
  their own promises as cheap);
- kindness = `0.5 × empathy` when the proposer asks for food and is hungry
  (≥ 60).

For a meeting: `sigmoid(1.2 affinity + 0.5 extraversion + 0.6 social need − 0.5)`.
Someone who cannot hand over what an immediate term asks never accepts.
With a model voicing the conversation, the model chooses the move instead
(DECISION_ENGINE.md §4); the terms are always the engine's.

When a deal is accepted the engine forms it: immediate terms are handed over
together, or the deal **fails** and nothing moves. Both sides remember the
agreement (a `promise` memory with the event reference).

### Meaning it

For every deferred term the engine draws, once, whether the debtor means it:

```
P(sincere) = clamp(0.4 + 0.5 honesty + 0.2 loyalty × max(0, affinity to the other)
                   + 0.15 status desire − 0.3 greed (1 − honesty), 0.03, 0.99)
```

Nobody else can see this; they only see what the debtor does. Insincere
debtors make no plan to keep the promise.

### Keeping it

- **Plans** (Tier 2, DECISION_ENGINE.md §3): from 90 minutes before a
  window, a sincere debtor considers going to the agreed place; the person
  owed a delivery considers going to collect it. A sincere debtor short of
  promised food weighs foraging and buying higher, and one short of
  promised credits weighs working higher.
- **Handover**: a one-off delivery can be handed over whenever debtor and
  beneficiary are within talking distance and awake, from the moment it is
  agreed until the end of its window (a repeating one only in its window).
  The debtor decides at most once an hour, if they have the goods:

  ```
  sincere:   P = clamp(0.75 + 0.25 honesty + 0.1 loyalty + 0.15 status desire
                       − 0.6 greed × need, 0.02, 0.99)
  insincere: P = clamp(0.05 + 0.2 honesty + 0.15 status desire, 0.02, 0.99)
  ```

  need is hunger/100 when handing over food would leave them none (0.3 ×
  hunger/100 otherwise), or their money need for credits.
- **Attendance**: during a window the engine notes who is at the place (a
  debtor counts only if they hold the goods).

At the end of a window each open term is resolved:

| Outcome | When | Effect |
|---|---|---|
| kept | delivered, or (meeting) they were there | the other gains trust `0.06 × (1 − trust)` and affinity 0.05 (half for meetings), remembers it, and for deliveries believes `word:<debtor> = kept`; the debtor gains 2 purpose |
| broken | not delivered, or (meeting) they did not come | the debtor remembers it (guilt scaled by honesty); the other, if they noticed, loses trust `0.15 × t` and affinity `0.12 × t` (half for meetings) with `t = 0.6 + 0.4 (1 − agreeableness)`, forms a grievance and believes `word:<debtor> = broke` |
| lapsed | the debtor came to the handover with the goods, the other never did | the debtor's affinity for the other drops 0.03; no blame |
| void | a party died | nothing |

A broken delivery is always noticed. A missed meeting is noticed only if the
other side came; when neither came, nobody blames anybody.

### Word of mouth

A citizen who believes something about an absent person's word may say so in
conversation (a `word` move, weight `0.35 (0.6 + 0.4 (1 − agreeableness))`
for a broken promise, `0.15 (0.5 + extraversion)` for a kept one), for
`word_days` = 4 days after it happened and up to `word_max_hops` = 2 hops
from the person it happened to. Each listener takes it as hearsay with
provenance (who said it, hops, when it happened); unless they know better
(fresher first-hand knowledge is never overridden) their trust in the person
moves by `−0.1 × trust in the speaker` (broke; affinity −0.04 × trust too)
or `+0.04 × trust in the speaker` (kept).

### The Ring of Gyges

Citizens listed in `reputation_immune` (ids or full names; can change
mid-run) break promises without consequence for how others see them: the
beneficiary's trust and affinity do not change, no grievance or
`word:` belief forms, so nothing spreads. Their own choices leave out what
it would do to their reputation: the status-desire terms above are 0, and
the pull towards selling a service up front gains `0.3 × greed`. The event
is still recorded (`unseen: true`) and counted (`broken_unseen`).

### Metrics

`agreements_made`, `agreements_open`, `deals_declined`, `promises_kept`,
`promises_broken` (deferred terms only), `promise_keep_rate` and
`mean_trust` (mean trust over all relationships with some familiarity).
Each citizen's `trustworthiness` is the mean trust others hold in them,
updated daily.
