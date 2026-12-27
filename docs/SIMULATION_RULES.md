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
  share a surname are family.

Movement:

- 4-directional A* pathfinding. Entering a tile costs: road, paving, doorway 1;
  grass, park 2; field, woodland 3. Building footprints, trees and water are
  impassable.
- Each tick a walking citizen gets 10 movement points (unused points carry over,
  up to 3). Crossing the 20-citizen town takes roughly 4–8 ticks.
- To use a place a citizen must stand at it: a building's door tile, or any
  tile inside an open area (park, square, wilds).

## 3. Citizens

- Identity: UUID, unique name, age 18–74, home, household, generated biography
  and appearance.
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
| Hunger | higher is worse | +1.2 awake, +0.45 asleep; a meal removes 34 |
| Energy | higher is better | −1.05 awake, −0.35 extra while working, +2.4 asleep, +0.4 resting |
| Social | higher is worse | +0.7 × (0.5 + extraversion) while awake and not talking; a conversation removes 22 × (0.6 + 0.4 × quality) |
| Health | higher is better | see below |
| Purpose | higher is better | +0.6 working; −0.12 × (0.5 + ambition) idle (×0.3 if employed) |

Health:

- Hunger ≥ 85 (starving): −0.35 × (0.5 + severity) per tick.
- Energy ≤ 6 (exhausted): −0.15 per tick, and the citizen collapses asleep
  where they stand.
- Otherwise, with hunger < 50 and energy > 25: +0.08 per tick.
- Health 0: the citizen dies. Their money and food stay in their estate (still
  counted in the money supply), and people who knew them form a memory.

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
- Quality = `0.12 + 0.35 × mean agreeableness + 0.25 × mean mutual affinity
  + 0.1 × mean mood − 0.3 × mean aggressiveness + N(0, 0.25)`, clamped −1..1.
- Each side updates **its own** view: familiarity +8% of the remainder,
  affinity + 0.12 × quality × (0.5 + 0.5 × agreeableness), trust
  + 0.04 × quality × (0.5 + empathy).
- Labels derive from the numbers: family; friend (familiarity ≥ 0.25 and
  affinity ≥ 0.35); rival (familiarity ≥ 0.15 and affinity ≤ −0.25);
  acquaintance; stranger.
- Co-workers chat occasionally during shifts.
- Gossip (when the conversation was not an argument): each side, with
  probability 0.3 + 0.4 × extraversion, shares either a recent fact (price,
  stock, opening, wage, wild food) or an opinion about a third person.
  - Facts arrive as hearsay with provenance (who said it, how many hops, when
    it was first observed), lower confidence, and a chance of numeric
    distortion of up to ±15% (more likely for less conscientious listeners).
    Hearsay never overrides fresher knowledge.
  - Opinions shift the listener's affinity towards the third person by
    0.1 × the speaker's opinion × trust in the speaker.
- Food sharing: if one side is hungry (≥ 60) with no food and the other has at
  least 2, the other gives 1 unit with probability
  `0.5 × empathy + 0.35 × affinity + 0.35 if family − 0.3 × greed`.

## 6. Information

Citizens never read the world state. They know what they:

- observe at their location (prices, stock, openings, whether a shop is open,
  wild food, who is nearby),
- read on the notice board in the square,
- hear in conversations,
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
- Workplace friendships and gossip networks form within days.

Future systems (taxation, more goods, housing costs, charity institutions,
loans) are the natural levers for experiments on these dynamics.
