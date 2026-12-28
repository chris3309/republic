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

## Milestone 3: Citizen-run businesses

- [x] Empty lots in the town and vacant premises left by closed businesses
- [x] Daily venture decision per adult with recorded factors (ambition, risk, savings, unemployment, opportunity from beliefs, past failures)
- [x] Founding as a validated, contested action: start-up capital from savings, building materials bought and used up, the map rebuilt
- [x] Several businesses of each kind: wholesale buyers pick the cheapest seller, shoppers compare the shops they know of
- [x] Owners work in their business, choose prices daily (hold, raise, cut, undercut), take draws, put savings in when it runs short
- [x] Wage arrears owed by owned businesses, paid back first
- [x] Bankruptcy after consecutive insolvent days, with a recorded wind-down (layoffs, stock sold off, arrears paid pro rata, the rest to the owner, premises vacant)
- [x] Succession to heirs when an owner dies
- [x] Hooks for institutions: price caps and a minimum wage in `market_rules`, daily profit per business
- [x] Owners and businesses in the UI (map, building inspector, citizen inspector, economy dashboard) and metrics
- [x] Invariants for business records and premises

## Next

1. **Agreements in conversation**: promises, deals and plans as moves, stored
   as memories with provenance and checked later (kept or broken).
2. **More goods and needs**: housing (rent, ownership), safety, autonomy and
   self-esteem needs, so that savings have somewhere to go.
3. **More kinds of business**: goods beyond food and raw materials, and
   lending between citizens to fund start-ups.
4. **Banking and loans**, then taxation and public budgets.
5. **Institutions**: councils, parties, unions, charities and courts as
   `Organization` subclasses with members, rules and decision procedures,
   created by citizen actions.
6. **Experiments**: a config-diff runner for batches of seeds, comparison
   reports, dataset export (Parquet), interventions mid-run (shocks, new
   rules), and branching from the UI.
7. **Semantic memory**: embeddings in pgvector once LLM dialogue produces
   free-text memories worth searching.
8. **Scale**: profile and vectorise the hot paths (needs, perception) for
   1,000+ citizens; move persistence off the event loop.

## Known limitations

- No housing market: children live in their parents' house even when it is
  full, and separated partners keep sharing a house.
- The founding population is all adults aged 18–74, so with the default
  life-course compression the town ages quickly and few founders are fertile.
- Food is the only consumer good, so money accumulates with workers and
  unemployment settles high (see SIMULATION_RULES.md §7).
- Businesses sell only food and raw materials, so competition is mostly
  between groceries and market gardens; there is no borrowing to start one.
- Owners cannot close voluntarily or sell their business; it ends only by
  bankruptcy or an owner dying without an heir.
- The UI shows the first simulation on the server; creating or switching
  simulations is API-only for now (`POST /api/simulations`).
- Docker images are defined but were not built in the development
  environment (no Docker daemon there); local runs were verified without Docker.
