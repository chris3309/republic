"""One experiment as a program of its own, for the web server to start.

    python -m republic.experiments.job OUT_DIR WORKERS   < spec.json

It does what `republic experiment run` does, but tells its story in JSON, one
object a line on stdout: a `JobLine` with `run` for every finished run, and one
with `error` if the experiment could not be done. The results are in OUT_DIR
only once all of them are written. Until then every finished run is kept in a
hidden directory beside it, so that `save_finished` can still make a comparison of
them when the job was ended half-way.

Why not a thread of the server: a batch takes minutes of full CPU, and this way
it cannot slow the towns' event loop down, and stopping it is ending a process.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from pydantic import BaseModel

from republic.experiments.report import write_results
from republic.experiments.runner import ExperimentResult, RunResult, run_experiment
from republic.experiments.spec import ExperimentSpec


class FinishedRun(BaseModel):
    """One arm on one seed, done."""

    arm: str
    seed: int
    population: int
    runtime_seconds: float


class JobLine(BaseModel):
    run: FinishedRun | None = None
    error: str | None = None


def unfinished_dir(out: Path) -> Path:
    """Where results are written until they are complete."""
    return out.with_name(f".{out.name}")


def runs_dir(out: Path) -> Path:
    """Where finished runs are kept until all of them are done."""
    return out.with_name(f".{out.name}-runs")


def _run_file(out: Path, arm: str, seed: int) -> Path:
    return runs_dir(out) / f"{arm}-{seed}.json"


def save_finished(spec: ExperimentSpec, runs: list[FinishedRun], out: Path) -> bool:
    """Write the results of the seeds on which every arm had finished when the
    job was ended. Returns whether there were any. A comparison is made seed by
    seed, so a seed with an arm missing is left out."""
    done = {(r.arm, r.seed) for r in runs}
    seeds = [s for s in spec.seeds if all((a.name, s) in done for a in spec.arms)]
    if not seeds:
        return False
    found = [
        RunResult.model_validate_json(_run_file(out, a.name, s).read_text())
        for a in spec.arms
        for s in seeds
    ]
    result = ExperimentResult(
        spec=spec.model_copy(update={"seeds": seeds}),
        runs=found,
        runtime_seconds=round(sum(r.runtime_seconds for r in found), 2),
        workers=1,
        unfinished_seeds=[s for s in spec.seeds if s not in seeds],
    )
    shutil.rmtree(unfinished_dir(out), ignore_errors=True)  # the job was writing its own
    write_results(result, unfinished_dir(out))
    unfinished_dir(out).rename(out)
    return True


def _say(line: JobLine) -> None:
    print(line.model_dump_json(), flush=True)


def main(argv: list[str]) -> int:
    out, workers = Path(argv[0]), int(argv[1])

    runs_dir(out).mkdir(parents=True, exist_ok=True)

    def finished(r: RunResult) -> None:
        # Before it is announced: whoever hears of it can count on the file.
        _run_file(out, r.arm, r.seed).write_text(r.model_dump_json())
        _say(
            JobLine(
                run=FinishedRun(
                    arm=r.arm,
                    seed=r.seed,
                    population=int(r.final.get("population", 0)),
                    runtime_seconds=r.runtime_seconds,
                )
            )
        )

    try:
        spec = ExperimentSpec.model_validate_json(sys.stdin.read())
        # Never with a real model: nobody at the web page agreed to pay for one.
        result = run_experiment(spec, workers=workers, on_done=finished)
        write_results(result, unfinished_dir(out))
        unfinished_dir(out).rename(out)
    except Exception as exc:
        _say(JobLine(error=str(exc) or type(exc).__name__))
        raise  # the traceback goes to the server's log
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
