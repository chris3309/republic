# Republic

An experimental civilization simulator. A small town of persistent citizens
eat, sleep, work, shop, forage, talk, gossip, make friends and enemies, and get
hired, fired or hungry, all decided by the citizens themselves inside rules the
engine enforces.

The developer writes the rules of the world. The citizens decide what happens
in it. Nothing in the town (friendships, inequality, a famine) is scripted.

![Town view](docs/screenshot.png)

- **Authoritative engine**: one world state, changed only by validated
  actions; every credit and every unit of food is accounted for.
- **Deterministic**: the same seed gives the same history; snapshots restore
  and continue exactly.
- **Three-tier decisions**: routines, utility scoring with recorded factors,
  and model-backed cognition for unusual situations: OpenAI, a local Ollama
  model, or a deterministic mock (the default, so no paid API is needed).
- **Conversations**: citizens talk in pairs and groups of up to five, over
  several turns; what they say passes on facts and opinions, asks for and
  offers food, and is remembered.
- **Families and housing**: citizens partner, have children and grow old;
  they own or rent their homes, pay rent, buy and sell houses, get evicted
  and sometimes sleep rough.
- **Headless first**: runs from the command line; the web app is a client.

Results are outputs of explicit, configurable assumptions. They are not
validated predictions of human behaviour.

## Quick start with Docker

```bash
docker compose up --build
```

Then open http://localhost:3000. The backend creates a 20-citizen town on
first start and runs it. Data lives in PostgreSQL (the image includes pgvector
for later).

## Local setup on Linux (no Docker)

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js 20+.

```bash
# Backend on http://localhost:8000 (a SQLite file by default: no database setup)
cd backend
uv sync
uv run republic serve

# Frontend on http://localhost:3000 (second terminal)
cd frontend
npm install
npm run dev
```

To use PostgreSQL instead of SQLite, set `DATABASE_URL`, for example
`postgresql+psycopg://republic:republic@localhost:5432/republic`. Migrations run
when the server starts (or run `uv run alembic upgrade head`). See
`.env.example` for every setting.

If uv is missing: `curl -LsSf https://astral.sh/uv/install.sh | sh`.

## Thinking with a real model (OpenAI or Ollama)

Citizens make most decisions with routines and utility scoring. Significant
ones (destitution, long unemployment, unpaid wages) go to Tier 3, which by
default is a deterministic mock. To use a real model, set the provider in
`backend/.env` (copy `.env.example`; Docker Compose reads the root `.env`).
New simulations use it; saved ones keep the provider they started with.

### Ollama (local, free)

```bash
curl -fsSL https://ollama.com/install.sh | sh   # installs and starts the server
ollama pull llama3.2:3b                         # about 2 GB; any chat model works

cd backend
echo "COGNITION_PROVIDER=ollama" >> .env
echo "COGNITION_MODEL=llama3.2:3b" >> .env
uv run republic check-provider                  # one test decision
uv run republic run --days 3                    # or: uv run republic serve
```

Ollama listens on `http://localhost:11434`; set `OLLAMA_BASE_URL` if it runs
elsewhere. With Docker Compose the backend reaches Ollama on the host at
`http://host.docker.internal:11434`; if Ollama only listens on localhost, start
it with `OLLAMA_HOST=0.0.0.0` (on a systemd install:
`sudo systemctl edit ollama`, add `Environment="OLLAMA_HOST=0.0.0.0"`, restart).

### OpenAI

```bash
cd backend
cat >> .env <<'ENV'
COGNITION_PROVIDER=openai
COGNITION_MODEL=gpt-4o-mini
OPENAI_API_KEY=sk-...
ENV
uv run republic check-provider
uv run republic run --days 3
```

Costs are tracked from the token counts OpenAI reports. Prices are built in
for gpt-4o-mini, gpt-4.1-mini and gpt-6-luna; for other models set
`COGNITION_PRICE_INPUT_PER_MTOK` and `COGNITION_PRICE_OUTPUT_PER_MTOK` (USD
per million tokens) or the cost budgets cannot apply. Each run stops calling
the model after $0.50 per simulated day or $5 in total (`CognitionConfig`).
A server left running keeps simulating days, so keep an eye on the Economy
tab's Tier 3 usage. `OPENAI_BASE_URL` points the same provider at any
OpenAI-compatible server (vLLM, LM Studio, Ollama's `/v1`); no key is needed
then.

The CLI's `--provider mock|openai|ollama` and `--model` override `.env` for
one run. Every answer is recorded, so a run made with a model can be replayed
exactly without it. Details: [DECISION_ENGINE.md §4](docs/DECISION_ENGINE.md).

## Headless runs

```bash
cd backend
uv run republic run --citizens 20 --days 3 --seed 42         # prints a report
uv run republic run --citizens 50 --days 7 --out runs/demo   # also writes events.jsonl,
                                                             # transactions.jsonl, snapshot.json
uv run republic replay runs/demo/snapshot.json --days 2      # continue from a snapshot
uv run republic benchmark                                    # 100 citizens, 30 days
uv run republic benchmark --no-housing                       # the same without the housing market
uv run republic run --citizens 40 --days 20 --government philosopher_king
```

`--government` sets the starting conditions for government: `free` (default:
nobody rules, citizens may found a council), `forbidden` (nobody can),
`off` (no institutions at all), `philosopher_king` or `ruler` (one citizen
rules by decree from the start). `POST /api/simulations` takes the same
values as `"government"`. Rules: [SIMULATION_RULES.md §9](docs/SIMULATION_RULES.md).

### Benchmark: 100 citizens, 30 simulated days, seed 7

Measured on the development machine (4 vCPU) before the housing market was
added:

| Measure | Result |
|---|---|
| Runtime | 46–50 s over two runs (58–63 ticks per second) |
| Events | 169,142 (103,780 conversation lines) |
| Conversations | 16,874 |
| Transactions | 51,842 |
| Invariant violations | 0 |
| Population | 100 → 99 (1 starved) |
| Employed at day 30 | 21 (79% unemployed) |
| Wealth Gini | 0.75 |
| Food price at day 30 | 51 credits (started at 60) |
| Friendships | 698 |
| Tier 3 decisions | 2,024 (mock provider, cost 0) |

With the housing market on (the default since Milestone 4), on a slower
machine: 65 s (70.6 s for the same run with `--no-housing`, so housing adds
no measurable cost), 169,342 events, 0 invariant violations, population
100 → 97 (none starved), 22 employed, wealth Gini 0.75. At day 30, 20 adults
own their home, 38 rent from 19 landlords, 6 sleep rough, all 43 houses are
occupied, 12 houses have been sold and 6 households evicted; mean rent is 32
a day.

The default economy drifts towards high unemployment and inequality, and the
wild food runs out in the fourth week.

The same benchmark under three governments (after councils were added; the
`forbidden` run is identical to one without institutions):

| At day 30 | `forbidden` | `free` | `philosopher_king` |
|---|---|---|---|
| Council | none | founded by citizens, 69 members | one ruler from day 0 |
| Laws in force | 0 | 5 | 5 |
| Population | 97 | 95 | 85 |
| Employed | 20 | 5 | 1 |
| Wealth Gini | 0.76 | 0.70 | 0.62 |
| Runtime | 55 s | 53 s | 58 s |

Both governed towns redistributed (poor relief and food aid paid from income
and food taxes) and raised costs (a minimum wage, or price caps that were
later repealed), which lowered inequality but cost the fragile businesses
their staff once the wild food ran out. [SIMULATION_RULES.md §7](docs/SIMULATION_RULES.md)
explains why. These are emergent results of the current rules, not targets.

## Using the app

- **Top bar**: name, simulated date and time, population, play/pause, single
  step, speed (ticks per real second), settings (name labels; overlays for
  hunger, energy, loneliness and wealth).
- **Town**: drag to pan, scroll to zoom, click a citizen or a building.
- **Inspect**: identity, activity, position, needs, finances, goals, recent
  decisions with their utility scores and factors, relationships in both
  directions, memories, beliefs with provenance, personality, action history.
  Buildings show their business, its owner, staff, residents and who is
  inside; citizen-founded shops also show the owner's latest price decision
  and what they put in and took out. Citizens who own or tried to start a
  business show it, with their latest decision about starting one.
- **Events**: the live feed, filterable by the selected citizen, event type and
  time window. Pick the "utterance" type (with a citizen selected) to read
  what they said; small talk is hidden from the unfiltered feed.
- **Economy**: population, employment, money held by citizens and businesses,
  prices and wages, food flows, Gini, needs, the wealth distribution,
  businesses (open and closed, with owners), how many are founded and fail,
  owners' savings against everyone else's, and Tier 3 usage.
- **Society**: the directional relationship graph, friendships and mood.
- **Government**: the founding drive or council, its leader, members,
  treasury, laws in force with what they collected or paid, every vote with
  its count and the proposer's reasons, and charts of support, membership,
  laws and the treasury. The citizen inspector shows each adult's civic view
  and how they voted, with their reasons.

## Development

```bash
cd backend
uv run pytest      # 166 tests, no network; set REPUBLIC_TEST_DATABASE_URL=postgresql+psycopg://...
                   # to run the API tests against PostgreSQL
uv run mypy        # strict
uv run ruff check . && uv run ruff format --check .

cd frontend
npm run typecheck && npm run lint && npm run build
```

Conventions are in [AGENTS.md](AGENTS.md).

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, tick lifecycle, determinism, persistence, risks
- [docs/SIMULATION_RULES.md](docs/SIMULATION_RULES.md): every rule and parameter of the world
- [docs/DECISION_ENGINE.md](docs/DECISION_ENGINE.md): routines, utility scoring, cognition, memory
- [docs/ROADMAP.md](docs/ROADMAP.md): progress checklist and what comes next

## Layout

```
backend/   Python package `republic` (engine, API), tests, Alembic migrations
frontend/  Next.js App Router, PixiJS town view and dashboard
docs/      design documents
```
