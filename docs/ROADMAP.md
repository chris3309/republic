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
- [x] Memories and beliefs with provenance, retrieval scoring and forgetting
- [x] Conversations, directional relationships, gossip with provenance and distortion, food sharing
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

## Next

1. **LLM cognition**: a `LiteLLMCognitionProvider` (OpenAI-compatible APIs,
   Ollama for local models) behind the existing interface, with prompt
   templates, JSON-schema output, async batching and the existing budgets.
   Record-and-replay is already in place.
2. **Conversations with content**: Tier 3 dialogue for significant meetings,
   promises and agreements stored as memories, with provenance.
3. **More goods and needs**: housing (rent, ownership), safety, autonomy and
   self-esteem needs, so that savings have somewhere to go.
4. **Private businesses**: citizens found businesses (Tier 3), own them, set
   prices and hire. Bankruptcy, inheritance of estates.
5. **Banking and loans**, then taxation and public budgets.
6. **Institutions**: councils, parties, unions, charities and courts as
   `Organization` subclasses with members, rules and decision procedures,
   created by citizen actions.
7. **Experiments**: a config-diff runner for batches of seeds, comparison
   reports, dataset export (Parquet), interventions mid-run (shocks, new
   rules), and branching from the UI.
8. **Semantic memory**: embeddings in pgvector once LLM dialogue produces
   free-text memories worth searching.
9. **Scale**: profile and vectorise the hot paths (needs, perception) for
   1,000+ citizens; move persistence off the event loop.

## Known limitations

- Food is the only consumer good, so money accumulates with workers and
  unemployment settles high (see SIMULATION_RULES.md §7).
- One business of each kind; no competition yet.
- The UI shows the first simulation on the server; creating or switching
  simulations is API-only for now (`POST /api/simulations`).
- Docker images are defined but were not built in the development
  environment (no Docker daemon there); local runs were verified without Docker.
