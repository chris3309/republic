# Republic — Architecture

This document describes how Republic is put together, why, and where future
systems plug in. It is written for a developer who is fluent in TypeScript,
Java and C but newer to Python; Python-specific concepts are explained in
"Python notes" boxes.

## 1. Guiding constraints

1. **The engine is the only authority.** World state lives in one place
   (`WorldState`) and only the engine mutates it. Agents, including any future
   LLM, *propose* actions; the engine validates and applies them.
2. **Deterministic by default.** Given a seed and a config, a run produces the
   same event stream on any machine running the same code. All randomness comes
   from named, seeded RNG streams. Nothing iterates a Python `set` of strings
   (string hashing is randomised per process, see `PYTHONHASHSEED`).
3. **Headless first.** The simulation runs from the command line with no
   database, server or browser. The API and UI are clients of the engine.
4. **Everything shown is computed.** Every event, statistic and chart in the UI
   originates from the engine. There are no hardcoded feeds.
5. **Conservation is checked, not assumed.** Money and food move only through a
   ledger that records sources and sinks; invariant checks run in tests and in
   the benchmark.

## 2. Repository layout

```
republic/
  backend/
    src/republic/
      simulation/    engine, tick lifecycle, config, RNG streams, clock,
                     conflict resolution, snapshots, invariants, runner
      world/         tile grid, procedural town generation, pathfinding
      agents/        citizen model, population generation, needs, actions,
                     perception, Tier 1 routines, Tier 2 utility scoring,
                     goals kept across days and their pull on choices,
                     plans that spread steps over several days,
                     experiences, reflection and what it teaches,
                     social interaction, multi-turn and group conversations
      cognition/     Tier 3 provider interface, mock, OpenAI and Ollama providers, budgets,
                     recording and replay
      minds/         citizens whose decisions a model makes: who they are, the
                     registry of decision kinds, the queue and its answers,
                     day plans, wording, call estimates
      economy/       ledger (money + resources), businesses, market rules,
                     citizen-run businesses (founding, ownership, closure)
      memory/        memories and beliefs (subjective agent knowledge)
      demographics/  aging and life stages, old-age mortality, attachment and
                     partnerships, family planning, pregnancy and birth,
                     household care for children, estates
      agreements/    promises, deals and meetings: terms, offers made in
                     conversation, keeping and breaking, word of mouth
      crime/         theft: what can be stolen, witnesses and suspicion,
                     accusations, laws against it, guards, sentences (fines,
                     jail, executions) and the town jail
      rumours/       beliefs an experiment plants in someone: planting them, and
                     following who hears them and what they do to decisions
      illness/       an illness that spreads by contact (experiments only)
      housing/       property records and leases, rent and evictions, the
                     housing market (listings, renting, buying), sleeping rough
      institutions/  Organization base type (Business is the first kind),
                     councils founded by citizens: civic views, founding
                     drives, meetings, votes and pluggable law types
      events/        event model, event log, human-readable messages
      analytics/     aggregate metrics (Gini, unemployment, ...)
      experiments/   arms, seeds and mid-run interventions, the parallel batch
                     runner, comparison reports, presets (docs/EXPERIMENTS.md)
      story/         one citizen's life told from the record: timeline, people,
                     money trail, and a biography written on demand
      persistence/   SQLAlchemy models, repository, database setup
      api/           FastAPI app, simulation manager, WebSockets
      cli.py         `republic` command (run, benchmark, serve)
    alembic/         database migrations
    tests/
  frontend/          Next.js App Router + PixiJS town view + dashboard
  docs/
  docker-compose.yml
```

The spec suggested `backend/src/simulation/...` directly. We add one package
level (`backend/src/republic/...`) because Python resolves imports by package
name; a top-level package called `simulation` or `api` would collide with other
installed libraries. This is the standard "src layout".

> **Python notes — packages.** A directory with an `__init__.py` is a package,
> roughly a Java package. `from republic.economy.ledger import Ledger` imports
> the `Ledger` class from `backend/src/republic/economy/ledger.py`. `uv` installs
> the project in editable mode, so code changes take effect without reinstalling.

## 3. The world state

`WorldState` (in `simulation/state.py`) is a Pydantic model holding everything
needed to continue a run:

- clock (tick index, tick length, start date)
- the town (grid, locations)
- citizens (identity, personality, needs, economy, cognition, social state)
- businesses
- housing: one property record per house (owner, title history, lease,
  asking rent and price) and the market's runtime rules
- ledger counters and the tail of recent transactions
- cognition budgets and the cognition recording
- RNG stream states
- the running digest of the event stream

Snapshots are `WorldState.model_dump_json()`. Restoring a snapshot and
continuing produces exactly the events the original run would have produced;
a test enforces this.

> **Python notes — Pydantic.** Pydantic models are classes with typed fields
> that validate input and serialise to JSON, similar to a Zod schema bound to a
> class. We use them for state, API payloads and LLM response validation.
> Fields are mutable; validation happens when a model is built from data
> (snapshot load, API request, LLM output), not on every assignment.

Objective facts (what is true) live in `WorldState`. Subjective knowledge
(what a citizen *believes*) lives inside each citizen's `beliefs` and
`memories`. A citizen can believe the grocery sells food at 55 credits when the
real price is now 70; they find out when they get there.

## 4. The tick lifecycle

`Simulation.step()` runs one tick (15 simulated minutes by default) through
eleven explicit phases:

| # | Phase | Module |
|---|-------|--------|
| 1 | Update environment: clock, daily business planning, resource regrowth, notice board | `simulation/engine.py`, `economy/business.py` |
| 2 | Update physiological needs | `agents/needs.py` |
| 3 | Generate individual observations | `agents/perception.py` |
| 4 | Generate proposed actions (Tier 1/2/3) | `agents/routine.py`, `agents/utility.py`, `cognition/` |
| 5 | Resolve competing actions | `simulation/resolution.py` |
| 6 | Validate actions | `simulation/engine.py` (`_validate`) |
| 7 | Apply state transitions | `simulation/engine.py`, `economy/market.py`, `agents/conversation.py`, `agreements/keeping.py` (handovers, attendance and deadlines, after the tick's conversations) |
| 8 | Record events | `events/log.py` |
| 9 | Update memories and relationships | `memory/store.py`, `agents/conversation.py` |
| 10 | Calculate aggregate metrics | `analytics/metrics.py` |
| 11 | Broadcast state changes | `TickResult` handed to listeners (API/WebSocket) |

Phases 5–7 are interleaved for contested resources: claims are processed in a
priority order and each claim is validated against the state as it is at that
moment (so the second buyer sees the stock the first buyer left). See
`DECISION_ENGINE.md` §5.

### Avoiding execution-order bias

All citizens decide in phase 4 against the same start-of-tick world. In phase
5 the engine draws a fresh random permutation of citizens from the
`resolution` RNG stream. That permutation is the priority order for every
contested resource that tick (grocery stock, job openings, conversation
partners, wild food, wage payments from a short-funded business). Because the
order is re-drawn every tick, no citizen is systematically favoured by their
ID or creation order, and the order is still reproducible from the seed.

## 5. Randomness

`simulation/rng.py` derives independent `random.Random` streams from the master
seed by hashing `"{seed}:{stream name}"`. Streams: `init`, `decisions`,
`resolution`, `social`, `cognition`, `world`, `demographics`, `business`, `housing`, `civics`, `agreements`, `goals`, `plans`, `minds`, `crime`, `illness`, `newcomers`. Separate streams mean that adding
a random draw in, say, social interaction does not shift every later decision.
Stream states are saved in snapshots.

## 6. Cognition tiers

See `DECISION_ENGINE.md`. In short: Tier 1 routines (no randomness, no LLM),
Tier 2 utility scoring with softmax selection, Tier 3 a `CognitionProvider`
called only for significant situations. The MVP ships a deterministic mock
provider. Every Tier 3 response is recorded so a run can be replayed with
`ReplayCognitionProvider` without calling a model again.

Citizens with a model mind (`minds/`, DECISION_ENGINE.md §7) put their bigger
decisions to the model through a queue. The tick does not wait for it: answers
are used at the start of the first tick after they arrive, before the day's
planning, and the engine checks each one again. Real time decides only *when* an
answer arrives. The tick it was used in is recorded, so a replay is exact.
Between ticks, `SimulationController` (and `run_headless`) asks the queue whether
the next one should start later for the model to keep up (`holds_back`).

### What an agent can see

During phase 3, `agents/perception.py` records what each awake citizen can
observe. In phase 4 the engine asks `agents/observe_choices.py` for a frozen
`RoutineObservation`. If the citizen needs a new intention, the engine builds
a `CitizenObservation` with personal facts, estimates, known places and
route costs. Both types live in `agents/observation.py`. They contain no live
citizens, businesses, world state or callbacks.

The routine, utility scorer, civic candidates and escalation checks consume
these views. The engine supplies the softmax draw, records the choice and
applies any change. Tier 3 receives a limited `CitizenContext` and actions
described from the same scored options. If the call fails, Tier 2 uses the
original scores. Actual availability and prices are checked when actions
execute. The engine rebuilds these views from saved state after a reload.

Goals live on the citizen (`goals`, `past_goals`) and in snapshots.
`agents/goals.py` takes them on, measures them and ends them;
`agents/goal_choices.py` turns the `HeldGoal`s in a `CitizenObservation` into
factors and never sees the citizen. Progress is measured from what the citizen
knows (`agents/goal_measures.py`), so a goal cannot leak an unseen price or
vacancy into a choice.

A goal may carry a `plan`. Right before a decision the engine calls
`plans.look_ahead`, which follows up the plans a citizen has, makes missing
ones and returns the view with the step that is due. `agents/plans.py` keeps
plans, statistics and lessons; `agents/planning.py` compares approaches and
finds free days, and only sees the `CitizenObservation` and a few estimates
(`Prospects`). When an action succeeds, the engine calls `plans.did` to tick
off the matching step. A plan never acts by itself.

Learning runs in three steps, each in its own module. `agents/experience.py`
follows what a citizen set out to do (`attempt`) and judges it once it is over;
the engine reports results next to the calls to `plans.did`, and conversations
report their tone. `agents/reflection.py` turns `experiences` into `insights`
when the citizen goes to bed or rests at home. `agents/insight_choices.py`
turns insights into factors; through `leanings` in the `CitizenObservation` it
sees numbers only. None of this draws random numbers, so it has no stream.
`agents/advice.py` (off by default) lets insights spread: the conversation's
`advise` move and children's upbringing write into a listener's `insights`
with the part that rests on hearsay kept in `heard`, and it adds the `word` and
`council` experiences that agreements and the council's ledger calls report.

When adding a decision factor, specify how a citizen learns it and what
happens if it is missing. Add the field at the perception boundary and test
both an unseen change and a subsequent observation in `tests/test_perception.py`.

## 7. Economy

`economy/ledger.py` is the only code that changes balances or inventories.
Money moves with `transfer()`; it can only be created by the recorded
`genesis` source at initialisation. Food and raw materials are created by
`produce()` (farming, harvesting, foraging) and destroyed by `consume()`
(eating, farm inputs). The ledger keeps cumulative totals so the invariant
`current total = genesis + produced − consumed` can be checked every tick.
Currency is an integer number of credits.

Businesses (`economy/business.py`) are organizations with a balance, an
inventory, employees, a wage and prices. They follow transparent rules (price
moves with stock, wages move with cash runway, hiring and layoffs follow cash),
documented in `SIMULATION_RULES.md`. Nothing guarantees they stay solvent.

Citizens can found their own (`economy/founding.py`): a daily decision, then
an action the engine validates at the site. Start-up capital moves from the
founder's savings into the business's account; building on an empty lot buys
raw materials from a workshop and uses them up, and the engine rewrites those
map tiles (`Simulation.build_premises`; the API sends the new map with the
next tick). Owners (`economy/ownership.py`) price, invest, draw and owe
arrears; `economy/closure.py` winds a business down and hands it to an heir.
Closed businesses stay in `WorldState.businesses` for history;
`Simulation.open_businesses` lists the trading ones.

**Hooks for institutions.** A town council or similar acts on businesses
without touching their code:

- `market.clamp_price` and `market.wage_floor` are the one place prices and
  wages meet the laws in force (`institutions/rules.py`: a council's price cap
  and minimum wage). Every pricing and wage rule goes through them, owners'
  included.
- `DailyStats.profit` (revenue − wages − purchases) on `biz.yesterday`, and
  `biz.owner_id`, `capital_invested`, `owner_drawn`, for a profit tax or
  dividends tax. A tax is a `ledger.transfer` to the institution's account.
- `BusinessesConfig` holds the knobs experiments need (start-up capital,
  bankruptcy threshold, whether founding businesses can fail, draw shares,
  `enabled`).

### Agreements

`agreements/` holds promises and deals as data the engine checks: an
`Agreement` is a list of `Term`s (deliver credits or food to someone, or be
somewhere, in a window; optionally repeating). Conversations only propose
offers built by `agreements/offers.py`; `keeping.make_agreement` forms them
(immediate parts through the ledger, all or nothing) and `keeping.tick`
resolves them. Other systems can create agreements directly with
`make_agreement`: a repeating credits delivery is a private loan repayment
or rent, a repeating wage delivery against attendance a job offer. (The
housing market keeps its own leases in `housing/`.) Open agreements and the
counters live in `WorldState.agreements`, so snapshots carry them.

## 8. Institutions

`institutions/organization.py` defines `Organization`: members, leadership,
rules, resources (via the ledger), objectives and a history of records.
`Business` extends it, and so does `Institution` (`institutions/models.py`):
an organization with a decision procedure (majority vote or decree), a
leader, laws, a treasury and a history of votes. The first kind is the town
council (SIMULATION_RULES.md §9):

- `civics.py` is the only module that founds institutions, changes their
  membership or holds meetings. Citizens reach it through three new Tier 2
  intentions (found, join, attend) and actions (`found`, `join`, `attend`)
  that the engine validates like any other; the engine calls `civics.daily`
  at 06:00 and `civics.after_actions` at the end of phase 7.
- `rules.py` holds the law types. Each `RuleType` says which variants a
  citizen might propose and how they judge it. Both use a frozen `Outlook`
  built from the citizen's personal knowledge, including any treasury balance
  heard at a meeting. The engine enforces laws daily through the
  ledger, at enactment, and through two market hooks
  (`adjust_price`, `adjust_wage`) that `economy/market.py` calls. New law
  types (rent control, business licences, ...) register with `register_rule`.
- The treasury is the institution's ledger account; taxes and aid are named
  transfers, and invariants count institutions as holders.

The housing market (`housing/`) leaves hooks for institutions and
agreements: `housing.rules.set_rent_cap` and `set_evictions` change rules
stored in the world state (a council can pass a rent cap or ban evictions);
rent and sales are ledger transfers with reasons `rent` and
`house_purchase` and the house as `ref`, so a tax can be computed from the
ledger; and `Lease.origin` records how a lease began, so a lease agreed in
conversation can be created and later checked. Houses are not ledger
resources (they are never created or destroyed); ownership is a title record
per house with its history, checked by the invariants.

## 9. Persistence

The engine never touches the database. `persistence/` stores:

- `simulations` — id, name, seed, config, status, current tick
- `snapshots` — full `WorldState` JSON (stored as text: it is written and read whole)
- `events` — append-only event log
- `event_actors` — one row per citizen or business named in an event, so one
  citizen's history is an indexed query
- `transactions` — every money and resource movement, indexed by who paid and
  who was paid
- `metrics` — periodic aggregate metrics
- `cognition_records` — every Tier 3 request/response, tokens and cost, and for
  model minds the kind of decision, who settled it, why, and when it was asked
- `biographies` — life stories summed up on demand, and what each attempt cost.
  The simulation never reads them

SQLAlchemy 2.0 typed ORM models; Alembic migrations in `backend/alembic` run
automatically when the server starts. PostgreSQL is the target (Docker Compose);
SQLite works for local runs without Docker and for tests, because we only use
portable column types (`JSON` becomes `JSONB` on PostgreSQL). The API tests run
against both.
pgvector is not used yet (no embeddings in the MVP); the Docker image already
includes it.

Branching from history (roadmap) is "load snapshot at tick T, create a new
simulation id with it, optionally change config, continue". Snapshots already
carry everything needed.

## 10. API and real-time updates

`api/manager.py` holds running simulations in memory. Each runs in an asyncio
background task that calls `step()` at the requested speed on a worker thread, persists
events, transactions and metrics at the end of every tick, saves a snapshot
every simulated day, and pushes a compact per-tick delta to WebSocket
subscribers.

An error inside a tick leaves the world half-changed, so the town stops for good:
the controller logs it and keeps it in `failure` (shown by the app), play, step and
saving a snapshot answer 409, and nothing of that tick is saved. Restoring a
snapshot, or restarting the server, takes the town on from its last snapshot.

- REST: list/create simulations, world map, citizen detail, events with
  filters, metrics history, controls (pause, resume, step, speed), snapshots,
  councils, drives and votes (`GET /api/simulations/{id}/civics`), couples,
  family links and feelings (`GET /api/simulations/{id}/families`, built by
  `api/families.py`).
- `GET /api/simulations/{id}/minds`: model minds against rule-based ones, and
  the queue (waiting, done, late and fallbacks by kind).
- `GET /api/simulations/{id}/citizens/{citizen_id}/story`: a citizen's life
  (see "Life stories" below). `POST .../story/summary` has a short biography
  written.
- WebSocket `/ws/simulations/{id}`: an initial full state, then one message per
  tick with citizen positions, paths (for smooth interpolation), activities,
  new events and metrics.

- `GET /api/experiments/presets`, `GET` and `POST /api/experiments`,
  `GET /api/experiments/{id}` and `POST .../stop`: experiments from the web page
  (`api/experiments.py`). Each runs as a process of its own
  (`experiments/job.py`), one at a time, and finished ones are read from the
  results directories the command line writes too.
- `GET /api/new-town/founders?population=&seed=`: who that seed would draw, by
  home, so that the start page can offer them for renaming. Creates nothing. The
  names and ages picked go into `founders` of `POST /api/simulations`.
- `GET /api/new-town`: what the start page suggests for a new town (the
  server's DEFAULT_* settings), the population limits, the minutes in a tick,
  and the model a new town would use, with the reason it can't be set up if
  it can't.

On startup the server resumes simulations from their latest snapshot. With
none, it waits for the app's start page (`/` in the frontend) to found a town;
`CREATE_FIRST_TOWN=true` makes it create a 20-citizen town itself, as for a
server used without the app. Each town is shown at `/town/{id}`.

**Views while a tick runs.** With a real model a tick can take as long as the
model does. The world must not be read halfway through a tick, so with any
provider but the mock, `api/finished_views.py` keeps the views as JSON from the
end of the last finished tick, and requests are answered from those at once:

- civics, relationships, families, agreements and minds are built once per tick;
- citizen details are rebuilt for the citizens opened in the last 60 seconds
  (at most 32). Everyone else is refreshed oldest first in a small share of the
  tick's time (5%, at most half a second), so a citizen nobody opened lately
  may be shown from a few ticks back.

Every such response says which tick it shows (`as_of_tick`; the event and
metric lists, which are plain arrays, use the header `X-As-Of-Tick`). Mock
ticks take milliseconds, so there a request waits for the tick to end instead,
and no views are built that nobody asked for. Event, metric and snapshot lists
only read the database, on a worker thread, and never wait for a tick.

**Life stories.** `story/` puts a citizen's life together from what the run
recorded, and changes nothing. It has two sources, joined in `story/build.py`:

- *Facts* from the world at the end of a tick: who they are, how they feel about
  others, what they remember and learned. They are kept like citizen details.
- The *record* in the database up to that tick: their events and their money.
  Every tick is saved before its views are built, so the record is never behind.

`story/timeline.py` has one rule per kind of event that belongs in a life story,
with a weight. A new mechanic joins the story by adding a rule. Turning points
(weight 0.7 and up) are always told, up to 60 moments in all. What keeps
happening, such as promises broken to the same person, is told once with how
often. Of smaller moments there are at most 8 of each kind, and the page says how
many were left out. The words are those of the event log.

`story/people.py` picks up to 8 people by family ties, the strength of feelings
(bad ones count as much), promises, and the strongest memory. `story/money.py`
adds up every credit in and out, by reason. The trail matches the balance:
`before + in - out = balance`, where `before` is 0 for a complete record.

A branched town has only its own rows, so its stories read the source's history
up to the branch (`Repository.lineage`). If the source has since been restored to
an earlier day, those rows are gone. The story then says from which day the
record begins, and `before` holds what they had by then.

**Timings.** `GET /api/simulations/{id}/performance` reports how long the last
200 ticks took, and per endpoint how long recent requests took and how much of
that was waiting for a tick (`api/timings.py`). `republic benchmark-views`
measures the same with a pretend slow model: it starts a server on a temporary
database and opens the views while ticks run.

> **Python notes — asyncio.** `async def` functions are coroutines, like JS
> `async` functions; FastAPI runs them on an event loop. The engine itself is
> plain synchronous code; the manager runs it on a worker thread. An endpoint
> written as plain `def` also runs on a worker thread, which is why the ones
> that only query the database are written that way.

## 11. Frontend

Next.js App Router with strict TypeScript, Tailwind and shadcn/ui-style
components. The town is drawn with PixiJS from the map the API sends: tiles,
buildings and citizens are generated procedurally in code (an original pixel
style, no external art). Citizen sprites interpolate along the path the engine
reported, so movement is smooth even at one tick per second. Panels: top bar
(time, population, speed, controls), citizen and building inspectors, filtered
event feed, family trees, and an economy dashboard drawn with small SVG charts from the
metrics history.

Each citizen has a page of their own at `/town/{id}/citizen/{citizen id}`
(`components/story/`) with their life story. `/town/{id}?citizen={citizen id}`
opens the town with someone selected.

Panels read through one cache per simulation (`lib/viewCache.ts`). A tab shows
the last data it had at once and refreshes behind it, with an "As of 17:45,
2 ticks ago" note. There is one request at a time per view, stopped when the
panel closes; polling pauses while the page is hidden, and a view that already
shows the latest tick is not asked for again. Ticks from the WebSocket are
collected and drawn at most four times a second (`lib/pendingTicks.ts`), and
charts are drawn again only when new metrics arrive.

## 12. Dependencies and what we deliberately left out

- **Mesa** is not used. Mesa's value is its scheduler and spaces; our tick
  lifecycle needs simultaneous decisions with an explicit conflict-resolution
  phase, which Mesa's activation schedulers do not model, and our grid needs
  costed pathfinding and buildings. Adopting Mesa would mean working around it.
  It can still be used later for batch-run tooling.
- **LiteLLM** is not a dependency. OpenAI and Ollama are called directly with
  `httpx` (one POST each); see DECISION_ENGINE.md, "Why not LiteLLM (yet)".
  The mock provider stays the default, so nothing calls a paid API unless you
  choose a provider and give it a key.
- **pgvector** waits until semantic memory retrieval needs embeddings.

## 13. Main technical risks

| Risk | Mitigation |
|------|------------|
| Hidden nondeterminism (set ordering, dict ordering, float drift) | Named RNG streams; no set iteration; event-stream digest test run under two different `PYTHONHASHSEED` values |
| Economy collapses or explodes trivially | Transparent rules, all parameters in config, invariants, a 30-day benchmark that reports outcomes rather than hiding them |
| Event volume grows without bound | Events go to sinks (DB, JSONL); the in-memory log keeps a bounded tail |
| LLM outputs trying to change state | LLMs return a choice among engine-listed actions, validated by schema and again by the engine |
| UI and engine drifting apart | UI renders only engine data; shared TypeScript types mirror API schemas |
