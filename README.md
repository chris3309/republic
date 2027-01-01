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
- **Goals, plans and learning**: citizens set goals, plan several days ahead,
  think over how things turned out, and choose differently next time.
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

Then open http://localhost:3000. The start page explains the main settings
(citizens, partners of the same sex, seed, government, theft, model minds, speed) and founds the
town when you press **Found the town**; towns you already have are listed beside it.
Tick **Choose names, ages and sexes** there to name the first citizens yourself. Set
`CREATE_FIRST_TOWN=true` to have the server create and run a 20-citizen town by
itself instead. Data lives in PostgreSQL (the image includes pgvector for later).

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

#### Citizens who think with the model

Give some citizens a **model mind** and the model makes their bigger decisions
(children, partners, homes, businesses, promises, votes, goals), plans their
mornings and speaks for them. Everyone else goes by the rules. Set the share of
model minds on the start page (click the town's name in the top bar, then
**New town**, to get back to it). Or use the settings below.

```bash
echo "DEFAULT_MODEL_SHARE=0.15" >> .env       # what the start page suggests for new towns
uv run republic estimate-minds --citizens 20 --model-share 0.15 --seconds-per-call 20
uv run republic run --days 3 --model-share 0.15
```

`estimate-minds` needs no model. It tells you how many calls a day to expect and
how long they take on your machine; start with a few minds on a laptop.

The town goes on while the model thinks, and slows down just enough for the
answers to come in time: the speed you set is the most it does. The top bar then
says "Waiting for the model". A model that needs more than a few seconds a line
does not speak for them, because a conversation cannot wait. To have it speak all
the same, tick **Wait for every answer** for a new town, set
`DEFAULT_MINDS_WAIT=true`, or pass `--minds-wait` to `republic run`. Every tick
then stops until everything is answered. Most calls are spoken lines, and
`--set conversation.model_turns_per_day=30` limits those. How it works:
[DECISION_ENGINE.md §7](docs/DECISION_ENGINE.md).

#### Ollama on another computer

Republic can use Ollama running on a different machine on your network, for
example a laptop with a better GPU, while Docker runs on this one.

1. On the Ollama machine, make it listen on the network, not just on itself:
   - macOS app: `launchctl setenv OLLAMA_HOST 0.0.0.0`, then quit and reopen
     Ollama. (Or run `OLLAMA_HOST=0.0.0.0 ollama serve` in a terminal.)
   - Linux (systemd): `sudo systemctl edit ollama`, add
     `Environment="OLLAMA_HOST=0.0.0.0"`, then `sudo systemctl restart ollama`.
   - Windows: set a user environment variable `OLLAMA_HOST=0.0.0.0` and
     restart Ollama.

   Ollama uses port 11434; allow it through that machine's firewall. Find its
   address (for example `192.168.1.50`) in its network settings.
2. Check it from the Docker machine: `curl http://192.168.1.50:11434/api/tags`
   should list the models you pulled.
3. In the root `.env` next to `docker-compose.yml`:

   ```bash
   COGNITION_PROVIDER=ollama
   COGNITION_MODEL=llama3.2:3b             # exactly as `ollama list` shows it
   OLLAMA_BASE_URL=http://192.168.1.50:11434
   ```

4. `docker compose up --build`.

#### Slow machines

While a tick waits on the model, the page, controls and live feed keep
answering; panels such as a citizen's details load when that tick ends. A tick
waits for its model calls (up to the timeout, after which those citizens fall
back to their usual rules), so on a slow machine the town moves slowly. A
smaller model is the biggest speed-up. These settings in `.env` also help:

```bash
OLLAMA_THINK=false                 # default: models that can "think" first answer straight away
COGNITION_MAX_CONCURRENCY=1        # one call at a time (a laptop serves one at a time anyway)
COGNITION_MAX_OUTPUT_TOKENS=200    # answers are short JSON; default 300
COGNITION_TIMEOUT_SECONDS=90       # per call; default 60 for Ollama
```

The last three are saved with each town when it is created, so they apply to
new towns. To start over with a new town under Docker, `docker compose down -v`
deletes the saved towns (and everything they recorded).

#### Opening the app from another computer

The page calls the API at the address it was built with
(`http://localhost:8000`). To open it from another machine, set in `.env`,
with the Docker machine's address:

```bash
NEXT_PUBLIC_API_URL=http://192.168.1.20:8000
CORS_ORIGINS=http://192.168.1.20:3000,http://localhost:3000
```

and rebuild with `docker compose up --build`.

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
the model when its next estimated call would exceed $0.50 per simulated day
or $5 in total (`CognitionConfig`). Decisions and dialogue share these limits.
The estimates depend on configured prices and provider usage reports. For a
hard billing ceiling, set a spending limit with your provider if available.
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
uv run republic benchmark-views                              # how fast tabs open while a slow model runs
uv run republic run --citizens 40 --days 20 --government philosopher_king
uv run republic run --days 5 --model-share 0.5               # half the citizens on model minds
uv run republic run --days 20 --theft                        # people can steal, and be caught
uv run republic run --days 30 --theft --jail --executions    # the council may also jail or execute thieves
uv run republic run --days 20 --advice                       # people pass on what they learned
uv run republic estimate-minds --citizens 20                 # model calls a day, and how long they take
```

`--government` sets the starting conditions for government: `free` (default:
nobody rules, citizens may found a council), `forbidden` (nobody can),
`off` (no institutions at all), `philosopher_king` or `ruler` (one citizen
rules by decree from the start). `POST /api/simulations` takes the same
values as `"government"`. Rules: [SIMULATION_RULES.md §9](docs/SIMULATION_RULES.md).

`--theft` lets people steal from shops, homes and each other. Witnesses talk,
the wrong person sometimes gets the blame, and a council can pass fines, pay
guards and spare the hungry. It is off unless you ask for it: tick **People can
steal** on the start page, send `"theft": true`, or set `DEFAULT_THEFT=true` to
have it ticked already. Rules: [SIMULATION_RULES.md §18](docs/SIMULATION_RULES.md).

With `--jail` and `--executions` on top, the council may also vote for laws that
send thieves to jail or to their death (on the start page: **Allow jail** and
**Allow executions**; `"jail": true, "executions": true`; `DEFAULT_JAIL=true`,
`DEFAULT_EXECUTIONS=true`). Many councils never pass them, and innocent people can be
sentenced too.

`--advice` lets people pass on what experience taught them: in conversation
they tell each other which shop has food, where asking for work gets nowhere,
who keeps their word and whether the council looks after people like them.
Listeners take it on as far as they trust the speaker, and children learn from
their parents. Off unless you ask for it: tick **People pass on what they
learned** on the start page, send `"advice": true`, or set
`DEFAULT_ADVICE=true`. Rules: [SIMULATION_RULES.md §22](docs/SIMULATION_RULES.md).

## Experiments

Start one and read its results in the app: follow **experiments** on the start
page. On the command line, `republic experiment` runs one town several ways
(a baseline and variants) on several seeds, in parallel, and writes a comparison report with CSV and
JSON data. There are eighteen presets, among them Garden of Eden, Tower of
Babel, Ring of Gyges, Crime and Punishment, Veil of Ignorance, State of Nature, Automation,
Philosopher King, Great Reset, Free Will, Minds, Rumours, Epidemic, Strangers,
Drought and Word of mouth. Batch runs always use the free mock provider.

```bash
cd backend
uv run republic experiment list
uv run republic experiment run great_reset                 # 2 arms x 5 seeds, 40 citizens, 60 days
uv run republic experiment run free_will --seeds 3 --days 30
uv run republic experiment show ring_of_gyges > mine.json  # edit, then: experiment run mine.json
uv run republic experiment run great_reset --from runs/demo/snapshot.json --reseed
```

With Docker: `docker compose run --rm -v "$PWD/runs:/app/runs" backend republic experiment run great_reset --out runs/great_reset`.
Everything else (mid-run changes, branching, the report, writing your own):
[docs/EXPERIMENTS.md](docs/EXPERIMENTS.md).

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

- **Top bar**: name (click it to switch towns or create one), simulated date and time, population, play/pause, single
  step, speed (ticks per real second). If an error stops the town, a red bar shows
  it and can take the town back to its last snapshot. Also settings (name labels; overlays for
  hunger, energy, loneliness and wealth).
- **Town**: drag to pan, scroll to zoom, click a citizen or a building.
- **Inspect**: identity, activity, position, needs, finances, goals (progress,
  commitment, the plan for the coming days and what was tried before, and
  goals reached or given up), what experience taught them and why, recent
  decisions with their utility scores and factors, relationships in both
  directions, memories, beliefs with provenance, personality, action history.
  For a model mind: today's plan, what it is thinking about, and its latest
  decisions with who settled them and why.
  "Read their life story" opens a page about them (see below).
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
- **Society**: the directional relationship graph, goals set, reached and given
  up, how plans turn out, what citizens learn from experience, friendships and
  mood. With model minds in town, also how they fare next to everyone else, and
  how well the model keeps up with their questions.
- **Families**: couples with their children and how attached the two are,
  single people growing close, past couples, and founders who are related.
  Click anyone (or pick them from the list or on the map) for their family
  tree: grandparents, parents, partner, children and grandchildren, plus
  brothers and sisters, former partners, closest friends and rivals, with how
  each feels about the other. A partner who died is shown only if the couple
  had children, because the town keeps no other record of the partnership.
- **Government**: the founding drive or council, its leader, members,
  treasury, laws in force with what they collected or paid, every vote with
  its count and the proposer's reasons, and charts of support, membership,
  laws and the treasury. The citizen inspector shows each adult's civic view
  and how they voted, with their reasons.
- **Life story**: a page per citizen with a dated timeline of the moments that
  mattered, the people who mattered most and why, and where their money came from
  and went. "Turning points" hides the smaller moments. "Write a biography" sums
  the timeline up in one paragraph: by the model if the town uses one (one call,
  see [docs/DECISION_ENGINE.md](docs/DECISION_ENGINE.md) for the limits),
  otherwise by a template. Citizens never see it.
- **Performance** shows live elapsed time for each decision, conversation or
  biography request and the most recent 100 completed calls per simulation. The average
  and 95th percentile include failures, timeouts and time spent retrying.
  “Returned” means the provider answered, even if the simulation later rejected
  its output. Mock calls run locally. The panel refreshes once a second while
  open, even during a slow tick. Restarting the server or restoring a snapshot
  starts a fresh timing history.

## Development

```bash
cd backend
uv run pytest      # 604 tests, no network; set REPUBLIC_TEST_DATABASE_URL=postgresql+psycopg://...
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
- [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md): the experiment runner and its presets
- [docs/ROADMAP.md](docs/ROADMAP.md): progress checklist and what comes next

## Layout

```
backend/   Python package `republic` (engine, API), tests, Alembic migrations
frontend/  Next.js App Router, PixiJS town view and dashboard
docs/      design documents
```
