# Experiments

An experiment asks one question by running the same town several times: a
**baseline** and one or more **variants** (arms), each on several **seeds**.
Arms with the same seed start from the same town (same citizens, houses and
random streams), so whatever differs between them comes from what the arm
changed. The runner then writes a comparison report and the raw data.

Batch runs always use the free **mock** Tier 3 provider, whatever `.env`
says. An arm can ask for a real model only through an explicit
`cognition.provider` override, and the runner refuses that unless you pass
`--allow-models`.

## From the web page

Open **experiments** from the start page (http://localhost:3000/experiments).
Pick a preset, the versions to compare with its baseline, the seeds, the days and
the number of citizens, and start it. The page shows which towns are done, then the
comparison: the same numbers as `report.md`, which is there in full too.

![The comparison on the web page](experiments-comparison.png)

- One experiment runs at a time, in processes of its own (up to four, leaving
  one processor for the towns). Towns that are running still share the computer
  with it.
- Results go to `EXPERIMENTS_DIR` (default `runs/experiments`, seen from where the
  server was started; `./runs` with Docker Compose), in the files described
  below. Experiments run on the command line into the same directory are listed too.
- An experiment that is stopped, or still running when the server shuts down,
  keeps the seeds on which every version had finished; the report says which are
  missing. If there are none, it leaves no results.
- Only the presets can be started from the page, always on the mock provider. For
  specs of your own, saved towns and real models use the command line.

## Running one on the command line

```bash
cd backend
uv run republic experiment list                      # the fifteen presets
uv run republic experiment run ring_of_gyges         # 5 seeds, 40 citizens, 60 days
uv run republic experiment run automation --seeds 10 --days 90 --workers 4
uv run republic experiment run tower_of_babel --arms babel --seeds 3   # baseline + babel only
uv run republic experiment report runs/experiments/ring_of_gyges-20261228-101500
```

With Docker, run it in a one-off backend container and keep the results on
your machine:

```bash
docker compose run --rm -v "$PWD/runs:/app/runs" backend \
  republic experiment run great_reset --out runs/great_reset
```

Runs go to a pool of processes (up to 4 by default, `--workers N`). On an
Apple M1 Pro one 40-citizen, 60-day run takes one to two minutes with several
going at once; the Great Reset at its default size (2 arms, 5 seeds) took just
under three minutes with `--workers 5`, and a four-arm preset takes about twice
that. Shorter tries: `--days 30 --seeds 3`.

`--days` must leave room for the preset's changes: the Great Reset happens on
day 30, so it needs at least 31 days.

## What you get

Each run writes a results directory (default
`runs/experiments/NAME-DATE-TIME/`):

| File | What is in it |
|---|---|
| `report.md` | The comparison to read (also printed at the end of the run). |
| `summary.json` | The same comparison as numbers. |
| `runs.csv` | One row per run: arm, seed, digest and every final metric. |
| `daily.csv` | One row per run per day: every metric at the end of that day. |
| `results.json` | Everything, to re-render the report (`experiment report`). |
| `experiment.json` | The spec that ran, to run it again (`experiment run experiment.json`). |

The report has:

- **Results**: each metric's mean over seeds (± standard deviation) per arm,
  and for each variant the *paired* difference from the baseline (Δ): seed
  by seed, variant minus baseline, averaged. A `*` marks a difference at
  least twice its standard error over three or more seeds. That is a rough
  guide, not a significance test; with few seeds and a noisy town, run more
  seeds before trusting a small effect.
- **Over time**: the first three metrics day by day.
- **Divergence**: for each variant and seed, the first day its history
  (every event, leaving out the experiment's own markers) differs from the
  baseline's. An arm that changes nothing is identical on every seed. The
  first difference can be tiny, such as one conversation's recorded quality,
  so read it together with the results.
- **Followed citizens**: for experiments about one person (Ring of Gyges,
  Free Will), that founding citizen's fate in each arm.
- **Groups of founders**: for experiments with `groups` (Minds), how each group
  of founding citizens fared in each arm, against the same people in the
  baseline.
- **Planted beliefs**: for experiments that plant one (Rumours), how many people
  it reached and through how many mouths, how it changed on the way, and which
  decisions it entered. Rules: [SIMULATION_RULES.md §19](SIMULATION_RULES.md).
- **Ranking**: for experiments with `rank_by` (Veil of Ignorance).
- **What this experiment cannot capture yet**: the preset's limits.

Besides the engine's metrics, every day records `survival_rate` (founders
alive), `poorest_start_survival` (the fifth of founders who started poorest),
`worst_off_balance`, `p10_balance`, `bottom_20_wealth_share` and
`deaths_<cause>` for every cause of death.

## The presets

| Preset | Arms | What changes |
|---|---|---|
| `garden_of_eden` | baseline, eden, fall | Ten times the wild food, regrowing fifteen times as fast and four times quicker to gather; in *fall* the woods return to normal on day 30. |
| `tower_of_babel` | baseline, babel | On day 20 households are dealt into four languages; people with different languages cannot talk. |
| `ring_of_gyges` | baseline, ring, everyone | The first founding citizen (or everyone) breaks promises with no effect on their reputation. Follows that citizen. |
| `ring_of_gyges_with_theft` | baseline, ring, everyone | The same in a town where people can steal (SIMULATION_RULES.md §18): whoever wears the ring is never seen, suspected or fined. |
| `crime_and_punishment` | baseline, jail, executions | People can steal in all three towns. A council can only fine them; or also vote for jail; or for the death penalty as well (SIMULATION_RULES.md §18). 40 days. |
| `punishment_from_the_start` | baseline, jail, executions | The same question, but every council starts with a fine for theft, and in the other two towns also with 5 days in jail, or with death for a first theft (`institutions.founding_laws`). It can repeal them. 40 days. |
| `veil_of_ignorance` | baseline, equal_start, no_government, philosopher_king | Four towns ranked by how the poorest at the start fared, then the worst-off person. |
| `state_of_nature` | baseline, no_government, state_of_nature | People can steal in all three towns. No council; then also no housing market and no citizen-run businesses. |
| `automation` | baseline, automation | Farm and workshop workers produce four times as much from day 20. |
| `philosopher_king` | baseline, philosopher_king, ruler, no_government | Who governs: a council of the citizens' own making, the wisest adult, an ordinary citizen, or nobody. |
| `great_reset` | baseline, reset | Savings made equal on day 30. |
| `free_will` | baseline, replay, nudge | *replay* changes nothing (it must match the baseline exactly); *nudge* makes one citizen 0.001 more outgoing. |
| `minds` | all_rules, half_model | Every second founder has a model mind (DECISION_ENGINE.md §7). Compares the two halves with each other and with the same people in the other arm. 30 citizens, 30 days, 3 seeds. |

| `rumours` | baseline, empty_shop, bad_word, false_accusation | On day 10 one citizen comes to believe that the grocery is empty, that a neighbour is no good, or that this neighbour stole. People can steal in all four towns. 30 days. |
| `epidemic` | baseline, epidemic, harsh_epidemic | Two people fall ill on day 10, and it spreads by contact; in the third town it is twice as hard on the body. 40 days. |
| `strangers` | baseline, rich_stranger, poor_strangers | One person with 20,000 credits, or eight with 100 each, arrive on day 10. All three towns have spare houses. 40 days. |
| `drought` | baseline, drought | Farms yield about a third from day 10 to day 24. 40 days. |
| `word_of_mouth` | baseline, advice, advice_with_theft | People pass on what experience taught them and children learn from their parents (SIMULATION_RULES.md §22); in the third town people can also steal. 30 days. |

`uv run republic experiment show NAME` prints any preset as JSON.

### What the presets cannot do yet

- **Veil of Ignorance**: the veil is yours, not the citizens'. Citizens still
  judge laws from their own position; deciding behind a veil inside the
  simulation would need a new kind of vote.
- **State of Nature**: people can steal, but there is no violence and no fighting
  over land, and the founding farm, grocery and workshop always exist with no
  owner, so it cannot become a war of all against all.
- **Crime and punishment**: the towns only differ from the day a council passes
  such a law, and many never do, so look at the laws of each run. There is no
  revenge and no escape, and nobody changes for better or worse in jail.
- **Ring of Gyges**: broken promises are the only wrong a citizen can do; the
  version with theft adds stealing. Children born later do not wear the ring.
- **Tower of Babel**: languages cannot be learned and nobody translates; a
  council still meets across languages.
- **Automation**: the machines are free; nobody buys or maintains them.
- **Great Reset**: only money is shared out, not houses or businesses.
- **Free Will**: the engine is deterministic, so this measures how much a tiny
  difference in someone changes history, not choice outside cause and effect.
- **Minds**: on the mock, a model mind follows the rules' own choice three times
  out of four and picks at random otherwise, so differences between the halves
  say nothing about a real model. The two halves share one town and affect each
  other. The baseline never uses a model, also when the other arm has a real one.
- **Rumours**: nobody plants a belief on purpose, since citizens do not lie about
  facts. "Decisions it entered" sees direct effects only, not what follows from them.
- **Epidemic**: nobody keeps away from the ill, there are no healers, and no law
  against an epidemic. The numbers are made up, not those of a real illness.
- **Strangers**: nobody treats a newcomer differently for being one.
- **Drought**: only the farms suffer, and nobody lays in stores.
- **Word of mouth**: advice is about what people learn from experience, never a
  skill or a view of the world as a whole, and nobody gives false advice on
  purpose. Founders are adults, so upbringing barely shows in 30 days.
- All of them run on the mock provider by default.

## Writing your own

Start from a preset (`experiment show great_reset > mine.json`), edit it and
run `experiment run mine.json`. A spec:

```json
{
  "name": "rent_cap",
  "title": "Rent cap",
  "question": "Does capping rents at 15 a day reduce homelessness?",
  "population": 40,
  "days": 60,
  "seeds": [1, 2, 3, 4, 5],
  "focus": ["homeless", "evictions", "mean_rent", "home_ownership_rate"],
  "arms": [
    {"name": "baseline", "description": "No cap."},
    {
      "name": "cap",
      "description": "Rents capped at 15 a day from day 10.",
      "interventions": [{"kind": "rent_cap", "day": 10, "per_day": 15}]
    }
  ]
}
```

An arm can have:

- `overrides`: config values set before the town is built, as dotted paths
  into `SimulationConfig` (see `backend/src/republic/simulation/config.py`),
  e.g. `{"economy.initial_wealth_mean": 3000, "housing.enabled": false}`.
- `government`: `free`, `forbidden`, `off`, `philosopher_king` or `ruler`.
- `interventions`: changes on a given day (at 06:00, before the day's
  planning). Rules: [SIMULATION_RULES.md §16](SIMULATION_RULES.md).

| `kind` | Fields | Effect |
|---|---|---|
| `set` | `path`, `value` or `factor` | Change one config value mid-run (only values the engine reads during the run matter). |
| `deposit` | `resource` (`wild_food`, `timber`), `capacity_per_capita`, `regrowth_per_capita_per_day`, `fill` | Change a natural resource. |
| `redistribute` | `share` (0..1) | Move everyone's savings that share of the way to the average. |
| `nudge_trait` | `citizen` (founder index), `trait`, `delta` | Change one personality trait. |
| `languages` | `count` | Deal households into that many languages. |
| `reputation_immune` | `citizens` (founder indices) or `everyone` | The Ring of Gyges. |
| `rent_cap` | `per_day` (null removes it) | Cap rents. |
| `evictions` | `allowed` | Allow or forbid evictions. |
| `plant_belief` | `citizen` (founder index), `belief`, `confidence` | Make someone believe something, and follow it. See below. |
| `illness` | `citizens` (founder indices) | They fall ill, and others can catch it. How catching and how bad: `illness.*` in `overrides`. |
| `newcomer` | `count`, `money`, `food` (each), `age`, `mind` | New adults come to live in town. |
| `minds` | `citizens` (founder indices) or `everyone`, `mind` (`model`, `rules`) | Give citizens a model mind, or give them back the rules. To differ from the start, set `minds.founders` in `overrides`. |

A planted `belief` is one of:

```json
{"type": "fact", "topic": "food_price", "factor": 2}
{"type": "fact", "topic": "hiring", "at": "workshop", "value": 5}
{"type": "opinion", "of": 5, "affinity": -0.8}
{"type": "accusation", "thief": 5, "victim": null, "others_there": [6, 7], "portions": 2}
```

A fact's `topic` is `food_price`, `food_stock` (both at the grocery), `hiring`, `wage`
(`at` the `farm`, `grocery` or `workshop`) or `wild_food`, with either a `value` or a
`factor` of the truth. People are founder indices; an accusation without a `victim` is
about the grocery, and needs `{"crime.enabled": true}` in `overrides`.

A drought is a `set` on the harvest, and another to end it:

```json
{"kind": "set", "day": 10, "path": "economy.farm_food_per_worker_tick", "factor": 0.35}
{"kind": "set", "day": 24, "path": "economy.farm_food_per_worker_tick", "value": 0.4}
```

Experiment-level options: `focus` (metrics shown first), `subjects` (founder
indices to follow), `groups` (named lists of founder indices to compare),
`rank_by` (rank arms by these metrics, higher first),
`limitations` (notes for the report).

## Branching

**From a shared history** (`"branch_day": 20`): every seed first runs the
baseline up to day 20, then each arm continues from a snapshot of that
moment and applies its own `overrides` there (only values the engine reads
during the run have an effect then). All interventions must come on or after
the branch day, and arms keep the baseline's government. The baseline
continues exactly as if it had never been saved.

**From a saved town** (`--from snapshot.json`, or `"snapshot"` in a spec):
every arm starts from that town, for example one saved with
`republic run --out runs/demo` or exported from the API. Days count from the
moment it was saved, and its founders for the report are the citizens alive
then. Without `--reseed` every seed continues the same way (the snapshot
holds its random streams), so one seed is enough; with `--reseed` each seed
gives the town fresh random streams: different futures of the same past.
A town saved with OpenAI or Ollama is switched to the mock provider unless
you pass `--allow-models`, so it needs no API key or model server, and what it
had spent on that model does not count against the mock's budgets.

## In code

```python
from pathlib import Path

from republic.experiments.presets import preset
from republic.experiments.report import write_results
from republic.experiments.runner import run_experiment
from republic.experiments.spec import ExperimentSpec

spec = ExperimentSpec.model_validate({**preset("great_reset").model_dump(), "days": 45})
result = run_experiment(spec, workers=4)
summary = write_results(result, Path("runs/reset"))  # also returns the comparison
```
