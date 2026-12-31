"""A written biography, on demand: asked for, kept, and paid for apart from the town.

- It is written from the timeline and nothing else (cognition/biography.py).
- It is kept in the database and used again until someone asks for a new one and
  the timeline has changed. The simulation never reads it.
- What it costs may not go over the town's money caps, nor over a small budget of
  its own. It is not booked on the town, because the town would then decide
  differently depending on who looks at it. So a run can cost at most its own cap
  plus `biography_cost_budget_micro_usd`.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable

from republic.cognition.biography import BiographyRequest, Note, parse_biography
from republic.cognition.mock import MockCognitionProvider
from republic.cognition.provider import ProviderResult
from republic.cognition.service import CognitionService, QueueFullError
from republic.persistence.models import BiographyRow
from republic.persistence.repository import Repository
from republic.simulation.config import StoryConfig
from republic.story.facts import StoryFacts
from republic.story.models import Summary, Timeline

MAX_NOTES = 30  # keeps the prompt short enough for a slow local model


class NoBiographyError(Exception):
    """It was not written. `status` is the HTTP status that says why best."""

    def __init__(self, status: int, reason: str) -> None:
        super().__init__(reason)
        self.status = status


def notes_from(timeline: Timeline) -> list[Note]:
    heaviest = sorted(timeline.moments, key=lambda m: (-m.weight, m.seq))[:MAX_NOTES]
    notes = []
    for m in sorted(heaviest, key=lambda m: (m.tick, m.seq)):
        text = m.text
        if m.times > 1:
            text = f"{text.removesuffix('.')} ({m.times} times, until day {m.until_day})."
        notes.append(Note(day=m.day, text=text, weight=m.weight))
    return notes


def fingerprint(timeline: Timeline) -> str:
    """Changes whenever a biography would be written from different notes."""
    text = "\n".join(f"{n.day} {n.text}" for n in notes_from(timeline))
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def kept_summary(repo: Repository, sim_id: str, citizen_id: str, now: str) -> Summary | None:
    """The biography on file, if any. `now` is the timeline's fingerprint today."""
    row = repo.latest_biography(sim_id, citizen_id)
    return None if row is None else _view(row, now)


def _view(row: BiographyRow, now: str) -> Summary:
    return Summary(
        text=row.text or "",
        written_by=row.provider,
        tick=row.tick,
        day=row.day + 1,
        up_to_date=row.timeline_hash == now,
    )


def write_summary(
    repo: Repository,
    service: CognitionService,
    cfg: StoryConfig,
    sim_id: str,
    facts: StoryFacts,
    timeline: Timeline,
    still_there: Callable[[], bool] = lambda: True,
) -> Summary:
    """Have a biography written, unless the one on file still fits.

    May take as long as a model call. `still_there` says whether the town still
    is where it was: a biography of days it was taken back from is not kept.
    """
    now = fingerprint(timeline)
    kept = kept_summary(repo, sim_id, facts.id, now)
    if kept is not None and kept.up_to_date:
        return kept
    request = BiographyRequest(
        citizen_id=facts.id,
        tick=facts.as_of_tick,
        name=f"{facts.first_name} {facts.last_name}",
        pronouns=f"{facts.sex.they}/{facts.sex.them}",
        alive=facts.alive,
        notes=notes_from(timeline),
        max_tokens=cfg.biography_max_tokens,
    )
    # A town that does not use a model gets the template. So does a replay, which has
    # no model to ask. One whose model cannot be reached says so further down.
    provider = service.provider
    asks_model = hasattr(provider, "write") or not getattr(provider, "available", True)
    model = service.config.enabled and provider.name != "mock" and asks_model
    day = facts.as_of_tick // facts.ticks_per_day
    row = BiographyRow(
        simulation_id=sim_id,
        citizen_id=facts.id,
        tick=facts.as_of_tick,
        day=day,
        provider=provider.name if model else "mock",
        timeline_hash=now,
        called=model,
    )
    if not model:
        row.text = parse_biography(MockCognitionProvider().write(request).raw_text)
        repo.add_biography(row)
        return _view(row, now)
    reserve = _allowance(repo, service, cfg, sim_id, day, request)
    try:
        result = service.write_biography(request)
    except QueueFullError:
        raise NoBiographyError(503, "the model is busy with the town; try again later") from None
    except Exception as exc:
        late = isinstance(exc, TimeoutError)
        row.error = str(exc)[:200]
        row.cost_micro_usd = reserve if late else 0  # it may be billed all the same
        repo.add_biography(row)
        raise NoBiographyError(504 if late else 502, f"the model failed: {row.error}") from exc
    _book(row, result)
    try:
        row.text = parse_biography(result.raw_text)
    except ValueError as exc:
        row.error = str(exc)[:200]
        repo.add_biography(row)
        raise NoBiographyError(502, f"the model's answer was no use: {row.error}") from exc
    if not still_there():
        row.text, row.error = None, "the town was taken back to an earlier day"
        repo.add_biography(row)
        raise NoBiographyError(409, row.error)
    repo.add_biography(row)
    return _view(row, now)


def _allowance(
    repo: Repository,
    service: CognitionService,
    cfg: StoryConfig,
    sim_id: str,
    day: int,
    request: BiographyRequest,
) -> int:
    """What to set aside for one call. Raises if a limit does not allow it."""
    if not getattr(service.provider, "available", True):
        raise NoBiographyError(503, str(getattr(service.provider, "reason", "no model")))
    used = repo.biography_use(sim_id, day)
    if used.calls_today >= cfg.biographies_per_day:
        raise NoBiographyError(
            429, f"no more than {cfg.biographies_per_day} biographies per simulated day"
        )
    caps, spent = service.config, service.state.stats
    left = min(
        caps.daily_cost_budget_micro_usd - spent.cost_today_micro_usd - used.cost_today,
        caps.total_cost_budget_micro_usd - spent.cost_micro_usd - used.cost_total,
        cfg.biography_cost_budget_micro_usd - used.cost_total,
    )
    reserve = service.reserve_for(request)
    if left <= 0 or reserve > left:
        raise NoBiographyError(429, "the budget for biographies is used up")
    return reserve


def _book(row: BiographyRow, result: ProviderResult) -> None:
    row.tokens_in, row.tokens_out = result.tokens_in, result.tokens_out
    row.cost_micro_usd, row.latency_ms = result.cost_micro_usd, result.latency_ms
