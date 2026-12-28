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
- [x] Memories and beliefs with provenance, retrieval scoring and forgetting
- [x] Conversations, directional relationships, gossip with provenance and distortion, food sharing
- [x] Multi-turn and group conversations (up to 5 people): turn-taking, structured moves (share facts, opinions, ask for and offer food), lines written by rules or by a model, transcripts as events and memories
- [x] Information only through observation, the notice board and conversation
- [x] Metrics: money supply, wealth distribution, Gini, unemployment, wages, food, production, consumption, transactions, needs, friendships, LLM usage
- [x] Invariant checks (money and resource conservation, no negatives, positions, employment)
- [x] PostgreSQL persistence (SQLAlchemy + Alembic), SQLite fallback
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
- [x] Children: no work or shopping, restricted choices, smaller appetite; fed by household carers from real food through the ledger
- [x] Parents plan for their children (food stock, purchase size, money need, time at home)
- [x] Estates pass to partner, children or housemates through the ledger
- [x] Population metrics (births, children, partnerships, pregnancies, mean age, households) and family invariants
- [x] Family card in the citizen inspector, families chart, children drawn smaller

## Milestone 3: Agreements

- [x] Agreements as engine-tracked terms: deliver credits or food (at once or in a handover window at a place), attend a meeting; repeating terms for leases and jobs (`make_agreement`)
- [x] Conversation moves to propose (buy food, food on credit, paid service, promise, meeting), accept and decline; terms always written by the engine, also when a model voices the line
- [x] Immediate parts handed over through the ledger, all or nothing; deferred parts tracked tick by tick and resolved as kept, broken, lapsed or void
- [x] Sincerity drawn when a promise is made, keeping decided at each encounter, both shaped by honesty, loyalty, greed, status desire and need
- [x] Tier 2 appointments (go to the agreed place), and promised food or money weighing on foraging, buying and work
- [x] Consequences for directional trust and affinity, grievance and promise memories with provenance, and word of kept or broken promises spreading through gossip
- [x] The Ring of Gyges switch: per-citizen immunity from reputation consequences (`agreements.reputation_immune`)
- [x] Agreement invariants, metrics (deals, kept, broken, keep rate, mean trust), promises card in the citizen inspector, promises and trust chart, `/agreements` API

## Next

1. **More goods and needs**: housing (rent, ownership), safety, autonomy and
   self-esteem needs, so that savings have somewhere to go.
2. **Private businesses**: citizens found businesses (Tier 3), own them, set
   prices and hire. Bankruptcy. (Estates already pass to families; see
   SIMULATION_RULES.md §8.)
3. **Banking and loans**, then taxation and public budgets.
4. **Institutions**: councils, parties, unions, charities and courts as
   `Organization` subclasses with members, rules and decision procedures,
   created by citizen actions.
5. **Experiments**: a config-diff runner for batches of seeds, comparison
   reports, dataset export (Parquet), interventions mid-run (shocks, new
   rules), and branching from the UI.
6. **Semantic memory**: embeddings in pgvector once LLM dialogue produces
   free-text memories worth searching.
7. **Scale**: profile and vectorise the hot paths (needs, perception) for
   1,000+ citizens; move persistence off the event loop.

## Known limitations

- No housing market: children live in their parents' house even when it is
  full, and separated partners keep sharing a house.
- The founding population is all adults aged 18–74, so with the default
  life-course compression the town ages quickly and few founders are fertile.
- Food is the only consumer good, so money accumulates with workers and
  unemployment settles high (see SIMULATION_RULES.md §7).
- One business of each kind; no competition yet.
- Deals cover food and credits only, and deferred handovers always happen at
  the square at 18:00; there is no lending at interest and no way to
  renegotiate a deadline.
- The UI shows the first simulation on the server; creating or switching
  simulations is API-only for now (`POST /api/simulations`).
- Docker images are defined but were not built in the development
  environment (no Docker daemon there); local runs were verified without Docker.
