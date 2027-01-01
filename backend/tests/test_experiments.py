"""The experiment runner: specs, interventions, branching, reports and export."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from conftest import make_sim
from republic.agreements.keeping import is_immune
from republic.cli import main
from republic.cognition.openai_provider import DEFAULT_OPENAI_BASE_URL
from republic.experiments import interventions
from republic.experiments.presets import PRESETS, preset
from republic.experiments.report import load_results, render_markdown, summarize, write_results
from republic.experiments.runner import (
    ExperimentError,
    load_town,
    run_experiment,
)
from republic.experiments.spec import (
    Arm,
    ExperimentSpec,
    NudgeTrait,
    Redistribute,
    ReputationImmune,
    SetConfig,
    SetDeposit,
    SetMinds,
    SplitLanguages,
    build_config,
)
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants

SMALL = {"population": 10, "days": 2, "seeds": [1, 2]}


def spec_of(*arms: Arm, **kw: object) -> ExperimentSpec:
    return ExperimentSpec.model_validate({"name": "t", **SMALL, **kw, "arms": list(arms)})


def founders(sim: Simulation) -> list[str]:
    return [c.id for c in sim.state.citizens]


# -- specs ---------------------------------------------------------------------


def test_build_config_applies_overrides_and_government() -> None:
    spec = spec_of(Arm(name="base"))
    arm = Arm(
        name="x",
        government="off",
        overrides={"economy.initial_wealth_mean": 3000, "housing.enabled": False},
    )
    cfg = build_config(spec, arm, seed=9)
    assert cfg.seed == 9 and cfg.population == 10
    assert cfg.economy.initial_wealth_mean == 3000
    assert not cfg.housing.enabled and not cfg.institutions.enabled
    assert cfg.cognition.provider == "mock"


def test_build_config_rejects_unknown_paths_and_bad_values() -> None:
    spec = spec_of(Arm(name="base"))
    with pytest.raises(ValueError, match="unknown config path"):
        build_config(spec, Arm(name="x", overrides={"economy.no_such": 1}), 1)
    with pytest.raises(ValidationError):
        build_config(spec, Arm(name="x", overrides={"economy.initial_employment_rate": 2}), 1)


def test_spec_validation() -> None:
    with pytest.raises(ValidationError, match="unique"):
        spec_of(Arm(name="a"), Arm(name="a"))
    with pytest.raises(ValidationError, match="never happens"):
        spec_of(Arm(name="a"), Arm(name="b", interventions=[Redistribute(day=5)]))
    with pytest.raises(ValidationError, match="shared history"):
        spec_of(
            Arm(name="a"),
            Arm(name="b", interventions=[Redistribute(day=0)]),
            days=3,
            branch_day=1,
        )
    with pytest.raises(ValidationError, match="unknown government"):
        Arm(name="a", government="anarchy")


def test_real_models_need_permission() -> None:
    spec = spec_of(Arm(name="a"), Arm(name="b", overrides={"cognition.provider": "ollama"}))
    with pytest.raises(ExperimentError, match="mock"):
        run_experiment(spec, workers=1)


# -- interventions -----------------------------------------------------------------


def test_redistribute_equalises_and_conserves_money() -> None:
    sim = make_sim(population=12, seed=3)
    sim.run(20)
    before = sim.ledger.totals.model_dump()
    total = sum(c.balance for c in sim.alive)
    interventions.redistribute(sim, 1.0)
    balances = [c.balance for c in sim.alive]
    assert sum(balances) == total
    assert max(balances) - min(balances) <= 1
    assert check_invariants(sim) == []
    assert sim.ledger.totals.model_dump() != before  # the moves went through the ledger


def test_partial_redistribution_moves_part_of_the_way() -> None:
    sim = make_sim(population=12, seed=3)
    spread = max(c.balance for c in sim.alive) - min(c.balance for c in sim.alive)
    interventions.redistribute(sim, 0.5)
    after = max(c.balance for c in sim.alive) - min(c.balance for c in sim.alive)
    assert abs(after - spread / 2) <= 2
    assert check_invariants(sim) == []


def test_set_config_value_and_factor() -> None:
    sim = make_sim(population=8)
    f = founders(sim)
    interventions.apply(sim, SetConfig(path="economy.farm_food_per_worker_tick", factor=4), f)
    assert sim.cfg.economy.farm_food_per_worker_tick == pytest.approx(1.6)
    interventions.apply(sim, SetConfig(path="economy.initial_wage_per_tick", factor=1.5), f)
    assert sim.cfg.economy.initial_wage_per_tick == 14  # ints stay ints (9 x 1.5, rounded)
    interventions.apply(sim, SetConfig(path="agreements.enabled", value=False), f)
    assert sim.state.config.agreements.enabled is False  # the live config object
    with pytest.raises(ValueError, match="unknown config path"):
        interventions.apply(sim, SetConfig(path="economy.nope", value=1), f)
    with pytest.raises(ValueError, match="cannot change"):
        interventions.apply(sim, SetConfig(path="cognition.provider", value="openai"), f)
    with pytest.raises(ValidationError):
        interventions.apply(sim, SetConfig(path="conversation.max_turns", value=99), f)


def test_set_deposit() -> None:
    sim = make_sim(population=8)
    iv = SetDeposit(
        resource="wild_food", capacity_per_capita=60, regrowth_per_capita_per_day=10, fill=True
    )
    interventions.apply(sim, iv, founders(sim))
    dep = sim.deposit("wild_food")
    assert dep.capacity == 480 and dep.amount == 480 and dep.regrowth_per_day == 80
    interventions.apply(sim, SetDeposit(resource="wild_food", capacity_per_capita=1), [])
    assert dep.capacity == 8 and dep.amount == 8


def test_nudge_trait_clamps_and_names_the_citizen() -> None:
    sim = make_sim(population=8)
    f = founders(sim)
    c = sim.citizens[f[2]]
    old = c.personality.empathy
    interventions.apply(sim, NudgeTrait(citizen=2, trait="empathy", delta=0.01), f)
    assert c.personality.empathy == pytest.approx(min(1.0, old + 0.01))
    interventions.apply(sim, NudgeTrait(citizen=2, trait="empathy", delta=5), f)
    assert c.personality.empathy == 1.0
    with pytest.raises(ValueError, match="unknown trait"):
        interventions.apply(sim, NudgeTrait(trait="charm"), f)
    with pytest.raises(ValueError, match="no founding citizen"):
        interventions.apply(sim, NudgeTrait(citizen=99), f)


def test_ring_of_gyges_intervention() -> None:
    sim = make_sim(population=8)
    f = founders(sim)
    interventions.apply(sim, ReputationImmune(citizens=[1]), f)
    assert is_immune(sim, f[1]) and not is_immune(sim, f[0])
    interventions.apply(sim, ReputationImmune(everyone=True), f)
    assert all(is_immune(sim, c.id) for c in sim.alive)


def test_languages_split_households_and_block_conversation() -> None:
    sim = make_sim(population=12, seed=5)
    interventions.apply(sim, SplitLanguages(count=3), founders(sim))
    by_home: dict[str, set[int]] = {}
    for c in sim.alive:
        by_home.setdefault(c.home_id, set()).add(c.language)
    assert all(len(langs) == 1 for langs in by_home.values())  # households share one
    assert len({c.language for c in sim.alive}) == 3
    a = sim.alive[0]
    b = next(c for c in sim.alive if c.language != a.language)
    b.position = a.position
    b.location_id = a.location_id
    assert not sim.can_talk(a, b)
    b.language = a.language
    assert sim.can_talk(a, b)
    sim.run(30)
    assert check_invariants(sim) == []


def test_interventions_are_recorded_as_events() -> None:
    sim = make_sim(population=8)
    interventions.apply(sim, Redistribute(note="test"), founders(sim))
    ev = list(sim.log.recent)[-1]
    assert ev.type.value == "intervention" and ev.data["kind"] == "redistribute"


# -- runs ----------------------------------------------------------------------


def test_identical_arms_give_identical_runs_in_any_process() -> None:
    spec = spec_of(Arm(name="a"), Arm(name="b"))
    one = run_experiment(spec, workers=1)
    two = run_experiment(spec, workers=2)
    digest = {(r.arm, r.seed): r.digest for r in one.runs}
    assert digest == {(r.arm, r.seed): r.digest for r in two.runs}
    for seed in spec.seeds:
        assert digest[("a", seed)] == digest[("b", seed)]
    assert digest[("a", 1)] != digest[("a", 2)]
    summary = summarize(one)
    assert summary.arms[1].divergence == {1: None, 2: None}


def test_run_records_days_interventions_and_subjects() -> None:
    spec = spec_of(
        Arm(name="a"),
        Arm(name="reset", interventions=[Redistribute(day=1)]),
        subjects=[0],
    )
    res = run_experiment(spec, workers=1)
    reset = res.runs_of("reset")[0]
    assert [row["day"] for row in reset.daily] == [1.0, 2.0]
    assert len(reset.daily_digests) == 2
    assert reset.interventions[0].startswith("day 1: ")
    assert reset.invariant_violations == []
    assert reset.subjects[0].index == 0
    assert "survival_rate" in reset.final and "worst_off_balance" in reset.final
    base = res.runs_of("a")[0]
    assert base.daily_digests[0] == reset.daily_digests[0]  # same until the reset
    assert base.daily_digests[1] != reset.daily_digests[1]
    assert summarize(res).arms[1].divergence[1] == 2


def test_branching_continues_the_shared_history_exactly() -> None:
    plain = spec_of(Arm(name="a"), days=3, seeds=[4])
    branched = spec_of(
        Arm(name="a"),
        Arm(name="b", overrides={"economy.forage_food_per_tick": 0.9}),
        days=3,
        seeds=[4],
        branch_day=1,
    )
    unbroken = run_experiment(plain, workers=1).runs[0]
    res = run_experiment(branched, workers=1)
    a, b = res.runs_of("a")[0], res.runs_of("b")[0]
    assert a.start_day == 1 and a.days == 2
    assert a.digest == unbroken.digest  # restoring the snapshot changed nothing
    assert any("forage_food_per_tick" in line for line in b.interventions)
    assert a.daily[-1]["population"] == unbroken.daily[-1]["population"]


def test_snapshot_start_reseed_and_mock_switch(tmp_path: Path) -> None:
    sim = make_sim(population=10, seed=2)
    sim.run(50)  # mid-day on purpose
    state = json.loads(sim.snapshot_json())
    state["config"]["cognition"]["provider"] = "ollama"
    path = tmp_path / "town.json"
    path.write_text(json.dumps(state))
    loaded, notes = load_town(path.read_text())
    assert loaded.cognition.provider.name == "mock" and notes

    same = spec_of(Arm(name="a"), snapshot=str(path), days=1)
    res = run_experiment(same, workers=1)
    assert res.runs[0].digest == res.runs[1].digest  # same past, same streams
    assert res.runs[0].provider == "mock"
    fresh = spec_of(Arm(name="a"), snapshot=str(path), days=1, reseed=True)
    res = run_experiment(fresh, workers=1)
    assert res.runs[0].digest != res.runs[1].digest  # same past, different futures
    with pytest.raises(ValidationError, match="government"):
        spec_of(Arm(name="a"), Arm(name="b", government="off"), snapshot=str(path))


def _town_saved_with_openai(tmp_path: Path, **stats: int) -> Path:
    """A small town's snapshot, as if it had been run with OpenAI."""
    sim = make_sim(population=20, seed=2)
    sim.run(96)
    state = json.loads(sim.snapshot_json())
    state["config"]["cognition"].update(provider="openai", model="gpt-4o-mini")
    state["cognition"]["stats"].update(stats)
    path = tmp_path / "town.json"
    path.write_text(json.dumps(state))
    return path


def test_town_saved_with_openai_needs_no_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "")  # an empty value counts as not set
    monkeypatch.setenv("OPENAI_BASE_URL", DEFAULT_OPENAI_BASE_URL)
    path = _town_saved_with_openai(tmp_path)
    spec = spec_of(Arm(name="a"), snapshot=str(path), days=1, seeds=[1])
    assert run_experiment(spec, workers=1).runs[0].provider == "mock"
    # Allowed to use the model, but unable to: say so instead of quietly
    # comparing arms in which every model call fails.
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        run_experiment(spec, workers=1, allow_models=True)


def test_money_spent_on_a_model_does_not_limit_the_free_mock(tmp_path: Path) -> None:
    budget = SimulationConfig().cognition.total_cost_budget_micro_usd
    path = _town_saved_with_openai(tmp_path, cost_micro_usd=budget, peak_call_micro_usd=budget)
    sim, _ = load_town(path.read_text())
    before = sim.cognition.state.stats.model_copy()
    sim.run(3 * 96)
    after = sim.cognition.state.stats
    assert after.calls > before.calls
    assert after.budget_denials == before.budget_denials


@pytest.mark.parametrize("tick_minutes", [15, 25, 50])
def test_interventions_come_right_before_the_days_planning(
    tick_minutes: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also when the tick length does not divide a day, and after a branch."""
    seen: list[tuple[int, int, int, int]] = []
    real = interventions.apply

    def spy(sim: Simulation, iv: interventions.Intervention, founders: list[str]) -> str:
        late = sim.clock.minute_of_day - 6 * 60
        seen.append((iv.day, sim.clock.day, sim.state.last_planning_day, late))
        return real(sim, iv, founders)

    monkeypatch.setattr(interventions, "apply", spy)
    days = [2, 6, 11]
    spec = spec_of(
        Arm(name="a", overrides={"tick_minutes": tick_minutes}),
        Arm(
            name="b",
            overrides={"tick_minutes": tick_minutes},
            interventions=[Redistribute(day=d, share=0.1) for d in days],
        ),
        days=12,
        seeds=[1],
        population=6,
        branch_day=1,
    )
    run = run_experiment(spec, workers=1).runs_of("b")[0]
    assert [day for day, *_ in seen] == days
    for asked, clock_day, last_planned, late in seen:
        assert clock_day == asked and last_planned == asked - 1
        assert 0 <= late < tick_minutes  # the first tick at or after 06:00
    assert run.start_day == 1 and len(run.daily) == 11
    # Each row is taken when its day is over, not some ticks before.
    assert [row["day"] for row in run.daily] == [float(d) for d in range(2, 13)]


def test_systems_added_since_can_be_compared_and_switched_off_mid_run() -> None:
    """Goals, plans and reflection: their metrics reach the report, and turning
    them off partway leaves a valid town."""
    off = [
        SetConfig(day=1, path=f"{section}.enabled", value=False)
        for section in ("goals", "planning", "reflection")
    ]
    spec = spec_of(
        Arm(name="a"),
        Arm(name="off", interventions=off),
        Arm(name="same", interventions=[SetConfig(day=1, path="goals.influence", factor=1.0)]),
        days=4,
        population=16,
        seeds=[1],
        focus=["goals_set", "plans_made", "reflections"],
    )
    res = run_experiment(spec, workers=1)
    assert all(r.invariant_violations == [] for r in res.runs)
    base, off_run = res.runs_of("a")[0], res.runs_of("off")[0]
    for metric in ("goals_set", "plans_made", "reflections"):
        assert off_run.final[metric] == off_run.daily[0][metric]  # nothing after day 1
        assert base.final[metric] > off_run.final[metric]
    summary = summarize(res)
    assert summary.metrics[:3] == ["goals_set", "plans_made", "reflections"]
    # An intervention that changes nothing leaves the history as it was.
    assert summary.arms[2].divergence == {1: None}


def test_every_preset_runs() -> None:
    assert len(PRESETS) == 18
    for name in PRESETS:
        spec = preset(name)
        assert spec.question and spec.limitations and len(spec.arms) >= 2
        # Shrink the preset: tiny town, two days, every change on day 1.
        data = spec.model_dump()
        for arm in data["arms"]:
            for iv in arm["interventions"]:
                iv["day"] = min(iv["day"], 1)
        data.update(population=8, days=2, seeds=[1])
        small = ExperimentSpec.model_validate(data)
        res = run_experiment(small, workers=1)
        assert len(res.runs) == len(spec.arms)
        assert all(r.invariant_violations == [] for r in res.runs), name
        text = render_markdown(summarize(res))
        assert spec.title in text


# -- model minds ---------------------------------------------------------------


def test_two_arms_that_differ_only_in_who_has_a_model_mind() -> None:
    spec = spec_of(
        Arm(name="rules"),
        Arm(name="minds", overrides={"minds.founders": [0, 2], "minds.wait": True}),
        Arm(name="later", interventions=[SetMinds(day=1, citizens=[1])]),
        days=2,
        groups={"asked": [0, 2], "others": [1, 3, 500]},  # there is no number 500
    )
    res = run_experiment(spec, workers=1)
    rules, minds, later = (res.runs_of(a.name)[0] for a in spec.arms)
    assert rules.groups["asked"]["model_calls"] == 0
    assert minds.groups["asked"]["model_calls"] > 0
    assert minds.groups["others"]["model_calls"] == 0
    assert later.groups["others"]["model_calls"] > 0
    assert later.daily_digests[0] == rules.daily_digests[0]  # the same until day 1
    assert "now decides by a model" in later.interventions[0]
    summary = summarize(res)
    assert summary.arms[1].groups_vs_baseline["asked"]["model_calls"].mean > 0
    assert "## Groups of founders" in render_markdown(summary)


def test_the_minds_baseline_never_uses_a_model() -> None:
    """Also when the experiment runs with a real provider for the other arm."""
    spec = preset("minds")
    for arm, provider, talk in zip(spec.arms, ("mock", "ollama"), (0.0, 0.25), strict=True):
        overrides = {"cognition.provider": "ollama", **arm.overrides}
        cfg = build_config(spec, arm.model_copy(update={"overrides": overrides}), seed=1)
        assert (cfg.cognition.provider, cfg.conversation.model_share) == (provider, talk)


def test_minds_can_be_given_back_to_the_rules() -> None:
    sim = make_sim(population=6)
    ids = founders(sim)
    interventions.apply(sim, SetMinds(everyone=True), ids)
    assert all(c.mind == "model" for c in sim.alive)
    interventions.apply(sim, SetMinds(everyone=True, mind="rules"), ids)
    before = sim.state.minds.next_no
    sim.run(20)
    assert sim.state.minds.next_no == before  # nobody is asked anything


def test_cli_estimates_calls_and_takes_any_setting(capsys: pytest.CaptureFixture[str]) -> None:
    args = ["estimate-minds", "--citizens", "6", "--days", "1", "--seconds-per-call", "10"]
    assert main([*args, "--set", "minds.founders=[0]", "--json"]) == 0
    estimate = json.loads(capsys.readouterr().out)
    assert estimate["model_minds"] == 1 and estimate["calls_per_day"] > 0
    assert main(args) == 0
    assert "Planning the day" in capsys.readouterr().out
    assert main([*args, "--model-share", "0"]) == 2
    assert main([*args, "--set", "minds.no_such=1"]) == 2
    assert main(["run", "--citizens", "6", "--days", "1", "--model-share", "0.5", "--quiet"]) == 0
    assert "model minds      3" in capsys.readouterr().out


# -- reports and export --------------------------------------------------------


def test_report_ranks_and_exports(tmp_path: Path) -> None:
    spec = spec_of(
        Arm(name="a"),
        Arm(name="eq", overrides={"economy.initial_wealth_distribution": "equal"}),
        rank_by=["worst_off_balance"],
        focus=["gini", "worst_off_balance"],
    )
    res = run_experiment(spec, workers=1)
    summary = write_results(res, tmp_path)
    assert summary.metrics[:2] == ["gini", "worst_off_balance"]
    means = {a.arm: a.stats["worst_off_balance"].mean for a in summary.arms}
    assert summary.ranking == sorted(means, key=lambda k: -means[k])
    eq = summary.arms[1]
    assert eq.vs_baseline["gini"].n == 2 and eq.vs_baseline["gini"].mean < 0
    for name in ("experiment.json", "results.json", "summary.json", "report.md"):
        assert (tmp_path / name).exists()
    with (tmp_path / "runs.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 4 and {r["arm"] for r in rows} == {"a", "eq"}
    with (tmp_path / "daily.csv").open() as f:
        daily = list(csv.DictReader(f))
    assert len(daily) == 4 * 2 and "population" in daily[0]
    again = load_results(tmp_path)
    assert again.runs[0].digest == res.runs[0].digest
    report = (tmp_path / "report.md").read_text()
    assert "## Ranking" in report and "Δ" in report


def test_cli_experiment_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["experiment", "list"]) == 0
    assert "ring_of_gyges" in capsys.readouterr().out
    assert main(["experiment", "show", "great_reset"]) == 0
    shown = ExperimentSpec.model_validate_json(capsys.readouterr().out)
    assert shown.name == "great_reset"
    out = tmp_path / "fw"
    small = ["--seeds", "1", "--days", "2", "--citizens", "8", "--workers", "1"]
    code = main(
        ["experiment", "run", "free_will", *small, "--out", str(out), "--arms", "replay", "--quiet"]
    )
    assert code == 0
    res = load_results(out)
    assert [r.arm for r in res.runs] == ["baseline", "replay"]
    assert main(["experiment", "report", str(out), "--metrics", "population"]) == 0
    assert "Population" in capsys.readouterr().out
    assert main(["experiment", "run", "great_reset", "--days", "5", "--quiet"]) == 2
    assert main(["experiment", "run", "no_such_thing"]) == 2
