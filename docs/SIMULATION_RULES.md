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
  edge holds the **workshop**. Other blocks hold four 3×3 **houses** each.
  House lots left over (in the last housing block and the unused blocks) are
  **empty lots**: building land where a citizen can found a business (§9).
  Lots are placed without random draws, so the rest of the town is the same
  with or without them.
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
- There can be several businesses of each kind once citizens found their own
  (§9). Everything below applies to each of them; "the farm price" means the
  cheapest open farm's price, and so on.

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
5. Wholesale restocking (between businesses, no travel needed): each farm buys
   raw materials for two days of expected production, then each grocery buys
   food up to 1.25 × its target, each from the cheapest seller that has stock
   (then the next cheapest). Buyers keep one day of payroll in reserve.
6. Wages: cut 5% when cash covers less than 2 days of payroll; raised 5% when
   it covers more than 10 days and yesterday's revenue exceeded wages plus
   purchases.
7. Staffing: lay off the newest hire when cash covers less than a day and wages
   went unpaid; producers lay off a quarter of staff when stock exceeds 3 ×
   target. Open positions when another worker would still leave 5 days of cash
   and (producers) output is below demand or stock is low, or (grocery) sales
   need more staff. A business with no staff and 3 days of one wage always
   opens one position.
8. The notice board in the square is rewritten with every open business's
   openings and wage, every grocery's food price, and the businesses that
   closed in the last three days.

Price caps and a minimum wage can be imposed during a run through
`WorldState.market_rules` (for a future council; see ARCHITECTURE.md §7). Every
price rule above, and the owners' pricing in §9, is clamped to a cap in force;
wages never go below the minimum.

Also daily: wild food (capacity 6 per citizen) regrows 0.8 per citizen; timber
(30 per citizen) regrows 3 per citizen.

### Citizens in the market

- Choosing a shop: citizens consider every grocery they know of (the town's
  founding grocery is known to all; others are learned from the notice board,
  conversation or walking in) and do not believe has closed down. With more
  than one, a dearer shop scores `−1.2 × (price ÷ cheapest believed price − 1)`
  (DECISION_ENGINE.md §3); travel and opening hours count as usual.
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
  or leave (from the second line). Each line also has an addressee (one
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

- With citizen-run businesses (§9, on by default) the richer founders open
  shops and market gardens within days, so food becomes cheaper and more
  shops compete. In the 40-citizen town (seed 7) 9 businesses were founded
  in 180 days and 3 failed; 29 citizens were alive at day 180 against 15
  without businesses. Owners pull ahead: their mean savings were about twice
  other adults' by day 60, and in seed 3 owners ended with nearly all the
  money (other adults about 100 credits each, Gini 0.82) and the town ended
  smaller (12 against 16). In 100-citizen towns (60 days) the result was 58
  against 49 alive (seed 7) and 54 against 54 (seed 11).
- Competition drives prices down towards cost, and cost falls with it because
  short-funded businesses cut wages: over long runs the retail food price
  sinks to a few credits. Founding businesses are exempt from bankruptcy and
  can sit with no staff and no cash once rivals take their customers.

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

## 9. Citizen-run businesses

All numbers are fields of `BusinessesConfig` (`config.businesses`). With
`enabled = False` nobody founds anything and runs are identical to the engine
without this section (a test checks it). Draws use the `business` RNG stream.
Code: `economy/founding.py`, `economy/ownership.py`, `economy/closure.py`.

### Sites

- A business needs a **site**: an empty lot (§2) or **vacant premises** left by
  a business that closed. Each holds one business.
- Building on an empty lot takes `construction_raw_materials` = 20 raw
  materials, bought at its price from the cheapest workshop that has them all,
  and used up (ledger reason `construction`). With no workshop able to supply
  them, lots cannot be built on that day. Vacant premises need no building.
- The building is a 3×3 shop with its door where the lot's entrance was. The
  map changes: those tiles become walls, anyone standing there steps out to
  the door and walks that crossed the plot are re-planned. When a business
  closes, its building stays and becomes vacant premises.

### Deciding to found one

Once a day at 06:00, every adult who does not already own a business, can
reach a free site and could afford one, decides whether to start one today
(DECISION_ENGINE.md §3). They consider the nearest free site (vacant premises
count as 4 ticks nearer) and the kind that appeals most: relevant skill +
opportunity. Affording one means savings of at least the start-up capital
(`capital_grocery` 1,200, `capital_farm` 1,200, `capital_workshop` 900), plus
the building cost on a lot, plus `founder_reserve_days` = 7 days of their own
food money.

A "yes" is a plan for that day. The citizen goes to the site when it suits
them (founding competes with work, meals and sleep like any intention, and
scores lower during their own shift) and founds the business there. The
engine validates it on the spot: still adult, still has the plan, standing on
the site, the site still free, money for the capital and the building, and
building materials still for sale. When two founders reach one site in the
same tick, the tick's priority order decides; the other is turned away. A plan
not carried out by the next morning lapses.

### Founding

In one step, all through the ledger:

1. If the founder has a job, they quit it.
2. The capital moves from the founder to the new business's account
   (`founding_capital`); on a lot, the founder buys the materials and they are
   used up.
3. The business is named after the founder ("Varga's Market Garden",
   "Quarles's Grocer", "Marlow's Joinery"), sells what its kind sells (groceries
   retail food bought wholesale; market gardens grow food like the farm, at
   the same rates; joineries turn timber from the wilds into raw materials) and
   keeps that kind's shift hours. It can have `max_employees` = 4 staff,
   owner included.
4. Opening prices: a grocer marks up the going wholesale food price by
   `retail_markup × (0.75 + 0.5 × greed)` (never under 1.1 × wholesale);
   producers start at the going price of their product. The wage is the mean
   wage the founder believes others pay, × `(1.15 − 0.3 × greed)`.
5. The founder is the business's owner and first worker.

### Running it

The owner works shifts like any employee and is paid the wage when the
business can pay it. Hiring, layoffs, wages, restocking and spoilage follow
§4 for every business, with these differences for owned ones:

- The owner is never fired for missing shifts, never laid off, and does not
  quit through the unpaid-wages rule. An owner's own unpaid wage is owed to
  nobody.
- **Wage arrears**: wages an owned business cannot pay its staff are recorded
  as owed. Each morning it pays arrears back (oldest creditor first) before
  anything else. Arrears owed to someone who has died are written off.
- **Owner investment**: when the business cannot cover a day of payroll, an
  owner whose willingness `0.4 + 0.4 × loyalty + 0.3 × risk tolerance −
  0.4 × greed` is above 0.5 puts in savings to bring it to two days of
  payroll, keeping 7 days of their own food money (`owner_investment`).
- **Pricing** is the owner's daily choice (DECISION_ENGINE.md §3) instead of
  the rule in §4, never below cost (the floors in §4) and within any cap.
- **Owner draws**: after restocking, if no arrears are owed, the owner takes
  `draw_share_base + draw_share_greed × greed` (0.15 + 0.35 × greed) of the
  cash above `draw_reserve_days` = 6 days of payroll (counting one more
  worker while there is room to hire, so the business can grow) plus a
  restock's cost (`owner_draw`).

### Bankruptcy

Each morning, after `grace_days` = 2 days of trading, an owned business is
**insolvent** that day if yesterday it left wages unpaid, or its cash is below
a day of payroll while it lost money, or its cash is below a day of payroll
and it has no stock and sold nothing, or it is **dormant**: nobody works there
and it sold nothing (for example after its owner died and the heir has a job
elsewhere). After `bankruptcy_after_days` = 3
insolvent days in a row it is wound down. The town's founding businesses are
exempt unless `founding_businesses_can_fail` is set.

The wind-down, each step a recorded transaction or event:

1. Staff are laid off (the owner just stops working there).
2. Stock is sold off at `liquidation_price_factor` = half the going wholesale
   price: food to open groceries, raw materials to open farms, as far as each
   can pay (keeping a day of payroll). What nobody buys goes to the owner.
3. Cash pays wage arrears first, shared out in proportion if it falls short;
   the shortfall is written off. Whatever is left goes to the owner.
4. The business closes (it stays in the records with its history) and its
   building becomes vacant premises. The notice board lists the closure for
   three days; people who go there see it is gone.
5. A bankrupt owner remembers it, their mood drops by 0.3 and their count of
   failed ventures goes up (which weighs on any later decision to try again).

### Owners who die

A dead owner's business passes to their heir in the estate order of §8:
partner, else the oldest adult child, else the oldest adult housemate. The
heir owns it and takes draws; an heir without a job comes to work there, one
with a job keeps it and the business hires as usual. With no heir
it is wound down as above, and the proceeds become part of the estate.

### Metrics

`businesses` (open), `owned_businesses`, `groceries`, `businesses_founded`,
`bankruptcies`, `business_closures`, `owners`, `owner_mean_balance`,
`nonowner_mean_balance` (other adults), `owned_business_money` and
`food_price_min` (the cheapest open grocery; `food_price` stays the town's
founding grocery's price).
