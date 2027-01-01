# Republic — Roadmap and progress

## Milestone 1: MVP (this milestone)

- [x] Design docs: architecture, rules, decision engine, roadmap, AGENTS.md
- [x] Discrete-time engine with an explicit 11-phase tick lifecycle
- [x] Configurable tick length (default 15 simulated minutes), sim time separate from wall time
- [x] Named, seeded RNG streams; deterministic runs (checked across `PYTHONHASHSEED` values)
- [x] Persistent simulation ids, configurable initial conditions
- [x] Snapshots: save, restore and continue identically; branching into a new simulation
- [x] Structured event log with a running digest; JSONL export in headless runs
- [x] Headless CLI (`republic run`, `republic benchmark`, `republic replay`)
- [x] Several independent simulations per server
- [x] Procedural town: houses, grocery, farm, workshop, park, square, roads, empty land, woods
- [x] A* pathfinding with terrain costs, travel time, unreachable destinations handled
- [x] Citizens: identity, Big Five + 10 behavioural traits, households, appearance
- [x] Needs: hunger, energy, social, health, purpose; mood
- [x] Economy: integer currency, ledger with sources/sinks, wages, production, wholesale and retail trade, prices, spoilage, foraging
- [x] Businesses with operating balances; unpaid wages when short of cash; hiring, firing, layoffs
- [x] Tier 1 routines, Tier 2 utility scoring with recorded factors, Tier 3 cognition interface
- [x] Mock and replay cognition providers; budgets, concurrency, timeouts, validation, token and cost tracking
- [x] Real Tier 3 providers: OpenAI (and OpenAI-compatible servers) and local Ollama, schema-constrained answers, retries, money caps, `republic check-provider`
- [x] Performance tab with active and recent model calls, latency percentiles, token counts and provider failures
- [x] Memories and beliefs with provenance, retrieval scoring and forgetting
- [x] Read-only personal observations for routines, utility scoring, civic intentions and Tier 3 triggers
- [x] Conversations, directional relationships, gossip with provenance and distortion, food sharing
- [x] Multi-turn and group conversations (up to 5 people): turn-taking, structured moves (share facts, opinions, ask for and offer food), lines written by rules or by a model, transcripts as events and memories
- [x] Information only through observation, the notice board and conversation
- [x] Metrics: money supply, wealth distribution, Gini, unemployment, wages, food, production, consumption, transactions, needs, friendships, LLM usage
- [x] Invariant checks (money and resource conservation, no negatives, positions, employment)
- [x] PostgreSQL persistence (SQLAlchemy + Alembic), SQLite fallback
- [x] Independent runs with the same seed, persisted initial endowments and retryable history writes
- [x] Shared spending limits for concurrent decisions and dialogue
- [x] FastAPI REST API and WebSocket live updates
- [x] Next.js + PixiJS town view: pan, zoom, smooth movement, selection, labels, overlays, day/night
- [x] Citizen and building inspectors, filtered event feed, economy and society dashboards
- [x] Pause, play, single step and speed controls
- [x] Tests for every item in the spec's testing list; 100-citizen 30-day benchmark
- [x] Docker Compose (PostgreSQL with pgvector, backend, frontend)

## Milestone 2: Families

- [x] Aging with a configurable life-course compression (`days_per_year`), life stages (infant, child, adolescent, adult), coming of age
- [x] Old-age mortality (Gompertz), recorded by cause
- [x] Directional attachment between adults, grown by good conversations, personality compatibility and age fit
- [x] Mutual partnerships (both sides' own views must pass the thresholds), declines, separations, moving in together
- [x] Daily family-planning decision per partner with recorded factors; conception only when both partners want a child
- [x] Couple-level pregnancy and birth; newborns with blended, noisy traits and family ties to parents, siblings and grandparents
- [x] Women and men: a sex for every citizen (even odds, or picked for each founder), names and pronouns to match, a child only from a woman and a man, the mother carrying it (hungrier, and the child lost if she dies), a longer fertile window for men, partners of the same sex as an option, metrics by sex, and a sex for each founder on the start page
- [x] Children: no work or shopping, restricted choices, smaller appetite; fed by household carers from real food through the ledger
- [x] Parents plan for their children (food stock, purchase size, money need, time at home)
- [x] Estates pass to partner, children or housemates through the ledger
- [x] Population metrics (births, children, partnerships, pregnancies, mean age, households) and family invariants
- [x] Family card in the citizen inspector, families chart, children drawn smaller
- [x] Families tab: couples and their children, people growing close, past couples, and a family tree for anyone with feelings in both directions
- [ ] Differences between women and men beyond these, such as life expectancy, and attraction that varies from person to person
- [ ] Remember partners who died without children (the link is cleared at death, so the Families tab cannot show them)

## Milestone 3: Institutions (in progress)

- [x] Institution framework: `Institution` organizations with members, leader, procedure (majority or decree), laws, treasury, objectives, vote history and records
- [x] Daily civic views per adult with recorded factors (grievance, personality, how the laws treat them, friends inside)
- [x] Founding drives at the town square: started, signed and spread by citizens' own choices; lapse without enough signatures
- [x] Town council: joining and leaving, daily meetings with quorum, elections, proposals and votes from each member's own interests
- [x] Pluggable law types enforced by the engine through the ledger: food tax, income tax, food price cap, minimum wage, poor relief, food aid
- [x] Switchable government for experiments: free (default), forbidden, off, philosopher king, config-assigned ruler by decree
- [x] Government tab (council, laws, votes, treasury, support), civic card in the citizen inspector, politics events
- [ ] More institution kinds (parties, unions, charities, courts) and law types from other systems (rent, business licences)
- [ ] Councils that can be dissolved, recalled or overthrown; competing councils

## Milestone 4: Housing

- [x] Every house has an owner and a title history; founders own their home or rent from landlords drawn by wealth; empty houses at the start
- [x] Leases shared by a house's adults, weekly rent through the ledger, a food reserve before rent, arrears and missed payments
- [x] Evictions decided by the landlord (empathy, greed, affinity); evicted households taken in by family or sleeping rough (worse sleep, health loss)
- [x] Asking rents and prices that follow vacancies and unmet demand; owners sell empty houses or sell when short of money; estates sell
- [x] Daily housing decision with recorded factors (independence, former partner, crowding, rent burden, arrears, owning a home); renting and buying from believed listings, corrected on contact
- [x] Grown children and separated partners move out into empty houses; partners prefer a house one of them owns
- [x] Buying a house to let; sitting tenants stay with the new owner
- [x] Houses pass to heirs, or to the people living in them; abandoned empty houses can be claimed; listings on the notice board and in gossip
- [x] Runtime rules for institutions (rent cap, evictions on or off); `--no-housing` for comparison runs
- [x] Housing metrics (tenure, vacancies, rents, values, evictions, sales, net-worth Gini) and invariants
- [x] Housing card in the citizen inspector, property card for houses, housing chart and table on the economy tab
- [ ] Building new houses on empty land from raw materials and labour
- [ ] Debts for unpaid rent, deposits, mortgages (with banking)
## Milestone 5: Citizen-run businesses

- [x] Empty lots in the town and vacant premises left by closed businesses
- [x] Daily venture decision per adult with recorded factors (ambition, risk, savings, unemployment, opportunity from beliefs, past failures)
- [x] Founding as a validated, contested action: start-up capital from savings, building materials bought and used up, the map rebuilt
- [x] Several businesses of each kind: wholesale buyers pick the cheapest seller, shoppers compare the shops they know of
- [x] Owners work in their business, choose prices daily (hold, raise, cut, undercut), take draws, put savings in when it runs short
- [x] Wage arrears owed by owned businesses, paid back first
- [x] Bankruptcy after consecutive insolvent days, with a recorded wind-down (layoffs, stock sold off, arrears paid pro rata, the rest to the owner, premises vacant)
- [x] Succession to heirs when an owner dies
- [x] Council price caps and minimum wages apply to owners' pricing and wages; daily profit per business for a future profit tax
- [x] Owners and businesses in the UI (map, building inspector, citizen inspector, economy dashboard) and metrics
- [x] Invariants for business records and premises

## Milestone 6: Agreements

- [x] Agreements as engine-tracked terms: deliver credits or food (at once or in a handover window at a place), attend a meeting; repeating terms for leases and jobs (`make_agreement`)
- [x] Conversation moves to propose (buy food, food on credit, paid service, promise, meeting), accept and decline; terms always written by the engine, also when a model voices the line
- [x] Immediate parts handed over through the ledger, all or nothing; deferred parts tracked tick by tick and resolved as kept, broken, lapsed or void
- [x] Sincerity drawn when a promise is made, keeping decided at each encounter, both shaped by honesty, loyalty, greed, status desire and need
- [x] Tier 2 appointments (go to the agreed place), and promised food or money weighing on foraging, buying and work
- [x] Consequences for directional trust and affinity, grievance and promise memories with provenance, and word of kept or broken promises spreading through gossip
- [x] The Ring of Gyges switch: per-citizen immunity from reputation consequences (`agreements.reputation_immune`)
- [x] Agreement invariants, metrics (deals, kept, broken, keep rate, mean trust), promises card in the citizen inspector, promises and trust chart, `/agreements` API

## Milestone 7: Goals

- [x] Goals kept for days or weeks: find work, secure food, make friends, build savings, own a home, start a business; taken on daily with recorded factors
- [x] Progress measured from what the citizen knows; commitment that grows with headway and fades without it; goals reached, or given up with a cooldown
- [x] A named goal factor in Tier 2 scoring, the venture decision and the housing decision, crowded out by hunger and exhaustion; progress in the Tier 3 context
- [x] Goals card with progress, commitment and past goals in the citizen inspector, goals chart, events, memories, metrics and invariants
- [ ] Goals about other people and the town (helping someone, being respected, leading the council), and goals that partners share

## Milestone 8: Planning ahead

- [x] Plans of 2 to 7 days towards a goal: approaches compared from what the citizen believes, with recorded factors and "take it as it comes" as an option
- [x] Steps on particular days, fitted around shifts, promises and other plans; missed steps put off once, pointless ones dropped
- [x] A due step weighs on Tier 2 decisions, and goals wait for their time; the plan and its next step in the Tier 3 context
- [x] Learning from experience: what each citizen thinks of an approach follows from how their plans went
- [x] Plan, steps and earlier attempts in the citizen inspector, plans chart, events, memories, metrics and invariants
- [ ] Setting money aside for a plan, and plans that several people carry out together

## Milestone 9: Reflection and learning

- [x] Experiences: what citizens try is followed and judged by what came of it (shops, job applications, foraging, company, visits, the notice board, goals)
- [x] Reflection at quiet moments, once enough went differently than expected; open, conscientious people reflect sooner
- [x] Insights about particular shops, employers, places and people, and general ones drawn from several; confidence that grows with evidence and fades with time, so people try again
- [x] A named experience factor in Tier 2 scoring, plan approaches and taking on goals; lessons in the Tier 3 context
- [x] Insights with the experiences behind them in the citizen inspector, learning chart, events, memories, metrics and invariants
- [x] Learning from others: advice passed on in conversation, and children learning from their parents (Milestone 16)
- [x] Reflections worded, or drawn, by a model (Tier 3) within the same budgets (Milestone 12)

## Milestone 10: Experiments

- [x] Experiment specs: a baseline and variant arms, seeds, days, config overrides and starting government
- [x] Mid-run interventions at a given day: config values (or factors), natural resources, redistribution through the ledger, personality nudges, languages, the Ring of Gyges, rent cap, evictions; recorded as `intervention` events
- [x] Parallel batch runner (process pool), always on the mock provider unless real models are allowed explicitly
- [x] Branching: arms continue a shared history from `branch_day`, or start from a saved snapshot, optionally reseeded
- [x] Paired comparison reports (means, spreads, differences from the baseline with standard errors, trajectories, divergence day, followed citizens, rankings); CSV and JSON export
- [x] Presets: Garden of Eden, Tower of Babel (with languages in conversations), Ring of Gyges, Veil of Ignorance, State of Nature, Automation, Philosopher King, Great Reset, Free Will
- [x] Experiments from the UI: start a preset with the arms, seeds, days and citizens of your choice, watch progress, stop it, read the comparison
- [ ] Open any run of an experiment in the town view; build an experiment of your own in the UI
- [ ] Parquet export; proper statistical tests

## Milestone 11: Fast tabs

- [x] Tick times, response times and lock waits in the Performance tab and API; `republic benchmark-views` with a pretend slow model
- [x] Tabs and the citizen inspector answered from the last finished tick while a tick runs, each saying which tick it shows
- [x] One deadline per tick for all model-voiced conversations; lines out of time fall back to the rule-based speaker and are recorded
- [x] Events and metrics written every tick and read off the event loop; one citizen's events as an indexed query (`event_actors`)
- [x] Shared view cache in the frontend, one request at a time, no polling while hidden, at most four renders a second

## Milestone 12: AI minds

- [x] Each citizen thinks by the rules or with a model; a share of founders or named ones, inherited by children, set per experiment arm or mid-run
- [x] A queue for model decisions with priorities and deadlines, so ticks do not wait; a mode that does wait, for experiments
- [x] The town slows down to the pace of its model, so that answers come in time; calls that are given up are ended and keep their place until then
- [x] Kinds of decisions in a registry: crises, children, partners, homes, evictions, businesses, prices, promises, the council, laws and votes, goals, plans, the day and lessons
- [x] A morning plan by the model, as a factor in Tier 2 choices
- [x] Lessons chosen and worded by the model, with the evidence still the engine's
- [x] Every line of a model mind spoken by the model, within the daily limit
- [x] Compact prompts, a situation cache, budgets per kind and `republic estimate-minds` for slow local models
- [x] Minds compared in the Society tab, plan and decisions in the inspector, and the "Minds" experiment
- [x] A form for new towns, with the share of model minds, and a menu to switch between towns
- [x] A start page that explains a new town's settings (citizens, seed, government, model minds, speed) before it starts
- [x] Names and ages of the founders of your choice, on the start page
- [ ] A run with a real model, and prompts tuned on what it does

## Milestone 13: Life stories

- [x] A page per citizen with a dated timeline of the moments that mattered, told from the recorded events
- [x] The people who mattered most, with reasons, and a money trail that adds up to the last credit
- [x] A biography on demand, written by the model from the timeline alone, with limits of its own; a template without a model
- [x] Stories of branched towns go back to before the branch
- [x] Thefts in the timeline and the money trail

## Milestone 14: Theft and justice

- [x] Stealing from shops, homes and people, contested and checked by the engine, through the ledger
- [x] A choice from need, greed and character against the punishment people believe in; a question of its own for model minds
- [x] Witnesses, victims who find out later, suspicion that can fall on the wrong person
- [x] Accusations as beliefs that spread in conversation, with names that get mixed up, and trust that follows the belief
- [x] Laws a council can pass: fines, town guards and leniency for the hungry
- [x] The Ring of Gyges hides thieves; presets "State of Nature" (with theft) and "Ring of Gyges with theft"
- [x] Crime figures in the metrics, the Government tab, the inspector and experiment reports
- [x] Jail and the death penalty, as laws a council can vote for in towns that allow them; preset "Crime and punishment"
- [x] Laws a council starts with (`institutions.founding_laws`); preset "Punishment from the start"
- [ ] Violence, exile; laws against theft enforced by more than one council

## Milestone 15: Planted rumours and shocks

- [x] A fact, an opinion or an accusation planted in one founder by an experiment, spreading by the town's own rules
- [x] Who heard it, through how many mouths, how it changed, and which decisions it entered, in the experiment report
- [x] An illness that spreads by contact, with immunity, deaths and people who stay in
- [x] Newcomers who arrive with money and know nobody
- [x] Presets "Rumours", "Epidemic", "Strangers" and "Drought"
- [ ] Citizens who start a rumour on purpose; healers, and laws against an epidemic

## Milestone 16: Values that spread

- [x] An `advise` move in conversation: an adult passes on one of the insights they are surest of
- [x] Listeners take it on as evidence weighed by trust, never worth as much as their own experience; no echoes, no counting the same word twice
- [x] General values heard ("asking for work gets me nowhere") last without experience of their own, as long as what was told
- [x] Children take on the clearest insights of the parents they live with
- [x] New values: whether people keep their word (weighs on deals on credit) and whether the council looks after them (weighs on the civic view)
- [x] Model minds choose which advice to give and word it; the engine decides its effect
- [x] Advice metrics and events, "told by" in the inspector, a start-page switch, `--advice`, `DEFAULT_ADVICE` and the "Word of mouth" experiment
- [ ] Advice about skills, about the world as a whole, and advice given wrongly on purpose

## Next

1. **More goods and needs**: safety, autonomy and self-esteem needs, so that
   savings have more places to go than food and houses.
2. **More kinds of business**: goods beyond food and raw materials, lending
   between citizens to fund start-ups, business licences as a council law.
3. **Banking and loans**; public budgets beyond the council's treasury.
4. **More institutions**: parties, unions, charities and courts as
   `Institution` kinds with their own decision procedures (see Milestone 3).
5. **Experiments in the UI**: start batches, read reports and branch from
   the town view (the runner itself is Milestone 10).
6. **Semantic memory**: embeddings in pgvector once LLM dialogue produces
   free-text memories worth searching.
7. **Scale**: profile and vectorise the hot paths (needs, perception) for
   1,000+ citizens; move the remaining database writes (creating, branching
   and restoring a simulation) off the event loop.

## Known limitations

- Children live in their parents' house even when it is full (capacity
  counts adults), and all houses are the same size. Nobody builds new houses
  yet, so the number of houses is fixed at the start.
- Unpaid rent is written off at eviction; there is no debt, deposit or
  mortgage, and moving takes no time or travel.
- The founding population is all adults aged 18–74, so with the default
  life-course compression the town ages quickly and few founders are fertile.
- Food is the only consumer good, so money accumulates with workers and
  unemployment settles high (see SIMULATION_RULES.md §7).
- Businesses sell only food and raw materials, so competition is mostly
  between groceries and market gardens; there is no borrowing to start one.
- Owners cannot close voluntarily or sell their business; it ends only by
  bankruptcy or an owner dying without an heir.
- Council members do not learn from consequences beyond what they observe
  (empty shelves, no openings): a council of the unemployed can keep
  tightening a price cap or raising a minimum wage. Meetings are only at the
  town square; there is one council per town.
- Deals between citizens cover food and credits only, and deferred handovers
  always happen at the square at 18:00; there is no lending at interest and
  no way to renegotiate a deadline.
- The UI can create towns and switch between them, but not delete one, and it sets
  only the main options (on the start page); the rest is API-only
  (`POST /api/simulations`).
- A slow model (more than a few seconds a line) does not speak for model minds
  unless the town waits for every answer.
- Docker images are defined but were not built in the development
  environment (no Docker daemon there); local runs were verified without Docker.
