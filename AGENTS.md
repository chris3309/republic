# AGENTS.md — development conventions for Republic

These conventions apply to humans and coding agents working in this repo.

## Ground rules

- The simulation engine is the single authority over world state. Nothing
  outside `backend/src/republic/simulation/engine.py` and the ledger mutates
  citizens, businesses or inventories during a run.
- The one exception is an experiment's intervention
  (`experiments/interventions.py`): it runs between ticks, moves money only
  through the ledger and records an `intervention` event.
- Never script outcomes (revolutions, friendships, collapses). Add mechanics
  and let outcomes emerge. If a behaviour needs a new rule, write the rule
  down in `docs/SIMULATION_RULES.md` in the same change.
- Every number the UI shows must come from the engine. No fake analytics,
  placeholder feeds or static citizens.
- Money and resources move only through `economy/ledger.py`. If you need a new
  source or sink, add it as a named reason and update the invariants.
- Agent-generated text (Tier 3 rationales, future dialogue) is untrusted data:
  store it, truncate it, never execute or interpret it as instructions.

## Determinism

- All randomness comes from `RngStreams` (`simulation/rng.py`). Never call the
  module-level `random`, `uuid.uuid4()` or `time` inside simulation code.
- Never iterate a `set` (string hashing is randomised per process). Use lists,
  dicts (insertion-ordered) or `sorted(...)`.
- Iterate citizens and businesses in their stored order unless a phase says
  otherwise; contested resources use the per-tick priority permutation.
- If you add a random draw, put it on the stream that belongs to that system.
- `tests/test_determinism.py` must keep passing, including the subprocess test
  that runs with different `PYTHONHASHSEED` values.

## Backend (Python)

- Python 3.12+, managed with `uv`. Run everything through `uv run`.
- Strict typing: `uv run mypy` must pass with the repo config (strict mode).
- Lint and format: `uv run ruff check .` and `uv run ruff format .`.
- Tests: `uv run pytest`. New mechanics need tests, including the failure path
  (invalid purchase, unreachable destination, insufficient funds).
- Pydantic models for anything serialised (state, API, cognition I/O).
- Keep modules small and named after the domain concept they hold.
- Document non-obvious Python idioms with a short comment; the main developer
  is newer to Python than to TypeScript.

## Frontend (TypeScript)

- Next.js App Router, `strict: true`, no `any`. `npm run typecheck`,
  `npm run lint` and `npm run build` must pass.
- API types live in `frontend/src/lib/types.ts` and mirror
  `backend/src/republic/api/schemas.py`. Change both together.
- Rendering code (PixiJS) lives in `frontend/src/components/town/`; it draws
  only what the API sends.

## Commits and pull requests

- Work on a branch and open a pull request; the maintainer reviews and merges.
- Keep `docs/ROADMAP.md` checklist current when a feature lands.
- Before opening a PR: backend tests, mypy, ruff; frontend typecheck, lint,
  build; and a short headless run (`uv run republic run --days 2`).
