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
- A simulated day begins at 06:00. Daily rules (§7) run once on the first
  tick starting at or after 06:00, including when a tick spans dawn.
- Night is 22:00–06:00 (*fixed*, `agents/utility.py`).

## 2. The town

Generated from the seed (`world/generation.py`):

- A grid of road blocks. The central block is the **town square** (with the
  notice board), beside it the **grocery** and the **park**. A block on the west
  edge holds the **workshop**. Other blocks hold four 3×3 **houses** each.
  House lots left over (in the last housing block and the unused blocks) are
  **empty lots**: building land where a citizen can found a business (§11).
  Lots are placed without random draws, so the rest of the town is the same
  with or without them.
- West of town: **the Old Wood** (woodland, trees, a pond): wild food and
  timber. East of town: **farm fields** with the **barn** on the east road.
- Houses: `ceil(population / 3)` for the founders, plus
  `ceil(that × 0.25)` empty houses when the housing market is on (§10).
  Each holds up to 3 adults. Housemates who share a surname are family.
  House capacity counts adults only: children born into a house live there
  even when it is full, which makes the house count as crowded (§8).

Movement:

- 4-directional A* pathfinding. Entering a tile costs: road, paving, doorway 1;
  grass, park 2; field, woodland 3. Building footprints, trees and water are
  impassable.
- Each tick a walking citizen gets 10 movement points (unused points carry over,
  up to 3). Crossing the 20-citizen town takes roughly 4–8 ticks.
- To use a place a citizen must stand at it: a building's door tile, or any
  tile inside an open area (park, square, wilds).

## 3. Citizens

- Identity: UUID, unique name, age (founders 18–74), sex, home, household,
  generated biography and appearance. Founders get a birth date spread through
  their year of age; citizens born during the run are described in §8.
- Sex: female or male, set when a citizen is created and never changed. Every
  founder, newcomer and newborn is female or male at even odds (50%), except a
  founder whose sex was picked on the start page (below). These draws use their
  own `sex` RNG stream, so picking one founder's sex changes nobody else's.
  Women and men have first names from two lists of 40 (`agents/names.py`).
  Sex decides who can have a child with whom, who carries it and until what
  age (§8), and the words used for them (woman or man, girl or boy, she or he).
  It changes no skill, trait, need (other than in pregnancy), wage or choice.
  Towns saved before sexes existed get one from the first name, or, for a name
  on neither list, from the id. Partners, and two people with a child together,
  are made a woman and a man all the same, so that no couple stops being able to
  have children; as few people as possible get a sex their name does not suggest.
- Chosen names, ages and sexes (optional, `founders` in the config): the start
  page can set the first name, last name, age (18–100) and sex of any founder, by
  their place in the list. Whatever is left out stays as the seed draws it. The
  draws are made either way, so a choice for one person changes nobody else's
  name, character, home or luck at the start. A founder given the other sex gets
  the first name at the same place on the other list. A drawn name that somebody picked for another person
  gives way to the next one on the list. Housemates with the same last name are
  family, picked or drawn. Founders are always adults: a child would have no
  parents in town.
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
| Hunger | higher is worse | +1.2 awake, +0.45 asleep (×0.5 infants, ×0.7 children, ×0.9 adolescents, ×1.1 a woman expecting a child); a meal removes 34 |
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
  never destroyed. Every later movement is a recorded transfer. The one
  exception is what a newcomer brings to town in an experiment (§21), which is
  added to genesis under its own reason.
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
  (§11). Everything below applies to each of them; "the farm price" means the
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
6. Wages follow recent profit (`profit = 0.8 × profit + 0.2 × (yesterday's
   revenue − wages − purchases)`): cut 5% when cash covers less than 2 days of
   payroll, or when recent profit is negative and somebody works there; raised
   5% when cash covers more than 10 days and recent profit is positive. They
   never fall below the minimum wage (§9).
7. Staffing: lay off the newest hire when cash covers less than a day and wages
   went unpaid; producers lay off a quarter of staff when stock exceeds 3 ×
   target. Open positions when another worker would still leave 5 days of cash
   and (producers) output is below demand or stock is low, or (grocery) sales
   need more staff. A business with no staff and 3 days of one wage always
   opens one position.
8. The notice board in the square is rewritten with every open business's
   openings and wage, every grocery's food price, and the businesses that
   closed in the last three days.

A council's price cap and minimum wage (§9) apply to every price and wage
rule above, and to the owners' own pricing in §11 (`market.clamp_price` and
`market.wage_floor` are the one place both pass through).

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
  The shop checks for an awake employee on site during shift hours at the
  moment of sale, after movement, sleep and resignations for that tick.
- Foraging in the wilds gathers 0.3 food per tick while wild food lasts.
- Applying for a job: everyone who applies to the same business in the same tick
  is ranked by relevant skill; ties follow the tick's priority order. The
  business hires while it has openings; the rest are turned away.
- Quitting is always allowed.

## 5. Social interaction

- Two citizens can talk when they are in the same place or within 2 tiles in
  the open, both awake, and neither has talked this tick.
- **Languages.** Everyone speaks language 0 unless an experiment splits the
  town (Tower of Babel, §16). Citizens with different languages never hold a
  conversation: no chats in the open, at work or at home, no group joins,
  so no news, deals or new attachment pass between them. Handing over
  something promised before the split (§12) also takes a conversation, so
  that promise breaks when its time runs out. Children speak their first
  parent's language.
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
  how someone absent kept or broke their word (all three in §12), pass on
  something experience taught them (with advice on, §22), or leave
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

Model decisions and dialogue share the daily and lifetime spending limits.
When a decision cannot fit the remaining budget, the citizen uses Tier 2.
When a line cannot fit its conversation's allocation, the rule-based speaker
supplies it. See `DECISION_ENGINE.md` §4 for the accounting rules.

## 6. Information

Citizens choose intentions from personal observations. Their sources include

- observations at their location (prices, stock, openings, whether a shop is open,
  wild food, who is nearby),
- notices they read on the board in the square,
- conversations (shared facts and opinions, with who said them),
- initial knowledge (home, employer, the grocery's starting price).

Beliefs keep their source and confidence; memories fade (see
`DECISION_ENGINE.md` §6). A citizen can walk to the grocery expecting food at a
price that changed yesterday, and find it empty.

The public map includes the square, park, woods and founding grocery.
Standard trading hours are public. People know their own shift, plans,
agreements and commitments. A creditor cannot see whether a debtor meant
a promise. Crowds count only at the citizen's current venue and exclude the
citizen. A friend's last known whereabouts can guide a visit for eight ticks.

If a price or wage is missing, citizens estimate it with the run's starting
retail food price or starting wage. They need a positive report to apply for
a job. A shop closure can remain unknown until a visit or a notice.
A filled vacancy can also become known through conversation. The same applies to grocers
tracking rivals. Farm workers learn about raw material shortages on site.
A planned business site can be claimed in the meantime. The engine checks
the claim on arrival and the losing founder abandons that site.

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

- With citizen-run businesses, the council and housing all on (seed 7, 40
  citizens), 25 businesses were founded and 14 closed in 60 days, food stayed
  cheap (15–24 credits) and 32 citizens were alive at day 60, against 5 with
  businesses switched off (where most starved around day 30). The figures
  below were measured before the council and housing existed.
- With citizen-run businesses (§11, on by default) the richer founders open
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
- Shops run out of cash before farms run out of food. Pay used to rise on any
  good day while a business was rich, so the founding grocery spent its
  savings on wages, could no longer buy stock, and people starved beside full
  farms and with money in hand. Wages now follow recent profit (§4). Over
  sixteen 40-citizen towns and 60 days (`punishment_from_the_start`, fine
  only, seeds 1–16), against the old rule: 20 starved in 1 town instead of 41
  in 6, the grocery ended nearly out of cash (under 200 credits) in 6 towns
  instead of 14, and 16.4 citizens had jobs instead of 12.1. Pay is lower:
  5.8 a tick on average at day 20 instead of 10.4, and in towns without a
  minimum wage it can sink to 1. All 6 groceries that still ran out were in
  towns whose council had set a minimum wage, which stops pay from following
  losses. The figures elsewhere in this section were measured before this
  change.
- With the housing market on (§10), the 360-day run of 40 citizens (seed 7)
  follows the same starvation-driven decline (20 starved, 7 alive at the end,
  against 19 and 11 without it). Along the way 23 households were evicted,
  17 people slept rough for a while, 33 houses changed hands and 77 leases
  were signed; by day 210 nobody was renting any more, because the surviving
  citizens owned, inherited or claimed the houses they lived in. In the
  100-citizen benchmark rents moved little (30 to 32 a day) and the market
  had no empty house left by day 30.
- Promises and deals (§12) are made several times a day. The figures in this
  paragraph were measured before businesses, housing and the council
  existed. In the 100-citizen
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
- With everything on (40 citizens, 90 days), most towns pass a food price
  cap around day 20 and tighten it to about 18 by day 30, below what farms
  charge, so shops cannot restock. When council members judged the cap
  only by the founding grocery's shelves, agreements kept the cap in force
  (hungry citizens bought food from each other and stopped finding that
  shop empty) and the whole town starved in 6 of 8 seeds, against 2 of 8
  without agreements. Members now count empty shelves at every shop they
  know of, and their own hunger (§9). After that change, over seeds 1–8:
  the cap was repealed within days of the shelves emptying; the whole town
  starved in 1 run with agreements and none without; on average 16.9 of 40
  citizens were alive at day 90 with agreements and 19.0 without. The
  remaining deaths come from other dynamics (an unstaffed founding grocery,
  a rising minimum wage, the founding farm holding stock at a price shops
  cannot pay). With the council off, agreements made no difference to
  survival (140 alive in both cases over seeds 7, 1, 2 and 8).

- Goals (§13) shift what citizens spend their time on more than how the town
  fares. Over six 40-citizen towns and 40 days (seeds 1, 2, 3, 5, 7, 8), with
  goals against without: nobody starved either way, friendships 532 against
  458, employed 16.0 against 14.5, bankruptcies 4.3 against 7.8, average
  hunger 52 against 50, and mood slightly lower (0.28 against 0.33). Six towns
  are too few to settle the smaller differences. Most food and friendship
  goals are reached (93% and 87% of those that ended). With most of the town
  unemployed, 88% of the goals to find a job end in giving up, and the
  jobless lose purpose each time. Councils form later, because goals compete
  with signing drives and going to meetings: over seeds 1–8 the first meeting
  came on day 11.5 on average, against 8.3. The figures above this paragraph
  were measured before goals existed.

- Plans (§14) make citizens steadier more than richer. Over eight 40-citizen
  towns and 25 days (seeds 1–8), with plans against goals alone: nobody
  starved either way, and in every town fewer goals were given up (67 against
  94 on average). Part of that is by design, since people give a plan time to
  work. Councils met earlier in seven of the eight (day 8.3 against 11.5):
  goals pull less while their next step is for later, which leaves time for
  civic life. Employment (18.1 against 17.5), friendships (248 against 257),
  bankruptcies (1.6 against 2.1) and mood (0.37 against 0.34) differ by no
  more than chance could explain. The goals paragraph above was measured
  without plans.

- Learning from experience (§15) changes what individuals do, not how the
  town fares. Over eight 30-citizen towns and 12 days (seeds 1–8), insights
  with their usual influence against insights without any: average hunger
  (38.4 against 38.2), unemployment (55% both), mood (0.40 both) and food
  eaten were the same, and friendships (50 against 46) differ by no more than
  chance could explain. Nor do people waste fewer trips overall: over six
  40-citizen towns and 10 days (seeds 1, 2, 3, 5, 7, 11), 94% of job
  applications failed and 6 to 7% of shopping trips came to nothing either
  way. Work is refused because openings are scarce, not because people ask in
  the wrong place, and with one or two shops there is little to choose
  between. Expect learning to matter more as the town offers more choices.

Future systems (taxation, more goods, charity institutions,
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
  children, siblings), and only between a woman and a man unless
  `same_sex_partners` is on (off by default; a checkbox on the start page). Children never gain attachment and cannot be proposed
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
  more room for another adult (the mover's own minor children come along);
  with the housing market on, a house one of them owns comes first, and
  nobody moves in with a partner who sleeps rough.
  If neither has room they live apart and try again each day.
- **Separation**: a partnership ends when either side's attachment falls below
  0.1 or their affinity below −0.1. Former partners keep their homes; with
  the housing market on (§10), a former partner living in the same house wants
  to move out. A partner's death ends it too.
- Housemates at home and awake (idle, resting or eating) talk with chance
  `0.05 × (0.5 + extraversion)` per tick, using the usual conversation rules.

### Children

- A couple can conceive only when they are a woman and a man, she is 18–45
  (`fertile_age_max`) and he is 18–60 (`male_fertile_age_max`), neither is
  already expecting, their youngest child is at least 1.5 years old, and
  **both** decide that day that they want a child (DECISION_ENGINE.md §3,
  family planning). Two partners of the same sex never conceive. Conception
  then happens with a daily chance equal to a yearly 85%. In the family-planning
  utility, `time_left` counts the woman's remaining fertile years.
- The mother carries the child: the pregnancy names her, is kept at her home,
  and her hunger rises 1.1 times as fast (`pregnancy_hunger_factor`) until the
  birth. If she dies before it is due, the child is lost with her (a
  *pregnancy lost* event); if the father dies, the child is still born.
- Birth comes 0.75 years later (9 days by default), at day start. The newborn
  is a girl or a boy (§3), starts with no money and no food (nothing is
  created), lives in the mother's house, takes one parent's surname, gets a
  first name for their sex, and is linked as family to parents, siblings and
  grandparents.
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

By sex: `female` and `male` (living people of all ages), `female_adults`,
`male_adults`, `female_deaths`, `male_deaths`, `girls_born`, `boys_born`,
`female_mean_age`, `male_mean_age`, `female_mean_balance`,
`male_mean_balance`, `female_unemployment_rate` and `male_unemployment_rate`
(adults; guards count as working).

## 9. Institutions and government

All numbers are fields of `InstitutionsConfig` (`config.institutions`), except
the law formulas (`institutions/rules.py`). Code: `institutions/civics.py`.
Draws use the `civics` RNG stream.

Nothing creates a government by itself. The town starts with none; the
engine only offers citizens civic actions and enforces what they decide.

- `enabled = False` removes the system: no civic views, candidates or draws.
- `founding_allowed = False` keeps everything else but nobody can found a
  council. Because civic draws have their own stream, such a run is identical
  to one with the system switched off (tested).
- `ruler` = `philosopher_king` or `citizen` installs a council at the start
  that decides by decree (experiments, see below).
- `founding_laws` lists laws every council has from the day it is founded, without
  a vote (experiments). Members can change or repeal them like any other law.
- Presets: `--government free|forbidden|off|philosopher_king|ruler` on the
  CLI, `"government"` in `POST /api/simulations`.

### Civic views (daily, 06:00)

Every adult decides whether they want a council:
`P(supports) = sigmoid(Σ factors / 0.25)`, drawn daily and stored with its
factors as the citizen's `civic` view.

| Factor | Value |
|---|---|
| baseline | −0.7 |
| grievance | 0.9 × g, where g = 0.4 × money need + 0.3 × max(0, (hunger − 40) / 60) + 0.2 if unemployed a day or more + 0.1 × min(1, unpaid ticks / 16) |
| status | 0.3 × status desire |
| civic duty | 0.2 × conscientiousness |
| sociability | 0.12 × extraversion |
| compassion | 0.15 × empathy |
| distrust | −0.3 × (1 − agreeableness) |
| self-interest | −0.45 × greed × (1 − money need) |
| approval (known council) | 0.2 × r, where r = Σ over the laws they *believe* are in force of their support for that law (each clipped to ±1) |
| stake (known council) | 0.5 × min(1, \|r\|): anyone the laws touch, for good or ill, wants a say |
| friends inside | 0.3 × share of their friends, family and partner they believe are members |
| member / leader | +0.1 / +0.4 |
| experience (advice on, §22) | 0.4 × value × confidence of what they learned about the council |

A visit to the square reveals the organiser of a drive and whether familiar
friends, partners and family appear on the council roster. Members know their
own rights, leadership role and meeting schedule. Citizens judge laws by
the last terms they learned, even after an unseen repeal. A poor-relief
notice quotes the payment alone, so citizens estimate its eligibility
threshold at nine meals at their believed food price.

Members whose probability falls below `leave_below` (0.15) leave.

### Founding

- An adult who supports a council today and knows of no council or active
  drive may choose (Tier 2) to go to the town square between 08:00 and
  19:00 and start a **founding drive**: conviction `1.2 × (p − 0.5)`,
  initiative `0.4 × mean(ambition, status desire, extraversion)`, effort
  `−0.55`, plus travel. One drive per citizen every 4 days
  (`organise_cooldown_days`).
- The drive needs `max(3, ceil(0.1 × adults))` signatures within 3 days
  (`min_founders`, `founders_share`, `drive_days`), or it lapses. It is posted
  on the notice board, seen by anyone at the square and passed on in
  conversation like other facts (beliefs `drive:<id>`). A visit corrects
  stale reports. Reports also expire after the configured drive duration
  from the original report. The engine checks actual drives and signatures
  at the square.
- Supporters who know of the drive may go and sign: conviction
  `1.0 × (p − 0.4)`, liking for the organiser `0.35 × affinity`, effort
  `−0.35`. Two citizens trying to found one in the same tick: the first in
  the tick's priority order starts the drive, the second signs it.
- At the last signature the council is founded with the signers as members;
  the founders remember it.
- Once there is a council, supporters who know of it may join at the square
  (conviction `0.9 × (p − 0.45)`, friends inside, effort `−0.4`). One council
  per town; minors can neither sign nor join.

### Meetings

- Daily at 18:00 (`meeting_minute`) at the square. From two hours before,
  members may choose to attend: duty `0.25 + 0.35 × conscientiousness`,
  grievance `0.4 × g`, stake `0.6 ×` their stake factor, status `0.25 ×
  status desire`, leader `0.35`, election due `0.2 × ambition`, fatigue
  `−0.6 (1 − e)²`, hunger `−0.7 h²`, effort `−0.25`, plus travel. Members
  present and awake at 18:00 attend; nobody else counts.
- Quorum: `max(2, ceil(0.3 × members))` (`quorum_share`). Without it the
  meeting fails.
- **Elections** when there is no leader or the term (10 days, `term_days`)
  is over. Candidates: attendees with `0.5 × ambition + 0.5 × status desire +
  0.15 × extraversion ≥ 0.55`, and the incumbent; if nobody stands, the most
  willing attendee. Each attendee votes for the candidate with the highest
  `affinity + 0.5 × (trust − 0.5) + 0.3 × familiarity` (`0.3 + 0.4 × status
  desire` for themselves, `+0.1 × loyalty` for the incumbent) plus noise
  N(0, 0.12). Most votes wins; ties go to the earlier attendee in the tick's
  priority order.
- **Agenda**: each attendee finds the option they support most (every law
  type, each with the variants they would propose from their own beliefs, a
  change to a law in force, or its repeal; options rejected in the last 3
  days and laws younger than 5 days, `revisit_days`, are left out). Those
  whose best support exceeds 0.2 (`propose_threshold`) want to table it; one
  is drawn, weighted by `support × (0.5 + 0.5 × extraversion + 0.5 ×
  ambition)`, doubled for the leader. One proposal per meeting
  (`proposals_per_meeting`).
- **Votes**: each attendee's support for the proposal, `+0.2 × affinity to
  the proposer`, plus noise N(0, 0.12): yes above 0.03, no below −0.03,
  abstain between. The proposer votes yes. It passes with more than half the
  votes cast (`pass_share`).
- Laws that pass take effect at once; attendees learn the laws in force and
  the treasury. Members use the last treasury balance they heard between
  meetings. The meeting also announces the population for sizing food aid.
  Laws are posted on the notice board (`law:<council>:<type>`
  beliefs) and spread in conversation; income-tax payers learn of the tax when
  it is deducted. Citizens judge laws as they *believe* them to be.

### Laws and how they are enforced

A citizen's **support** for a law is the sum of named factors. A personal
gain or loss of credits per day counts as
`1.5 × (0.5 + money need) × credits / believed daily food cost`, so the same
sum weighs more for the poor. All prices and wages are what the citizen
believes.

| Law | Proposed variants | Support factors | Enforcement |
|---|---|---|---|
| Food tax | 5, 10, 20% | own food bill (half the tax passed on in prices), solidarity, funds my aid | at 06:00 the grocery pays the rate × yesterday's revenue into the treasury (as much as it has) |
| Income tax | 5, 10, 20% | own tax bill (rate × wage income), solidarity, funds my aid | at 06:00 every citizen pays the rate × yesterday's wage income (as much as they have) |
| Price cap | 90% and 80% of the food price they believe | cheaper food (saving × meals a day, × `1 − 0.7 × empty`), shortage risk (`−0.8 × prudence × cut − 0.5` once they know of empty shelves), empty shelves (`−1.2 × empty × (0.4 + hunger) × (0.5 + 0.5 × prudence)`, so empty shops and their own hunger turn them towards repealing a cap), job risk for grocery staff, fairness. `empty` is the share of the shops they know of that they believe are out of food (seen, found when buying, or heard in conversation, within two days) | the grocery's daily price rule may not go above the cap; applied at once when passed |
| Minimum wage | the best wage they know of + 1 or + 3 | own wage (employed: the raise × shift; unemployed: 0.2 × that if they know of an opening, else nothing), job risk (`−0.8`, unemployed `−1.6`, `−2.4` with no opening known, × prudence × relative raise), fairness | no business's daily wage rule may go below it; applied at once |
| Poor relief | 1 or 2 days of food (3 meals) a day, for adults with under 3 days' worth | own relief, compassion, funding (doubted by the conscientious when no tax is known and the treasury is low), tax payer (greedy, not needy) | at 06:00 the treasury pays the amount to each eligible adult, poorest first, until it runs out |
| Food aid | a meal a day for up to a sixth or a third of the town | own meals, compassion, funding, tax payer | at 06:00 the treasury buys food from the farm (or, if it has none, the grocery) and hands one meal to each citizen without food, hungriest first |

With `prudence = 0.3 + 0.4 × conscientiousness + 0.3 × (1 − risk
tolerance)`, `solidarity = (0.3 × empathy + 0.1 × agreeableness − 0.3 ×
greed − 0.05) × rate / 10` (× 0.4 when no aid law is known) and `compassion
= 0.35 × empathy + 0.1 × agreeableness − 0.15 × greed − 0.08`. "Funds my
aid": citizens who expect aid from a law they believe in want the taxes that
pay for it, `personal(0.4 × expected aid × min(1, rate / 10))`, halved when
the treasury they know of could already pay a day of it.

Where people can steal there are three more laws: fines for theft, town guards
and leniency for the hungry (§18).

Taxes are collected before aid is paid. Every movement goes through the
ledger with a named reason (`food_tax`, `income_tax`, `poor_relief`,
`food_aid_purchase`, `food_aid`); the treasury is an ordinary account
holder, included in every conservation check. The treasury starts empty: a
council has only the money it raises.

### Decree (config-assigned rulers)

- `philosopher_king`: the adult with the highest mean of wisdom
  (openness, conscientiousness, curiosity) and benevolence (empathy,
  honesty, agreeableness); `citizen`: the founding citizen at `ruler_index`.
- The ruler is the council's only member; it takes no members and holds no
  elections. Each day at the meeting hour the ruler hears every adult's
  support for each option and weighs it against their own:
  `support = (1 − b) × own + b × mean(everyone else's)`, with `b` the ruler's
  benevolence. Above the proposal threshold, the best option is decreed.
- When the ruler dies the council switches to majority rule and opens to
  members.

### What emerges in the default world

In the hungry, jobless default towns (half the adults unemployed by day 2),
councils are usually founded within the first week; drives also lapse.
Unemployed citizens have the most grievance and free evenings, so they
dominate meetings. In the 40-citizen trial runs (seeds 7 and 42) their
councils passed poor relief, income and food taxes, food aid and a price cap,
tightened the cap until the grocery could not stock its shelves, repealed it
once members had found the shelves empty, and voted down repeals of the
income tax pushed by the few employed members; minimum wages were proposed
and both passed and failed.

In the 100-citizen 30-day benchmark (seed 7) the council and a philosopher
king both lowered inequality (Gini 0.70 and 0.62 against 0.76 with no
government) but left fewer people in work when the wild food ran out (5 and
1 employed against 20). The README has the table. Nothing here is a target:
these are results of the rules above and are worth reading before using
councils in experiments.

## 10. Housing

All numbers are fields of `HousingConfig` (`config.housing`).
`enabled = False` turns the market off; runs are then identical to the engine
without it. Draws use the `housing` RNG stream. Code: `housing/`.

### Ownership

- Every house has one owner, recorded with its full title history
  (founding, sale, inheritance). Houses are never created or destroyed, so
  they are not ledger resources; every credit paid for a house still moves
  through the ledger.
- At the start, each occupied house is owned by its wealthiest adult
  resident with chance `owner_occupier_share` = 0.5, otherwise by a landlord
  among the other founders drawn in proportion to wealth. The empty houses go
  to founders drawn the same way. Every house starts valued at
  `initial_house_price` = 2,400 and asking `initial_rent_per_day` = 30.
- **Tenure** follows from who lives where: an *owner* lives in a house they
  own; *household* members live rent-free with an owner (or are minors);
  *tenants* are the adults of a house whose owner lives elsewhere; people
  with no house are *homeless* and sleep rough in the park.

### Leases and rent

- A house whose owner does not live there and that has adult residents has
  one lease. The tenants are all its adults; the landlord is the owner, so a
  lease passes with the house when it is sold or inherited. When the owner
  moves out, the adults who stay become tenants; when the owner moves back
  in, or the last adult leaves, the lease ends.
- Rent falls due every `rent_period_days` = 7 (the founding leases' rent days
  are spread over the first week). The tenants pay together: each pays an
  equal share from money above `rent_food_reserve_days` = 2 days of their own
  food costs, then whoever has money left covers the rest. Rent goes to the
  owner (ledger reason `rent`), or to their estate if they have died.
- What cannot be paid becomes **arrears** and a missed payment. Paying in
  full clears both. After `missed_payments_before_eviction` = 2 short
  payments in a row the landlord decides whether to evict, with chance
  `0.35 + 0.5 × (1 − empathy) + 0.3 × greed − 0.4 × max(0, mean affinity to
  the tenants)` (clamped 0.05–0.95; an estate always evicts). Evicted
  households leave that day and their arrears are written off (debt is not
  modelled yet). Each household first asks family: a relative whose house has
  room takes them in with chance `0.35 + 0.45 × empathy + 0.35 × affinity −
  0.25 × greed`; otherwise they sleep rough.
- **Sleeping rough**: sleep recovers energy at `rough_sleep_energy_factor` =
  0.7 of the normal rate and costs `rough_sleep_health_loss` = 0.03 health per
  tick asleep.

### The market, each day at 06:00

After the economy's daily rules and the demographic ones, in this order:

1. Rent that is due is paid or missed; evictions (above).
2. **Landlords' rules.** An empty house's asking rent rises 5% when more
   households looked for a place yesterday than there were empty houses, and
   falls 5% a day once it has stood empty two days (never below
   `min_rent_per_day` = 5). A house for sale loses 3% of its asking price each
   day unsold (never below `min_house_price` = 600). An owner lists an empty
   house for sale after `vacant_days_before_sale` = 14 days empty if short of
   money (money need > 0.3), or after twice that anyway. An owner with money
   need ≥ 0.8 sells a house they do not live in; one with money need ≥ 0.95,
   no food and only their home sells their home and stays on as a tenant of
   the buyer. An estate with no heirs sells its houses.
3. **Households decide** whether to look for another place, and those who
   look try to rent, buy or claim (DECISION_ENGINE.md §3, housing decisions).
   Moving needs no travel. Renting needs the first period's rent upfront from
   money above the food reserve, unless the house has stood empty for
   `upfront_waived_after_days` = 7 days (the rent is then first due a period
   after moving in); buying needs the price from money above
   `purchase_reserve_days` = 5 days of food costs; claiming an abandoned house
   (below) costs nothing. The whole household moves:
   a cohabiting partner and their minor children, and any other minors who
   would be left with no adult.
4. Wealthy adults may buy a house to let (sitting tenants stay and rent from
   the new owner).
5. Every empty house (to let) and every house for sale is posted on the
   notice board.

### Information

Listings are known only from the notice board (beliefs `rent:<house>`,
`sale:<house>` and `free:<house>`), from conversation (listings are shareable facts, §5) and
from trying a house. A citizen can set out to rent a house that was let
yesterday; they learn it is taken and try their next option. People looking
for a place who know of nothing they can take are drawn to the notice board.

### Death and estates

A dead owner's houses pass to their heirs (the same heirs as their money,
§8), one house each in turn, recorded as inheritance. With no heirs (or
inheritance off), a house that adults live in passes to its first adult
resident (recorded as possession); an empty one stays with the estate, which
puts it up for sale, and it is posted on the board as **abandoned**
(belief `free:<house>`): anyone who knows of it may move in and claim it
(recorded as claimed). People sleeping rough are not each other's housemates
for inheritance.

### Runtime rules and hooks

`HousingRules` in the world state holds a rent cap (`rent_cap_per_day`,
none by default) and whether evictions are allowed. They start from the
config and can be changed during a run with `housing.rules.set_rent_cap` and
`set_evictions` (for a council, or an experiment's intervention). A cap
lowers asking rents at once and agreed rents on their next rent day.

### Metrics

`houses`, `vacant_houses`, `rented_houses`, `houses_for_sale`,
`homeowners`, `tenants`, `household_members`, `homeless`,
`home_ownership_rate`, `landlords`, `mean_rent`, `mean_asking_rent`,
`mean_house_value`, `rent_arrears`, `rent_paid_today`, `rent_paid_total`,
`evictions`, `house_sales` and `gini_net_worth` (money plus the value of
houses owned). `households` counts each person sleeping rough as their own
household.

### Invariants

Every house has exactly one property record and an owner who exists; the
title history ends with the current owner; a house has a lease exactly when
adults live there and its owner does not; no negative rents or arrears; no
asking rent above the cap; every citizen lives in a house or sleeps rough in
the park.

## 11. Citizen-run businesses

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

## 12. Promises, deals and appointments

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
| credit | as trade, but the speaker cannot pay | 1 food now; `1.15 P` credits at the handover | `1.8 × urgency × (0.6 + 0.4 risk tolerance) × (1 − 0.7 honesty (1 − ability))`, ability = `min(1, (money + a day's expected wages if employed) / owed)` |
| promise | the other asked the speaker for food and the speaker has none | 1 food at the handover | `1.5 × willingness + 0.6 (1 − honesty) agreeableness` |
| service | speaker's money need ≥ 0.3, holds fewer portions than promised, knows the other | the other pays `0.75 P × 2` now; 2 food at the handover | `0.5 × money need × (0.5 + ambition) × (0.7 + 0.6 (1 − honesty) greed [+ 0.3 greed if reputation-immune])` |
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
- kindness = `0.5 × empathy` when the proposer asks for food and is visibly
  starving (hunger ≥ 80).

A speaker can pitch a service without knowing the listener's balance.
The listener weighs the offer against their own holdings. Immediate
transfers must still succeed for the agreement to form.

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

## 13. Goals

All numbers are fields of `GoalsConfig` (`config.goals`), except those marked
*fixed* (`agents/goals.py`). `enabled = False` turns the section off; runs are
then identical to the engine without it. `influence` (1) scales how strongly
goals weigh on decisions; at 0 citizens hold goals that change no choice.
Draws use the `goals` RNG stream.

A goal is something a citizen sets out to do and keeps until it is reached or
given up. A citizen pursues at most `max_active` = 3 at once, one of each
kind, of which at most `max_long_term` = 1 is long-term.

| Goal | Open to | Reached when | Progress (what they know) |
|---|---|---|---|
| find work | unemployed adults | they have a job or a business | 40% while they know of an opening |
| secure food | adults holding less than half their larder (`6 + 3 × dependent children` portions) | the larder is full | portions held |
| make friends | everyone but infants | one more friend than now (two if extraversion > 0.6) | how close the nearest other person is to a friend |
| build savings (long) | adults | balance reaches the target: half as much again, at least a week of food money more, rounded up to 100 | money saved since they began |
| own a home (long) | adults without a house of their own or their partner's | they own one | balance ÷ (cheapest price they believe + the buyer's reserve), at most 95% |
| start a business (long) | adults without one | they own one | balance ÷ (cheapest start-up capital + the founder's reserve), at most 95% |

Nobody sets out for a home or a business with less than 10% of what they think
it costs (*fixed*).

### Taking one on (daily, 06:00)

For each kind open to them, `P(yes) = sigmoid(Σ factors / 0.15)`
(`adoption_temperature`). The most appealing come first if there is not room
for all. The factors are *fixed* and stored on the goal:

| Goal | Factors |
|---|---|
| find work | `−0.1`, money need `0.5 ×`, ambition `0.3 ×`, lack of purpose `0.3 ×` |
| secure food | `−0.2`, shortage `0.6 × (1 − food / larder)`, hunger `0.3 ×`, conscientiousness `0.3 ×`, `0.1` per child (up to 3) |
| make friends | `−0.5`, loneliness `0.7 ×`, extraversion `0.4 ×`, `−0.12` per friend (up to 5) |
| build savings | `−0.95`, greed `0.4 ×`, ambition `0.25 ×`, conscientiousness `0.25 ×`, money need `0.2 ×` |
| own a home | `−0.75`, ambition `0.25 ×`, status desire `0.3 ×`, conscientiousness `0.2 ×`, `0.1` per child (up to 3), homeless `0.4`, money need `−0.3 ×` |
| start a business | `−0.8`, ambition `0.5 ×`, risk `0.3 × (risk tolerance − 0.5)`, status desire `0.2 ×`, unemployed `0.1`, `−0.3` per earlier bankruptcy, money need `−0.3 ×` |

Long-term goals also lose `max(0, hunger / 100 − 0.5)`.

### Commitment

A goal starts with commitment 0.6 (`initial_commitment`). Every later morning:

- **headway**: progress is past its best morning so far (by more than 0.5
  points, *fixed*): commitment `+0.1` (`commitment_gain`), up to 1. Earning
  back lost ground does not count.
- **no headway**: commitment `−0.08 × (1.5 − mean(patience,
  conscientiousness))` (`commitment_loss`).

Below 0.2 (`abandon_below`) the goal is **given up**, and the citizen leaves
that kind of goal alone for `cooldown_days` = 4. Without a plan, a goal that
never moves lasts six days for an average person, four for the most fickle and
eleven for the most dogged. Following a plan spares half the loss (§14).

A goal is **reached** as soon as the citizen notices, which is the next time
they decide what to do (or the next morning).

Reaching a goal adds 8 purpose, giving one up takes 8 away (`purpose_change`).
Both leave a memory. The last `history_kept` = 8 finished goals stay on record.

### What goals change

- Each Tier 2 decision: a named factor on the options that serve the goal
  (DECISION_ENGINE.md §3).
- The daily decisions to start a business and to move house, and how a
  household ranks buying (DECISION_ENGINE.md §3).
- Tier 3: the model reads the citizen's goals with their progress.
- What citizens plan for the days ahead (§14).

### Metrics and invariants

`goals_active`, `goals_set`, `goals_achieved` and `goals_abandoned`
(running totals; `goal_stats` keeps them by kind). Every goal ever set must be
held, reached or given up; a citizen who dies keeps the goals they held.

## 14. Plans

All numbers are fields of `PlanningConfig` (`config.planning`), except those
marked *fixed* (`agents/planning.py`). `enabled = False` turns the section
off; runs are then identical to the engine without it. Draws use the `plans`
RNG stream.

A plan is how a citizen means to get closer to a goal over the coming days:
one **approach**, and **steps** on particular days. Each goal has at most one
plan at a time. Adults and adolescents plan; children do not.

### Making one

A citizen looks at their plans right before deciding what to do, in daytime
(06:00–22:00). For each goal without one, most committed first, they think
ahead `min_days + round((max_days − min_days) × mean(patience,
conscientiousness))` days: 2 to 7. They compare the approaches open to them
with taking it as it comes (utility 0), by softmax with temperature 0.15
(`choice_temperature`). If they settle on no plan, they think again the next
day.

`utility = −0.3 + 0.8 × promise − effort + 0.3 × conscientiousness +
temperament + 0.4 × experience` (*fixed*; the factors are stored on the plan)

What they learned by reflecting (§15) adds a factor `insight`.

Promise (0..1) is how far they believe the approach would get them in those
days. It uses only what they know:

| Approach | For | Open when | Promise | Effort |
|---|---|---|---|---|
| work every shift | the three long-term goals | they have a job | `0.3 + 0.7 × (pay − food costs) × days / missing`, or `0.15` if nothing is left over | 0 |
| ask for work | finding work; long-term goals | jobless, and know of an opening they would take | `0.6 × confidence`, summed over those openings | 0.15 |
| watch the notice board | same | jobless, and know of no such opening | `0.4`, or `0.25` with news less than a day old | 0.1 |
| ask around | same | same | `0.1 + 0.04 ×` people they know (up to 6) | 0.1 |
| look for a house | owning a home | they have the money and know of none for sale | `0.7` | 0.1 |
| stock up at the shop | securing food | they know a shop | portions they can pay for ÷ missing, `× (1 − 0.6 × confidence that it is empty)` | 0.1 |
| gather food in the wilds | securing food; long-term goals (saves money) | always | 2 portions a trip ÷ missing (or their price ÷ credits missing), `× 0.3` if they think the wilds are bare | 0.35 |
| company in the park, or at the square | making friends | always | `0.4` | 0.1 |

Promise is capped at 1. A jobless citizen who also has the goal of finding
work leaves the job hunt to that goal. With the money for a business in hand
there is nothing left to plan: what remains is the daily decision (§11).

Temperament: `0.2 × ambition` for working and asking for work,
`0.4 × (extraversion − 0.5)` for asking around and looking for company,
`0.3 × (risk tolerance − 0.5)` for the wilds, `0.15 × conscientiousness` for
the rest.

### Steps

Steps fall in the morning (08–12), afternoon (12–17) or evening (17–21),
whichever suits the approach best and has at least an hour free. They keep
clear of the citizen's shift (and the hour before it), agreed handovers and
meetings (§12), and the steps of their other plans. Shopping stays within shop
hours. Foraging, asking around and looking for company come every other day,
the rest daily. There are no more steps than needed: each opening once, and
enough trips to fill the larder. Working steps are the shifts themselves.

A step is **done** when the citizen does it on its day, whatever made them do
it. Asking for work counts only at that business and looking for company only
at that place. Finding a shop empty or closed does not count.

A step whose day has passed is **missed**. It moves once to the next free day
of the plan; shifts cannot be moved. Steps that are no longer possible (the
job is gone, the opening filled, the shop closed down) are **dropped**. Steps
that a new job leaves no time for are dropped and moved if there is room.

### How a plan ends, and what it teaches

| Outcome | When | Lesson |
|---|---|---|
| it helped | the goal is closer than when the plan was made; or it served its purpose (a job, news of an opening or of a house) | 1 |
| it got nowhere | steps were done, but the goal is no closer | −1 |
| never got round to it | no step was done, and at least one was missed | −0.5 |
| overtaken by events | nothing was done and nothing missed, or the goal was reached some other way | none |

`experience += 0.5 × (lesson − experience)` (`learning_rate`), kept per
citizen for each goal and approach. The citizen remembers how it went, and
plans again straight away. So someone who gets nowhere with the notice board
tends to ask around next.

### What plans change

- **Decisions**: a step that is due adds a factor `plan_<goal>` to its option,
  and the goal's own factor is halved on everything else (`off_plan_pull`),
  see DECISION_ENGINE.md §3. A plan never adds or removes an option, so
  hunger, a friend or a better offer can still win.
- **Commitment**: a morning without headway costs a goal half as much
  (`steadiness`) while its plan has steps ahead and at least as many done as
  missed.
- **Tier 3**: the model reads the plan and its next step with each goal.

With the same options and the same random draw, plans change about 16% of
Tier 2 decisions. Citizens keep 89% of their steps, against 76% when plans are
made but exert no pull (40 citizens, 10 days, seeds 1, 2 and 7).

### Metrics and invariants

`plans_active`, `plans_made`, `plans_worked`, `plans_no_headway`,
`plan_steps_done` and `plan_steps_missed` (running totals; `plan_stats` keeps
plans by approach and outcome). Every plan ever made is being followed or has
ended, and nobody plans two things for the same time.

## 15. Reflection and learning

All numbers are fields of `ReflectionConfig` (`config.reflection`), except
those marked *fixed* (`agents/experience.py`, `agents/reflection.py`,
`agents/insight_choices.py`). `enabled = False` turns the section off; runs are
then identical to the engine without it. Nothing here is random.

Citizens notice how the things they do turn out, think it over when they have
a quiet moment, and expect the same next time. Everyone but infants learns.
Only a citizen's own results count: nobody learns from what others went
through, or from anything they could not know. With advice on (§22) they can
also take on what others tell them, which counts for less.

### Experiences

When a citizen settles on something whose result is not certain, the engine
keeps track of what comes of it. Once they stop, for whatever reason, it
becomes an **experience** with an outcome between −1 (a waste of time) and 1
(as good as it gets). 0 is what anyone would expect (*fixed*):

| What they did | About | Outcome |
|---|---|---|
| buy food | that shop | `0` if they got any, `−1` if it was closed or empty |
| ask for work | that employer | `1` if taken on, `−1` if turned down |
| read the notice board | – | `0.5` if it told them something new, `−0.5` if not |
| gather food in the wilds | – | `portions / 2 − 1` for the whole trip |
| look for company | that place | `−1` if nobody talked to them, else `(mean tone − 0.2) / 0.3` |
| visit someone | that person | the same |
| reach a goal, or give it up (§13) | that kind of goal | `1`, or `−1` |

Tone is that of the conversations they had there (§5), from −1 to 1; an
ordinary one is about 0.2. Outcomes are capped at −1 and 1. Giving up on the
way teaches nothing. Neither does being unable to pay, which says nothing
about the shop.

### Thinking it over

(A model mind picks up to two subjects and words the lesson from those itself;
the numbers below are worked out the same way. DECISION_ENGINE.md §7.)

Going to bed at home, or resting there, is a quiet moment. A citizen then
thinks things over if enough is on their mind: the sum over their experiences
of how far each was from what they expected must reach
`1.5 × (1.5 − mean(openness, conscientiousness))` (`threshold`). So an average
person needs a surprise or two, and a day that went as usual gives nobody
pause. Experiences not thought about within `keep_days` = 3 slip away.

Reflecting turns everything on their mind into **insights**, one for each
thing it was about:

- **value** is the mean outcome so far, weighted by evidence;
- **evidence** is 1 per experience, up to 8 (`most_evidence`), so that a long
  history can still be overturned;
- **confidence** is `evidence / (evidence + 2)` (`doubt`).

Insights about two or more shops, employers, places, people or kinds of goals
add up to a **general** one ("Asking for work gets me nowhere"), with their
evidence-weighted mean value and their evidence together.

An insight is clear when its value is at least 0.25 from 0 (*fixed*). Each one
that becomes clear, turns, or stops being clear is a conclusion: the citizen
remembers it (a `semantic` memory), and it shows in the event feed as
`reflected`.

### Fading

Every morning an insight loses 10% of its evidence (`daily_fading`), and below
0.3 (*fixed*) it is gone. General insights go when fewer than two others are
left to support them. So nobody is put off for good: one refusal by an
employer weighs half as much after nine days and nothing after twelve, and
they may well ask again.

### What experience changes

- **Decisions**: a factor `experience` of `0.4 × value × confidence` (*fixed*)
  on the option it is about. Where they have no experience of their own with a
  shop, employer, place or person, half of the general insight (`carry_over`)
  counts instead.
- **Plans** (§14): the same amount, as a factor `insight`, on an approach that
  comes down to it. This is next to what earlier plans taught them.
- **Goals** (§13): `0.3 × value × confidence` (*fixed*), as a factor
  `experience`, when deciding whether to take that kind of goal on.
- **Tier 3**: the model reads up to four clear insights, the weightiest first.

`influence` (1) scales the first three; at 0 citizens learn but choose as
before. Experience never adds or removes an option.

With the same options and the same random draw, experience changes about 11%
of Tier 2 decisions. Citizens think things over about once every two days and
hold some ten insights each (40 citizens, 10 days, seeds 1, 2, 3, 5, 7
and 11).

### Metrics and invariants

`reflections`, `insights_formed`, `minds_changed` (clear insights that turned
or stopped being clear; running totals) and `insights_held`. Every insight ever
formed is held or has faded; a citizen who dies keeps theirs. A general insight
always rests on at least two others.

## 16. Experiments: mid-run interventions

An experiment (`experiments/`, [EXPERIMENTS.md](EXPERIMENTS.md)) may change
the world between ticks, at 06:00 on a given day (the first tick at or after
it, when the tick length does not divide a day), before the day's planning.
Each change is recorded as an `intervention` event (category `system`).
None of them is a rule of the world: citizens do not expect them, and only
notice their effects.

- `set`: one config value (or the current value times a factor). Validated
  against the field's limits. Only values the engine reads during the run
  change anything; the provider, model, population, seed and tick length
  cannot change mid-run.
- `deposit`: wild food or timber capacity and daily regrowth, per founding
  citizen; optionally topped up to the new capacity.
- `redistribute`: each living citizen's balance moves `share` of the way to
  the average. Whole-credit targets add up to the same total (remainders go
  to the largest fractions); citizens above their target pay those below
  it, in the town's order, through the ledger with reason `redistribution`.
  Houses, businesses and food are untouched.
- `nudge_trait`: one founding citizen's trait changes by `delta`, clamped
  to 0..1.
- `languages`: living citizens' households (by current home, in the order
  the town lists citizens) are dealt into `count` languages in turn (§5).
- `reputation_immune`: founding citizens (or everyone alive) are added to
  `agreements.reputation_immune` (the Ring of Gyges, §12).
- `rent_cap`, `evictions`: the runtime housing rules (§10).
- `minds`: founding citizens (or everyone alive) get a model mind, or go back
  to the rules (§17). Questions they still had open are settled as usual.
- `plant_belief`: one founding citizen comes to believe something (§19).
- `illness`: founding citizens fall ill with something catching (§20).
- `newcomer`: new adults come to live in town (§21).

A drought is a `set` on the farms' output (`economy.farm_food_per_worker_tick`).

What an experiment names may be gone by that day: the citizen died, or the shop
closed. Then nothing happens, and the event says so. The run goes on.

## 17. Model minds

A citizen's `mind` says who makes their bigger decisions: the rules in this
document, or a language model that picks among the options those rules allow.
How that works, with every setting: DECISION_ENGINE.md §7. What it changes in
the world's rules:

- **Who**: a share of the founders (`minds.model_share`, 0 by default) or named
  ones (`minds.founders`). Children take the mind of one of their parents
  (`minds.inherit`). Minors go by the rules.
- **Same limits**: a model mind can do nothing a rule mind could not. The rules'
  conditions decide when a question comes up; the model only answers it. Where a
  rule draws from a probability (having a child, moving, starting a business,
  supporting the council, meaning a promise), the answer replaces the draw.
- **Partnerships** (§8): a model mind may say yes with less attachment than the
  rules ask for. Age, kinship and being single still count.
- **Goals** (§13): at most one new goal a day.
- **The council** (§9): what to propose is decided in the morning. When a member
  is still thinking as a vote is called, the vote stays open until they have
  answered or their time is up (48 ticks), and the law takes effect only then.
- **Promises** (§12): someone asked whether to hand over what they owe thinks
  about it for up to an hour, and nothing changes hands before that. If the other
  has left when they decide to keep their word, they hand it over when the two
  next meet, without another decision. Without an answer the rules' draw from the
  first moment counts, at the latest just before the promise runs out.
- **Plans for the day**: a factor `mind_plan` on Tier 2 options, never a new
  option.
- **Lessons** (§15): the model chooses which subjects to put into words; value and
  evidence come from what happened, for the subjects it left out as well.
- **Advice** (§22): a model mind chooses which of the advice on offer to give, if
  any, and words it. What the listeners take on is the engine's to decide.

Metrics: `model_minds` (alive), and running totals `mind_questions`,
`mind_calls`, `mind_answers`, `mind_fallbacks`, with `minds_waiting` now.
`GET /api/simulations/{id}/minds` compares the two groups: survival, savings,
trust received, promises, businesses, partners, children, friends and council
seats.

## 18. Theft and justice

Off by default (`crime.enabled`): without it nobody can steal, the laws below
are never proposed, and runs are identical to a town without this section. Turn
it on for a new town on the start page, with `republic run --theft`, or with
`--set crime.enabled=true`. Every number below is in `CrimeConfig`; the code is
in `crime/`.

### Stealing

`steal` is an action like buying or working. It is checked when it is proposed
and again when it happens, in the tick's priority order, so two thieves cannot
take the same last portion.

| From | When | At most |
|---|---|---|
| a shop | it is open for business (outside opening hours the door is locked), and it is not their own | `shop_portions` = 3 portions |
| a home | the resident is out, or asleep in bed | `home_portions` = 3 portions |
| a person | they are an adult within reach | `person_portions` = 2 portions, or `purse_share` = 35% of their money, but no more than `purse_days` = 1.5 days of food costs |

Only adults steal, and only from adults and shops. Stealing from their
partner, parents or children never crosses anyone's mind. Food and money move through the ledger with the
reason `theft`, and the theft's id as reference. The thief remembers it, and
feels bad about it as far as they are honest and empathetic.

Whether someone steals is a Tier 2 choice (DECISION_ENGINE.md §3), weighed on what they
believe. A model mind is asked outright, at most every six hours, when need or
greed is strong; nothing is taken before the answer (or, after 90 minutes, the
rules' own choice).

### Who sees it

Everyone awake who could see the thief, children excepted, notices who it was
with a chance of `notice_here` = 0.5 at the same place or `notice_near` = 0.2
close by in the open, times `0.6 + 0.4 × (conscientiousness + curiosity)`,
times 0.6 while they talk, work or read, or 1.2 when it is their own goods or
their employer's; at most 0.95. A guard on duty notices with `notice_guard` =
0.9.

A victim who did not see it finds out later: a person when they are awake (for a
theft from their home, once they are back there), a shop at 06:00, when its
owner, or else its longest-serving worker, counts the stock. With a chance of
`suspicion_chance` = 0.4 × (0.6 + 0.8 × neuroticism) they suspect somebody who
was around, with a confidence of `suspicion_confidence` = 0.5. If they were not
there themselves, they can only suspect people they last knew to be at that
place. Who it is comes down to a draw, weighted by `1.1 − trust − 0.5 ×
affinity` (at least 0.05). It can be the wrong person.

### What people believe about it

An accusation is a belief `theft:<id>` whose value is whoever they think did it,
with confidence and provenance like any other. What the engine knows
(`Theft` in the world state) never enters a decision.

- **Word of mouth**: in conversation someone can say who stole (an `accuse`
  move, weight `1.1 × (0.5 + extraversion) × (0.7 + 0.6 × (1 −
  agreeableness))`), for `word_days` = 5 days after the theft and up to
  `word_max_hops` = 3 hops. It is not said to the accused. A listener's
  confidence is `0.85 × (0.5 + 0.5 × trust in the speaker)` of the speaker's.
- **Mixed-up names**: someone who only heard about it names somebody else who
  was there with a chance of `misname_chance` = 0.1. People do not mix up what
  they saw or suspect themselves.
- **Consequences**: believing it costs the accused `trust_loss` = 0.25 trust
  and `affinity_loss` = 0.2 affinity with the believer, times confidence, times
  1.5 for the victim or the shop's owner, 0.8 for another person where a shop
  was robbed, and `1 + 0.4 × affinity` for a friend of the victim, times `0.6 +
  0.4 × (1 − agreeableness)`. This follows the belief, true or not.
- **Changing their mind**: a surer account replaces a less sure one, and whoever
  was blamed before gets 80% of what it cost them back. Nobody is talked out of
  what they saw. The thief and the accused know better and believe nothing of
  it.

### Laws

A council in such a town can also propose, vote on and repeal the first three laws
below (§9), and the last three where the town allows them (see *Jail and
executions*). Support grows with `worry` = `0.4 × thefts they lost by + 0.2 × thefts they
heard of`, at most 1. Members with thefts of their own on their conscience are
less keen. Worry also makes people want a council in the first place (a factor
`insecurity` of `0.4 × worry` in their civic view).

| Law | Variants | What it does |
|---|---|---|
| Fine for theft | 2 or 5 days of food, to the victim or the treasury | see below |
| Town guards | one, or one per 25 people and one more, at the best wage they know | pays people to patrol |
| Leniency for the hungry | hunger of at least 60 or 80; only once theft is punished | those that hungry when it happened are let off everything |
| Jail for theft | 2 or 5 days | see *Jail and executions* |
| Death penalty for theft | for the first or the third theft | see *Jail and executions* |
| Counting of old convictions | only once the death penalty asks for a third theft | see *Jail and executions* |

**Punishment.** The council does not know who did it. It punishes someone only
when a punishment for theft was in force at the time of the theft (new laws do not reach
back; a law that was replaced by one with another amount counts) and

- a guard on duty saw it: at once; or
- enough people believe the same person did it, checked every morning at 06:00
  for `trial_days` = 4 days: at least `least_believers` = 3 adults and at least
  `believers_share` = 15% of the other adults, each with a confidence of at least
  `sure_enough` = 0.4. The accused and the thief do not count.

So an innocent can be punished, and a thief nobody saw is not. Every punishment that
is law, both now and when it happened, applies. The fine is what the
law says on that day. It moves through the ledger with the reason `theft_fine`, to
the victim if the law says so and they are alive (or the shop is open), otherwise
to the treasury. Someone who cannot pay it all pays what they have; the rest is
dropped. The notice board names whoever was fined for three days
(`fined:<id>`), and this is passed on along with the accusation.

**Guards.** At 06:00, after taxes and before any aid, the council fills its posts
from the adults out of work who know of the law and want one (a draw on need of
money, status desire, risk tolerance, aggressiveness and conscientiousness), the
most trusted first. It takes on no more than the treasury can pay for that day, and sets that
pay aside, so that aid does not use it up. Guards are on duty from 09:00 to 19:00
and move every hour between the square, the open groceries and the park. Each tick
on patrol is paid from the treasury with the reason `guard_wage`. A guard leaves
when they find other work, went unpaid the day before, or the law or their post
goes.

### Jail and executions

Off by default, also in a town with theft: `crime.jail` and `crime.executions`
let a council pass these laws, and nothing more. Whether it does is up to its
members, and it can repeal them again. Turn them on under "People can steal" on
the start page, with `republic run --theft --jail --executions`, or with `--set`.
Without them runs are identical to a town with theft alone.

**What people think of such laws** (support, as in §9). `worry` is the same as
above. `harsh` is `days / 7` for jail, and for death `0.4 + 0.6 / n` where n is
the theft it takes (1 or 3).

| Factor | Jail | Death penalty |
|---|---|---|
| safety | `0.7 × worry × (0.5 + 0.5 × harsh)` | `worry × (0.5 + 0.5 / n)` |
| order | `0.1 × conscientiousness − 0.15` | |
| severity | `harsh × (0.4 × aggressiveness − 0.6 × empathy − 0.1)` | `0.5 × harsh × aggressiveness` |
| mercy | | `−harsh × (0.3 + 1.1 × empathy + 0.3 × agreeableness)` |
| own thefts (up to 3) | `−0.4 × thefts × (0.5 + harsh)` | `−0.6 × thefts × harsh` |
| own people | `−0.6 × d` | `−1.2 × d` |
| funding | half of what a day of meals weighs for any other law | |

Whether old convictions count is a law of its own, on the table once the death
penalty asks for a third theft: safety `0.5 × worry`, order
`0.1 × conscientiousness − 0.15`, severity `0.3 × aggressiveness − 0.4 × empathy`
and own thefts `−0.4 × thefts`.

`d` (at most 1.5) is what the people they know to have been jailed, or executed,
mean to them: 1 for themselves, family or a partner, otherwise their affinity. It
counts for as long as the theft is on record.

**The sentence.** Fines and jail go together. Death takes the place of jail, from
the first or the third time someone is found guilty (`convictions`, which also
counts wrongful ones). Only thefts committed since the death penalty became law
count (replacing it by another version is no break), unless the council has also
passed the law that old convictions count. Someone who already is in jail stays
that much longer. A few people are never jailed or executed:

- children;
- whoever rules by decree;
- someone who is the only adult a child has at home (jail only);
- anybody, if there is no jail and no free lot or empty building to make one.

If that leaves no punishment at all they are found guilty and let go with a
warning (`theft_warned`).

**The jail** stands on the lot furthest from the square, from the first day. In a
town that only allows it later (an experiment), it is put up at the first sentence.
It costs nothing and belongs to nobody.

**Inside.** Prisoners walk there and stay. They can eat, sleep, rest and talk to
whoever else is in there, and nothing else: the engine rejects any other action
with "in jail". They miss work, appointments and meetings, with all that follows
from it, and a guard loses the post. Couples have no children while one of them is
in jail. They eat what they had on them; from a hunger of 50, and from the moment
they are sentenced, the council feeds them a meal at a time (ledger reason
`jail_food`): from its own store of food, or else bought from the cheapest seller
with money from the treasury. They only pay for it themselves when it has neither.
Someone who is starving, and whom nobody can feed, is let go. So is everyone as
soon as the law is repealed.

**Executions** are carried out at noon on the day after the sentence, by the
engine, as a death with the cause `execution`. A woman who is expecting a child is
not executed before it is born: it waits until noon on the day after the child is
due. Until then they are held in jail,
and a repeal saves them. Someone who was already in jail when they were sentenced to
death then serves the rest of that time, as long as jail is still the law
(`execution_called_off`). Their estate passes on like any other. If it was somebody
else, or there had been no theft at all, the event log says so; nobody in town
knows.

**What people know and fear.** The victim, the guard, the household and anyone
present learn of it at once, others from the notice board (three days) or from someone
who passes on the accusation (beliefs `jailed:<id>` and `executed:<id>`). Every
case someone heard of makes them think it likelier that thieves are caught. What
holds them back is `1.6 × caught × hurts × (1.4 − 0.8 × risk tolerance)`, where
`hurts` is the sum of `1 − exp(−fine / 7 meals)`, `1.2 × (1 − exp(−days / 3))` for
jail and `2.5 × 0.5^(k − 1)` for death, k being how many more times they can
still be caught before it kills them (1: the next time). As with fines, it is what
they believe the law to be that counts.

### The Ring of Gyges

Citizens in `agreements.reputation_immune` (§12) are never seen stealing, never
suspected, never named in a retelling and never punished. They know it: being
watched, guards and punishment do not hold them back, only their conscience does.
The theft itself is still recorded and noticed.

### Metrics and invariants

`thefts`, `theft_worth`, `thefts_detected` (somebody saw who did it),
`thefts_noticed` (the victim knows), `wrongly_blamed` (thefts for which someone
believed it was an innocent person), `theft_fines`, `wrong_fines`,
`theft_fines_paid`, `theft_forgiven`, `jail_terms`, `wrong_jail_terms`, `executions`,
`wrong_executions` (all running totals), `guards` (now, counted
as employed) and `in_jail` (now). Thefts stay on record, and in people's minds, for `history_days` =
10 days; the totals keep counting them.

The invariants check that thefts add up with what citizens stole, fines with what
they paid, that every fine paid has its transaction, and that guards are living
adults with one post each. Convictions and jail terms add up with those of the
citizens, and executions with the deaths. Prisoners are living adults who were found
guilty, each held once, and nobody is executed without having been sentenced to death.

## 19. Planted beliefs

Only an experiment plants a belief (§16). It is the one thing in town nobody has
to have seen or made up: from then on it is an ordinary belief, and every rule in
§5, §6 and §18 applies to it. The code is in `rumours/`.

### What can be planted

- **A fact** about food at the founding grocery (its price or its stock), a founding
  business (open positions, or the wage), or the wild food in the woods. It is a
  number, or the truth times a factor, and need not be true.
- **An opinion** of another founding citizen: how much they like that person is set
  to `affinity`, and they know them by sight (familiarity at least 0.3). An opinion
  is passed on if it is stronger than 0.35 either way, as always.
- **An accusation** that a founding citizen stole food from the grocery or from
  somebody, though nobody did. Needs theft to be possible (`crime.enabled`). The
  story can name others who were there; in a retelling one of them can end up as
  the thief (§18). There is no theft behind it: nothing changes hands, and no theft
  is counted. The council cannot know that, and may fine someone for it by the rules
  of §18. That fine is real, and counts as one for the wrong person. So
  does the blame: it adds one to `wrongly_blamed`. The crime cards show it as a
  rumour, without a thief.

They believe it as hearsay from nobody in particular, with `confidence` = 0.95. It
replaces what they believed before. A look at the shop, today's notice board (over
anything held with less than 0.9) or newer word puts a planted fact right like any
other. Nobody can be accused in their own head, and nobody who wears the Ring of Gyges
can be accused at all (§18).

### Following it

The belief carries a tag through every retelling. The record (`state.planted`) notes
who was told by whom, whether they took it on, after how many mouths, in what
version, and how much it changed the way they see someone. An opinion counts as the
planted one only if the speaker would not have said it without the plant.

**Which decisions it entered.** Whenever someone who holds it (or sees a person
differently because of it) decides, the decision is worked out a second time as if
they had never heard it. If one of the recorded factors differs, the belief
*entered* the decision. For Tier 2 choices only the six options on record count, and
the same random draw is used for both: if it picks something else, the belief
*tipped* the decision. Questions, descriptions and lines for a model whose text it
changed are counted as *shown*; what the model made of them is not known. Covered:
Tier 2 choices, wanting a child, moving house, starting a business, pricing, views
of the council, votes and goals.

Following a belief draws no random number and changes nothing: the same town with and
without it has the same history. It only sees direct effects. If a belief costs
someone a friend and they later miss that friend, that is not counted.

### Metrics

In experiments that plant one: `planted_heard` (people told, without the one it was
planted in) and `planted_believed` (those who hold one now, with that one).

## 20. Illness

Nobody falls ill by themselves. An experiment brings the illness to town (§16);
without it nothing here happens and nothing is drawn. Every number is in
`IllnessConfig`; the code is in `illness/`.

- **Catching it.** Once per tick, after everyone has moved: someone healthy catches
  it with a chance of `chance` = 0.002 per 15 minutes for each ill person within
  talking distance (same place, or up to 2 tiles in the open). Being asleep in the
  same house counts. Who they caught it from is recorded, but nobody in town knows.
- **How long.** `days` = 4 days on average, between 3 and 5. Afterwards they cannot
  catch it for `immune_days` = 60 days.
- **How bad.** Each case has a severity between 0.5 and 1.5. It costs
  `health_loss` = 0.18 × severity health per 15 minutes, half of that
  (`rest_factor`) while resting or asleep, and `energy_loss` = 0.3 × severity energy
  while awake. The body does not heal meanwhile. Health at 0 is death, as always; a
  death while ill has the cause `illness`, unless they were starving.
- **What they do.** The ill feel like staying in: factor `ill` in their choices
  (DECISION_ENGINE.md §3). A model mind is told that it is ill, that rest helps
  and that others can catch it. The healthy do not keep away from the ill.

Events: `fell_ill`, `recovered`. Metrics in experiments with it: `illness_cases`,
`ill` (now), `deaths_illness`. The invariants check that everyone who fell ill has
recovered, died or is still ill.

## 21. Newcomers

Only an experiment sends one (§16). A new adult, aged 18 to 50 unless given, stands
in the town square at 06:00 with a name nobody else has and a personality drawn like
a founder's, on the `newcomers` stream, so nobody else's luck changes.

- They bring money and food. Both enter through the ledger with the reason
  `brought_to_town` and add to its genesis totals. It is the only money that enters
  a town after the start.
- They know nobody and nothing but the price at the founding grocery. They look for
  work, food and friends like anyone else.
- With a housing market (§10) they sleep rough until they rent or buy a home. In the
  default town every house is lived in, so that can take long: spare houses are set
  with `housing.vacant_house_share`. Without a market they move into the house with
  the most room.
- People do not treat them differently for being new.

Event: `newcomer`. Metrics in experiments with them: `newcomers`, `newcomers_alive`,
`newcomers_working`, `newcomers_housed`, `newcomers_balance`.

## 22. Values that spread

Off by default (`advice.enabled`), and it needs learning from experience
(§15): without either, nobody gives advice, children learn only from what
happens to them, and runs are identical to a town without this section. Turn it
on for a new town on the start page ("People pass on what they learned"), with
`republic run --advice`, or with `--set advice.enabled=true`. Every number below
is in `AdviceConfig`, except those marked *fixed* (`agents/advice.py`). Nothing
here is random.

### Advice in conversation

- An adult can pass on one of their insights (§15) as a line in a conversation
  (§5): the move `advise`. They can choose among the `moves` = 2 they are surest
  of (`|value| × confidence`), and only clear ones (value at least 0.25 from 0)
  that they are at least `min_confidence` = 0.4 sure of. An insight about a
  person who is in the conversation is not offered, and nothing is said twice
  in one conversation.
- The rule-based speaker picks it with weight `0.3 × (0.5 + extraversion)`
  (`weight`), shared among the advice on offer. A model voicing the line, or a
  model mind (§17), picks which advice to give, if any, and words it; the
  engine decides what it does, and the listener's insight is in the engine's
  words, never the model's.
- Everyone present hears it. Each listener takes it on as **evidence that rests
  on what they were told** (`heard`): `share × trust in the speaker × the
  speaker's evidence` (`share` = 0.3). With their own insight on the same thing,
  the value becomes the evidence-weighted mean of the two, as with a new
  experience; without one, they now hold the speaker's value on this little
  evidence. So a stranger's word counts for half of a friend's, and a hunch for
  little.
- **Never as much as experience.** At most `most_heard` = 2 units of an insight's
  evidence can come from what others said (confidence 0.5 at most on hearsay
  alone, against 0.8 from experience). Someone who went through it eight times
  is not talked out of it by one friend.
- **Not twice, and not back.** The same person's word on the same thing counts
  again only after `retell_days` = 3 days (the last 6 people who told them each
  thing are remembered, *fixed*). Nobody takes their own advice back: an insight
  keeps the names of everyone whose word is part of it, at first or second hand
  (`sources`), and none of them is told it again by its holder. So neither two
  friends nor a whole circle can talk each other into certainty. The names go once
  what was heard has faded away.
- Nobody is advised about themselves (an insight about visiting a person is not
  taken on by that person), and infants take nothing on.
- A **general** insight that was told ("asking for work gets me nowhere") is
  kept even without two particular ones to rest on, for as long as what was
  told lasts: at 06:00 it then keeps only its `heard` evidence. Once they have
  experience of two of a kind of their own, the general insight is drawn from
  those and from what they were told together.
- Hops: an insight that rests only on hearsay records how many people it passed
  through (1 when told by someone who lived it). Hearsay can be passed on again
  once it is sure enough, and fades like any insight (§15: 10% a day for its
  heard part too).
- Advice that changes what a listener thinks (a new clear insight, one that
  turns, or one that stops being clear) is an `advice_taken` event and a
  `semantic` memory with the speaker as source. Advice that only confirms what
  they thought changes their numbers quietly. Money and goods never move.

### Upbringing

Each morning at 06:00 every child and adolescent takes on up to
`from_parents_per_day` = 2 of the clearest insights of each parent they live
with (same home), weighed like advice with `upbringing` = 0.3 instead of
`share`, and the same limits: at most `most_heard` from hearsay, and the same
parent's word on the same thing counts again after `retell_days`. A child keeps
these when they grow up, until their own experience overrides them or they fade.

### New values: people's word and the council

With advice on there are two more kinds of experience (§15), and so two more
kinds of insight, which can be passed on like the others (`word`, `council`;
both on):

| What happened | About | Outcome |
|---|---|---|
| a promise to hand them something was kept (§12) | the person who promised | `1` |
| such a promise was broken, and they noticed and held it against them | that person | `−1` |
| the council paid or gave them more than it took since the last 06:00 (poor relief, food aid at the food price they believe in, against taxes and fines) | – | `net ÷ (3 × food price)`, up to 1 |
| it took more than it gave | – | the same, down to −1 |

Meetings kept or missed teach nothing about word. A Ring of Gyges wearer's
broken promises (§12) teach nobody anything. Insights read "Sam keeps their
word", "People here do not keep their word" (general) or "The council looks
after people like me".

- **Word** weighs on deals on credit (§12): what someone is promised later counts
  `× (1 + 0.4 × leaning)` (*fixed*, times `reflection.influence`), where
  leaning is `value × confidence` of what they learned about that person, or
  half of the general insight (`carry_over`) if they have none about them. So
  people who have heard that nobody here keeps their word give less credit.
- **Council** adds a factor `experience` of `0.4 × leaning` to the daily view on
  having a council (§9, DECISION_ENGINE.md §3).

### Metrics and invariants

Running totals `advice_given` (lines), `advice_taken` (listeners who took it on),
`advice_taught` (insights children took from a parent) and
`minds_changed_by_advice`, and `insights_heard` (held insights that rest at least
in part on hearsay). The insights it forms count in `insights_formed` and
`minds_changed` too. Invariants: an insight's `heard` is never more than its
evidence or `most_heard`; one without experience of its own was told by
someone; nobody is among the `sources` of their own insight; a general insight
rests on two others or only on what was told.

### Known limits

- It changes what people think more than how the town fares. Over four
  40-citizen towns and 20 days (seeds 1, 2, 3, 5), about 1,800 lines of advice
  were given per town and changed someone's mind about 340 times; citizens held
  28% more insights (691 against 538), half of them resting partly on hearsay.
  Average hunger (46.8 against 47.1), unemployment (60% both), mean trust (0.56
  both) and support for a council (0.53 against 0.54) differ by less than the
  seeds do among themselves.
- Almost all advice is first-hand: people pass on what they are surest of, which
  is what they lived. Hearsay sure enough to be passed on again is rare, so in
  15 to 30 days values hardly ever travel further than one person (0 or 1
  insights with two hops or more in a 40-citizen town).
- Founders are adults, so upbringing only shows in long runs with children.
- Nobody gives false advice on purpose, and nobody asks where a piece of advice
  came from.
