"""One experiment as a program of its own, for the web server to start.

    python -m republic.experiments.job OUT_DIR WORKERS   < spec.json

It does what `republic experiment run` does, but tells its story in JSON, one
object a line on stdout: a `JobLine` with `run` for every finished run, and one
with `error` if the experiment could not be done. The results are in OUT_DIR
only once all of them are written.

Why not a thread of the server: a batch takes minutes of full CPU, and this way
it cannot slow the towns' event loop down, and stopping it is ending a process.
"""

from __future__ import annotations

import sys
from pathlib import Path

from pydantic import BaseModel

from republic.experiments.report import write_results
from republic.experiments.runner import RunResult, run_experiment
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


def _say(line: JobLine) -> None:
    print(line.model_dump_json(), flush=True)


def main(argv: list[str]) -> int:
    out, workers = Path(argv[0]), int(argv[1])

    def finished(r: RunResult) -> None:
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
