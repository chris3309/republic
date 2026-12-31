"""Experiments started and read from the web page.

The desk runs one experiment at a time, as a separate process
(`experiments/job.py`), and follows it from a thread. Finished experiments are
read from the results directories, which are the same ones, with the same files,
that `republic experiment run` writes: what ran on the command line shows up on
the page too, and results survive a restart of the server. An experiment that is
stopped keeps the seeds on which every arm had finished, as a finished one with
fewer seeds. Without any, or if it failed, there are no results, and it is
remembered until the next one.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from republic.api.schemas import (
    ExperimentArm,
    ExperimentPreset,
    ExperimentState,
    ExperimentSummary,
    ExperimentView,
    StartExperiment,
)
from republic.experiments.job import FinishedRun, JobLine, runs_dir, save_finished, unfinished_dir
from republic.experiments.presets import PRESETS
from republic.experiments.report import Summary, label, render_markdown
from republic.experiments.spec import ExperimentSpec

log = logging.getLogger("republic.experiments")


class ExperimentRunningError(RuntimeError):
    """Another experiment is running."""


def preset_views() -> list[ExperimentPreset]:
    out = []
    for name, make in PRESETS.items():
        spec = make()
        out.append(
            ExperimentPreset(
                name=name,
                title=spec.title or name,
                question=spec.question,
                description=spec.description,
                population=spec.population,
                days=spec.days,
                seeds=spec.seeds,
                arms=[
                    ExperimentArm(
                        name=a.name,
                        description=a.description,
                        min_days=max((iv.day + 1 for iv in a.interventions), default=1),
                    )
                    for a in spec.arms
                ],
            )
        )
    return out


def spec_for(body: StartExperiment) -> ExperimentSpec:
    """The preset with what the page changed about it. The baseline always runs.

    Raises KeyError for an unknown preset or arm, ValueError if it cannot run.
    """
    if body.preset not in PRESETS:
        raise KeyError(f"there is no experiment called {body.preset!r}")
    spec = PRESETS[body.preset]()
    arms = spec.arms
    if body.arms is not None:
        for name in body.arms:
            if name not in {a.name for a in spec.arms}:
                raise KeyError(f"{body.preset} has no arm called {name!r}")
        arms = [a for a in spec.arms if a.name in body.arms or a is spec.baseline]
    changes = {
        "arms": arms,
        "seeds": body.seeds,
        "days": body.days or spec.days,
        "population": body.population or spec.population,
    }
    try:
        return ExperimentSpec.model_validate({**spec.model_dump(), **changes})
    except ValidationError as exc:
        said = "; ".join(e["msg"].removeprefix("Value error, ") for e in exc.errors())
        raise ValueError(said) from exc


def web_workers() -> int:
    """Up to four processes, leaving a processor for the towns and the page."""
    return max(1, min(4, (os.cpu_count() or 1) - 1))


class _Job:
    """The experiment running now, or the last one if it has no results."""

    def __init__(self, spec: ExperimentSpec, out: Path) -> None:
        self.spec = spec
        self.out = out
        self.state: ExperimentState = "running"
        self.error: str | None = None
        self.runs: list[FinishedRun] = []
        self.started = time.monotonic()
        self.ended: float | None = None
        self.stopping = False
        # A session (process group) of its own, so that `stop` can end the
        # job together with its worker processes.
        self.process = subprocess.Popen(
            [sys.executable, "-m", "republic.experiments.job", str(out), str(web_workers())],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            start_new_session=True,
        )
        self.thread = threading.Thread(target=self._follow, name=f"exp-{out.name}", daemon=True)
        self.thread.start()

    def _follow(self) -> None:
        stdin, stdout = self.process.stdin, self.process.stdout
        assert stdin is not None and stdout is not None
        with contextlib.suppress(BrokenPipeError):  # it ended at once; see below
            stdin.write(self.spec.model_dump_json())
            stdin.close()
        for text in stdout:
            try:
                line = JobLine.model_validate_json(text)
            except ValidationError:
                log.warning("unexpected output from %s: %s", self.out.name, text.rstrip())
                continue
            if line.run is not None:
                self.runs.append(line.run)
            self.error = line.error or self.error
        code = self.process.wait()
        stdout.close()
        if self.stopping and not self.out.exists():
            try:
                save_finished(self.spec, self.runs, self.out)
            except (OSError, ValueError):
                log.exception("could not keep what %s had finished", self.out.name)
        for left in (unfinished_dir(self.out), runs_dir(self.out)):
            shutil.rmtree(left, ignore_errors=True)
        self.ended = time.monotonic()
        # The state goes last: once it is not "running", the rest is settled.
        if self.out.exists():
            self.state = "finished"
        elif self.stopping:
            self.state = "stopped"
        else:
            self.error = self.error or f"the experiment ended unexpectedly (exit code {code})"
            self.state = "failed"

    def stop(self) -> None:
        self.stopping = True
        if sys.platform == "win32":
            self.process.kill()
        else:
            # The group is named after its first process.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self.process.pid, signal.SIGKILL)
        self.thread.join(timeout=10)

    def summary(self) -> ExperimentSummary:
        spec = self.spec
        return ExperimentSummary(
            id=self.out.name,
            title=spec.title or spec.name,
            question=spec.question,
            state=self.state,
            population=spec.population,
            days=spec.days,
            seeds=spec.seeds,
            arms=[a.name for a in spec.arms],
            runs_done=len(self.runs),
            runs_total=len(spec.arms) * len(spec.seeds),
            elapsed_seconds=round((self.ended or time.monotonic()) - self.started, 1),
            error=self.error,
        )


class ExperimentDesk:
    def __init__(self, directory: Path) -> None:
        # Absolute: the job must write where the server reads.
        self.directory = directory.resolve()
        self._lock = threading.Lock()  # for starting and stopping
        self._job: _Job | None = None

    def start(self, spec: ExperimentSpec) -> ExperimentSummary:
        with self._lock:
            if self._job is not None and self._job.state == "running":
                raise ExperimentRunningError(
                    "an experiment is already running; wait for it to finish, or stop it"
                )
            self.directory.mkdir(parents=True, exist_ok=True)
            self._job = _Job(spec, self._new_dir(spec))
            return self._job.summary()

    def _new_dir(self, spec: ExperimentSpec) -> Path:
        name = f"{spec.name}-{time.strftime('%Y%m%d-%H%M%S')}"
        out, n = self.directory / name, 2
        while out.exists():
            out, n = self.directory / f"{name}-{n}", n + 1
        return out

    def stop(self, experiment_id: str) -> ExperimentSummary:
        """Raises KeyError if there is no such experiment. Stopping one that has
        ended already changes nothing."""
        with self._lock:
            job = self._job
            if job is not None and job.out.name == experiment_id and job.state == "running":
                job.stop()
        return self.view(experiment_id).experiment

    def shutdown(self) -> None:
        with self._lock:
            if self._job is not None and self._job.state == "running":
                self._job.stop()

    def _unsaved(self) -> _Job | None:
        """The job, unless it finished: then its results are on disk."""
        job = self._job
        return job if job is not None and job.state != "finished" else None

    def listed(self) -> list[ExperimentSummary]:
        """The one running (or stopped, or failed) first, then the finished ones,
        newest first."""
        job = self._unsaved()
        found: list[tuple[float, ExperimentSummary]] = []
        for path in self._saved():
            if job is not None and path == job.out:
                continue
            read = _read(path)
            if read is not None:
                found.append((_finished_at(path), _saved_summary(path, read)))
        found.sort(key=lambda pair: (-pair[0], pair[1].id))
        return [*([job.summary()] if job else []), *(s for _, s in found)]

    def view(self, experiment_id: str) -> ExperimentView:
        """Raises KeyError if there is no such experiment."""
        job = self._unsaved()
        if job is not None and job.out.name == experiment_id:
            return ExperimentView(experiment=job.summary(), runs=list(job.runs))
        for path in self._saved():  # only names that are there, never a path from outside
            if path.name == experiment_id and (summary := _read(path)) is not None:
                return ExperimentView(
                    experiment=_saved_summary(path, summary),
                    comparison=summary,
                    labels={m: label(m) for m in [*summary.metrics, *summary.rank_by]},
                    report=render_markdown(summary),
                )
        raise KeyError(experiment_id)

    def _saved(self) -> list[Path]:
        if not self.directory.is_dir():
            return []
        return [
            p
            for p in self.directory.iterdir()
            if not p.name.startswith(".") and (p / "summary.json").is_file()
        ]


def _read(path: Path) -> Summary | None:
    try:
        return Summary.model_validate_json((path / "summary.json").read_text())
    except (OSError, ValueError):
        log.warning("cannot read the experiment in %s", path)
        return None


def _finished_at(path: Path) -> float:
    # Not summary.json, which `republic experiment report --write` writes again.
    spec = path / "experiment.json"
    return (spec if spec.exists() else path / "summary.json").stat().st_mtime


def _saved_summary(path: Path, s: Summary) -> ExperimentSummary:
    runs = sum(len(a.seeds) for a in s.arms)
    return ExperimentSummary(
        id=path.name,
        title=s.title,
        question=s.question,
        state="finished",
        population=s.population,
        days=s.days,
        seeds=s.seeds,
        arms=[a.arm for a in s.arms],
        runs_done=runs,
        runs_total=runs,
        finished_at=datetime.fromtimestamp(_finished_at(path), UTC),
    )
