"""How long do the inspector and the town tabs take while a model is slow?

`republic benchmark-views` starts the real server on this machine with a
temporary database and a pretend model whose every answer takes a fixed time,
lets the town run, and opens the views the way the browser does. It needs no
model, no key and no network. Wall-clock time is the thing measured here, so
the numbers differ between machines and runs; nothing in the simulation
reads them.

Python notes: `with` blocks clean up when they end, like try/finally. A daemon
thread does not keep the program alive once the main thread has finished.
"""

from __future__ import annotations

import socket
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path

import httpx
import uvicorn
from pydantic import BaseModel

from republic.api.app import create_app
from republic.api.manager import SimulationManager
from republic.api.settings import Settings
from republic.api.timings import Spread
from republic.cognition.factory import ProviderSettings
from republic.cognition.mind import MindRequest
from republic.cognition.mock import MockCognitionProvider
from republic.cognition.provider import CognitionRequest, ProviderResult
from republic.cognition.speech import EVERYONE, SpeechRequest, SpeechResponse
from republic.simulation.engine import Simulation, TickResult

START_TICKS = 44  # begin at 11:00, when people are up and talking
SPEED = 32.0
PAUSE_BETWEEN_REQUESTS = 0.25


class SlowProvider:
    """Answers like the mock, but only after `seconds`, as a slow model would."""

    name = "slow:pretend"

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self._rules = MockCognitionProvider()

    def decide(self, request: CognitionRequest) -> ProviderResult:
        time.sleep(self.seconds)
        return self._rules.decide(request)

    def answer(self, request: MindRequest) -> ProviderResult:
        time.sleep(self.seconds)
        return self._rules.answer(request)

    def speak(self, request: SpeechRequest) -> ProviderResult:
        time.sleep(self.seconds)
        line = SpeechResponse(move=request.moves[0].id, to=EVERYONE, text="Let me think.")
        return ProviderResult(raw_text=line.model_dump_json())


class ViewBenchmark(BaseModel):
    citizens: int
    call_seconds: float
    seconds: float
    ticks: Spread
    views: dict[str, Spread]
    failures: int


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


def _time_ticks(sim: Simulation) -> list[float]:
    """Time every tick from here on, without touching the engine."""
    durations: list[float] = []
    step = sim.step

    def timed() -> TickResult:
        started = time.monotonic()
        try:
            return step()
        finally:
            durations.append(time.monotonic() - started)

    sim.step = timed  # type: ignore[method-assign]
    return durations


def run_view_benchmark(
    citizens: int = 30,
    seconds: float = 25.0,
    call_seconds: float = 1.0,
    timeout_seconds: float = 20.0,
) -> ViewBenchmark:
    port = _free_port()
    with tempfile.TemporaryDirectory() as folder:
        app = create_app(
            Settings(
                create_first_town=True,
                database_url=f"sqlite:///{Path(folder) / 'views.db'}",
                default_population=citizens,
                default_speed=SPEED,
            )
        )
        # Never the provider from the environment: this must not call a real model.
        app.state.manager.provider_settings = ProviderSettings(cognition_provider="mock")
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        try:
            while not server.started:
                if not thread.is_alive():
                    raise RuntimeError("the server did not start")
                time.sleep(0.05)
            return _measure(
                app.state.manager, port, citizens, seconds, call_seconds, timeout_seconds
            )
        finally:
            server.should_exit = True
            thread.join(timeout=60)


def _measure(
    manager: SimulationManager,
    port: int,
    citizens: int,
    seconds: float,
    call_seconds: float,
    timeout_seconds: float,
) -> ViewBenchmark:
    (managed,) = manager.sims.values()
    sim = managed.sim
    base = f"http://127.0.0.1:{port}/api/simulations/{managed.id}"
    with httpx.Client(timeout=300) as client:
        client.post(f"{base}/control", json={"action": "pause"}).raise_for_status()
        # Warm up on the rules: reach the late morning quickly, with some history.
        steps = max(1, (START_TICKS - sim.clock.tick) % sim.clock.ticks_per_day)
        client.post(f"{base}/control", json={"action": "step", "steps": steps}).raise_for_status()
        # One tick with the model still quick, as after any other finished tick.
        provider = SlowProvider(0.0)
        sim.cognition.provider = provider
        client.post(f"{base}/control", json={"action": "step"}).raise_for_status()
        sim.cfg.cognition.timeout_seconds = timeout_seconds
        # Every conversation is voiced, so that nearly every tick waits.
        sim.cfg.conversation.model_share = 1.0
        sim.cfg.conversation.model_turns_per_day = 10_000
        provider.seconds = call_seconds
        ticks = _time_ticks(sim)
        client.post(f"{base}/control", json={"action": "resume"}).raise_for_status()

    person = sim.state.citizens[0].id
    paths = {
        "citizen": f"/citizens/{person}",
        "life story": f"/citizens/{person}/story",
        "civics": "/civics",
        "relationships": "/relationships",
        "families": "/families",
        "agreements": "/agreements",
        "events of one citizen": f"/events?citizen_id={person}&limit=300",
        "metrics": "/metrics",
    }
    timings: dict[str, list[float]] = {name: [] for name in paths}
    failures: list[str] = []
    stop_at = time.monotonic() + seconds

    def open_view(name: str) -> None:
        # One request at a time per view, like one open tab.
        with httpx.Client(timeout=300) as client:
            while time.monotonic() < stop_at:
                started = time.monotonic()
                try:
                    client.get(base + paths[name]).raise_for_status()
                except httpx.HTTPError as exc:
                    failures.append(f"{name}: {exc}")
                timings[name].append(time.monotonic() - started)
                time.sleep(PAUSE_BETWEEN_REQUESTS)

    workers = [threading.Thread(target=open_view, args=(name,)) for name in paths]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    finished = list(ticks)
    with httpx.Client(timeout=300) as client, suppress(httpx.HTTPError):
        client.post(f"{base}/control", json={"action": "pause"})
    return ViewBenchmark(
        citizens=citizens,
        call_seconds=call_seconds,
        seconds=seconds,
        ticks=Spread.of(finished),
        views={name: Spread.of(t) for name, t in timings.items()},
        failures=len(failures),
    )


def print_benchmark(report: ViewBenchmark) -> None:
    print(
        f"{report.citizens} citizens, a pretend model that takes {report.call_seconds:g} s per "
        f"answer, watched for {report.seconds:g} s"
    )
    print(f"{'':<24}{'count':>7}{'p50 ms':>9}{'p95 ms':>9}{'max ms':>9}")
    for name, s in {"tick": report.ticks, **report.views}.items():
        print(f"{name:<24}{s.count:>7}{s.p50_ms:>9}{s.p95_ms:>9}{s.max_ms:>9}")
    if report.failures:
        print(f"{report.failures} requests failed")
