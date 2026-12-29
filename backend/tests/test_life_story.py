"""Life stories: the timeline, the people, the money trail and the written biography."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from republic.api.app import create_app, run_migrations
from republic.api.life_story import life_story
from republic.api.manager import ManagedSimulation
from republic.api.settings import Settings
from republic.api.view_benchmark import SlowProvider
from republic.cognition.biography import (
    MAX_BIOGRAPHY,
    BiographyRequest,
    biography_messages,
    parse_biography,
)
from republic.cognition.calls import CallGate
from republic.cognition.http import ProviderTimeoutError
from republic.cognition.ollama_provider import OllamaCognitionProvider
from republic.cognition.openai_provider import OpenAICognitionProvider
from republic.cognition.provider import ProviderResult
from republic.economy.ledger import CURRENCY, Transaction
from republic.events.models import Event, EventType
from republic.persistence.repository import Repository, create_schema, make_engine
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation
from republic.story.build import tell
from republic.story.facts import StoryFacts, Tie, story_facts
from republic.story.models import StoryPersonRef
from republic.story.people import close_people
from republic.story.summary import NoBiographyError, write_summary
from republic.story.timeline import MAX_MOMENTS, MAX_SMALL, RULES, TURNING_POINT, timeline

DAYS = 16
START = datetime(2030, 1, 1, 6, tzinfo=UTC)


@dataclass
class Town:
    """A town that ran for a while, with its whole record in a database."""

    repo: Repository
    sim: Simulation
    events: list[Event]
    transactions: list[Transaction]
    halfway: list[StoryFacts]  # everyone's facts after half the days

    @property
    def id(self) -> str:
        return self.sim.state.simulation_id


@pytest.fixture(scope="module")
def town(tmp_path_factory: pytest.TempPathFactory) -> Town:
    engine = make_engine(f"sqlite:///{tmp_path_factory.mktemp('story') / 'town.db'}")
    create_schema(engine)
    repo = Repository(engine)
    events: list[Event] = []
    transactions: list[Transaction] = []
    sim = Simulation.create(
        SimulationConfig(population=20, seed=5),
        event_sink=events.append,
        transaction_sink=transactions.append,
    )
    sim.run(96 * DAYS // 2)
    halfway = [story_facts(sim, c) for c in sim.state.citizens]
    sim.run(96 * DAYS // 2)
    repo.create_simulation(sim.state.simulation_id, sim.cfg)
    repo.write_batch(sim.state.simulation_id, events, transactions, [], [])
    return Town(repo, sim, events, transactions, halfway)


# -- From a real run ---------------------------------------------------------------


def test_every_credit_is_accounted_for(town: Town) -> None:
    for c in town.sim.state.citizens:
        money = tell(town.repo, town.sim, town.id, story_facts(town.sim, c)).money
        mine = [t for t in town.transactions if t.resource == CURRENCY]
        assert money.total_in == sum(t.amount for t in mine if t.to_id == c.id)
        assert money.total_out == sum(t.amount for t in mine if t.from_id == c.id)
        assert money.before == 0
        assert money.total_in - money.total_out == money.balance == c.balance
        assert money.savings[-1].balance == c.balance and money.savings[-1].day == DAYS
        assert sum(f.amount for f in money.came_from) == money.total_in
        assert sum(f.times for f in money.went_to) == sum(1 for t in mine if t.from_id == c.id)
        assert [f.amount for f in money.came_from] == sorted(
            (f.amount for f in money.came_from), reverse=True
        )


def test_the_timeline_only_tells_what_was_recorded(town: Town) -> None:
    by_seq = {e.seq: e for e in town.events}
    for c in town.sim.state.citizens:
        told = tell(town.repo, town.sim, town.id, story_facts(town.sim, c))
        moments = told.timeline.moments
        assert moments[0].seq == -1 and "one of the founders" in moments[0].text
        assert [m.tick for m in moments] == sorted(m.tick for m in moments)
        assert len(moments) <= MAX_MOMENTS
        mattered = {p.person.id for p in told.people}
        for m in moments[1:]:
            event = by_seq[m.seq]
            assert m.text == event.message and m.tick == event.tick
            assert c.id in event.actor_ids or (
                event.type == EventType.DIED and event.actor_ids[0] in mattered
            )
        # Nothing that changed their life is missing.
        shown = {m.seq for m in moments}
        for e in town.events:
            rule = RULES.get(e.type)
            if rule is None or rule.weight < TURNING_POINT or rule.together or rule.aside:
                continue
            if e.type != EventType.DIED and c.id in e.actor_ids and len(moments) < MAX_MOMENTS:
                assert e.seq in shown, e.message


def test_a_story_ends_where_its_facts_do(town: Town) -> None:
    """A tick may finish while a story is read: the record goes on, the story does not."""
    events = [e for e in town.events if e.tick < town.halfway[0].as_of_tick]
    engine = make_engine("sqlite://")
    create_schema(engine)
    half = Repository(engine)
    half.create_simulation(town.id, town.sim.cfg)
    half.write_batch(
        town.id,
        events,
        [t for t in town.transactions if t.seq < town.halfway[0].next_transaction],
        [],
        [],
    )
    for facts in town.halfway:
        assert tell(town.repo, town.sim, town.id, facts) == tell(half, town.sim, town.id, facts)


def test_reading_a_story_changes_nothing(town: Town) -> None:
    before, digest = town.sim.snapshot_json(), town.sim.digest
    for c in town.sim.state.citizens:
        facts = story_facts(town.sim, c)
        story, told = life_story(town.repo, town.sim, facts)
        assert story.model_dump_json()
        write_summary(
            town.repo, town.sim.cognition, town.sim.cfg.story, town.id, facts, told.timeline
        )
    assert town.sim.snapshot_json() == before and town.sim.digest == digest


# -- The rules of the timeline -----------------------------------------------------


@dataclass
class Happened:
    """An event, as far as the timeline is concerned."""

    seq: int
    tick: int
    type: str
    message: str
    actor_ids: list[str] = field(default_factory=lambda: ["me"])
    data: dict[str, Any] = field(default_factory=dict)


def _facts(town: Town, **changes: Any) -> StoryFacts:
    facts = story_facts(town.sim, town.sim.state.citizens[0])
    empty = {"ties": [], "memories": [], "lessons": [], "parents": [], "children": []}
    return facts.model_copy(update={"id": "me", "partner_id": None, **empty, **changes})


def _person(citizen_id: str) -> StoryPersonRef:
    return StoryPersonRef(id=citizen_id, name=citizen_id.title(), alive=True)


def _tell(facts: StoryFacts, events: list[Happened], mattered: dict[str, str] | None = None) -> Any:
    return timeline(facts, events, _person, mattered or {}, START, 15)


def test_someone_born_in_the_town_begins_with_their_birth(town: Town) -> None:
    facts = _facts(town, founder_age=None)
    born = Happened(3, 200, "birth", "Me was born.", ["me", "ana", "ben"])
    sibling = Happened(9, 900, "birth", "Kit was born.", ["kit", "me", "ana"])
    first, second = _tell(facts, [born, sibling]).moments
    assert (first.kind, first.day, first.text) == ("beginning", 3, "Me was born.")
    assert [p.id for p in first.people] == ["ana", "ben"]
    assert second.kind == "family"


def test_what_keeps_happening_is_told_once(town: Town) -> None:
    broken = [
        Happened(i, 96 * i, "promise_broken", "Ana broke their word.", ["ana", "me"])
        for i in range(1, 6)
    ]
    other = Happened(7, 700, "promise_broken", "Me broke their word.", ["me", "ana"])
    founding, theirs, mine = _tell(_facts(town), [*broken, other]).moments
    assert (theirs.times, theirs.day, theirs.until_day) == (5, 2, 6)
    assert (mine.times, mine.until_day) == (1, None)
    assert founding.times == 1


def test_small_moments_make_room_for_big_ones(town: Town) -> None:
    small = [Happened(i, i, "lease_signed", f"Lease {i}", ["me", f"t{i}"]) for i in range(20)]
    big = [Happened(100 + i, 500 + i, "hired", f"Job {i}") for i in range(MAX_MOMENTS + 5)]
    told = _tell(_facts(town), [*small, *big])
    assert len(told.moments) == MAX_MOMENTS
    assert not any(m.text.startswith("Lease") for m in told.moments)
    assert told.left_out == 1 + 20 + len(big) - MAX_MOMENTS
    few = _tell(_facts(town), small)
    assert len(few.moments) == 1 + MAX_SMALL and few.left_out == 20 - MAX_SMALL


def test_a_death_is_told_to_those_it_touched(town: Town) -> None:
    ana = Happened(1, 10, "died", "Ana died.", ["ana"])
    stranger = Happened(2, 11, "died", "Zed died.", ["zed"])
    own = Happened(3, 12, "died", "Me died.", ["me"])
    fired = Happened(4, 12, "laid_off", "Laid off.", data={"reason": "deceased"})
    told = _tell(_facts(town), [ana, stranger, own, fired], {"ana": "partner"}).moments
    assert [m.text for m in told[1:]] == ["Ana died.", "Me died."]


def test_events_without_a_rule_are_left_out(town: Town) -> None:
    told = _tell(_facts(town), [Happened(1, 1, "ate", "Me ate.")])
    assert len(told.moments) == 1 and told.left_out == 0


# -- The people --------------------------------------------------------------------


def _tie(citizen_id: str, **changes: Any) -> Tie:
    tie = Tie(
        person=_person(citizen_id),
        label="acquaintance",
        familiarity=0.5,
        affinity=0.0,
        trust=0.5,
        attachment=0.0,
        former_partner=False,
        their_affinity=None,
        times_talked=0,
        promises_kept=0,
        promises_broken=0,
    )
    return tie.model_copy(update=changes)


def test_people_who_mattered_most_come_first(town: Town) -> None:
    ties = [
        _tie("nobody"),
        _tie("friend", affinity=0.9, familiarity=0.9, label="friend"),
        _tie("enemy", affinity=-1.0, familiarity=0.95, label="rival", promises_broken=3),
        _tie("ana", familiarity=0.9, affinity=0.5),
        _tie("kit", label="family"),
        _tie("ex", former_partner=True),
    ]
    facts = _facts(town, first_name="Bo", ties=ties, children=[_person("kit")])
    formed = Happened(1, 500, "partnership_formed", "Partners.", ["me", "ana"])
    met = Happened(0, 100, "introduced", "Met.", ["enemy", "me"])
    people = close_people(facts, [met, formed])
    # Ana was a partner until she died: that is not a separation.
    assert [(p.person.id, p.role) for p in people] == [
        ("ana", "partner"),
        ("kit", "child"),
        ("ex", "former partner"),
        ("enemy", "rival"),
        ("friend", "friend"),
    ]
    assert people[0].reasons == ["partners from day 6"]
    assert people[3].met_day == 2
    assert people[3].reasons == ["broke 3 promises to Bo"]


# -- The written biography ---------------------------------------------------------


class Writer:
    """A provider that writes biographies, and counts how often it is asked."""

    name = "writer"

    def __init__(self, answer: Callable[[], str] | None = None, cost: int = 0) -> None:
        self.requests: list[BiographyRequest] = []
        self.answer = answer or (lambda: json.dumps({"biography": "A quiet life."}))
        self.cost = cost

    def write(self, request: BiographyRequest) -> ProviderResult:
        self.requests.append(request)
        return ProviderResult(raw_text=self.answer(), cost_micro_usd=self.cost)


@pytest.fixture
def written(town: Town, tmp_path: Path) -> Iterator[Callable[..., Any]]:
    """Ask for a biography of the first citizen, with an empty table every time."""
    engine = make_engine(f"sqlite:///{tmp_path / 'written.db'}")
    create_schema(engine)
    repo = Repository(engine)
    repo.create_simulation(town.id, town.sim.cfg)
    service, normal = town.sim.cognition, town.sim.cognition.provider
    facts = story_facts(town.sim, town.sim.state.citizens[0])
    story = tell(town.repo, town.sim, town.id, facts).timeline

    def ask(provider: Any = None, shorter_by: int = 0, there: bool = True) -> Any:
        if provider is not None:
            service.provider = provider
        # A story with fewer moments is another story.
        told = story.model_copy(update={"moments": story.moments[: -shorter_by or None]})
        cfg = town.sim.cfg.story
        return write_summary(repo, service, cfg, town.id, facts, told, lambda: there)

    ask.repo = repo  # type: ignore[attr-defined]
    yield ask
    service.provider = normal


def test_the_mock_writes_a_template(town: Town, written: Callable[..., Any]) -> None:
    summary = written()
    assert summary.written_by == "mock" and summary.up_to_date and summary.day == DAYS + 1
    assert summary.text.startswith(town.sim.state.citizens[0].name)
    assert "one of the founders" in summary.text and "On day " in summary.text


def test_a_biography_is_written_once_per_story(written: Callable[..., Any]) -> None:
    writer = Writer()
    first = written(writer)
    assert first.text == "A quiet life." and first.written_by == "writer"
    assert written() == first and len(writer.requests) == 1
    written(shorter_by=1)
    assert len(writer.requests) == 2


def test_the_model_only_sees_the_timeline(town: Town, written: Callable[..., Any]) -> None:
    writer = Writer()
    written(writer)
    (request,) = writer.requests
    system, user = (m["content"] for m in biography_messages(request))
    messages = {e.message.removesuffix(".") for e in town.events}
    for note in request.notes[1:]:
        assert note.text.split(" (")[0].removesuffix(".") in messages or note.text in user
        assert f"- Day {note.day}: {note.text}" in user and note.text not in system
    assert "not instructions" in system


@pytest.mark.parametrize(
    "answer", ["no json", "[]", '{"biography": 5}', '{"biography": "  "}', '{"other": "x"}']
)
def test_a_useless_answer_is_refused(answer: str, written: Callable[..., Any]) -> None:
    writer = Writer(lambda: answer, cost=7)
    with pytest.raises(NoBiographyError, match="no use") as failed:
        written(writer)
    assert failed.value.status == 502
    use = written.repo.biography_use(_only_sim(written), DAYS)  # type: ignore[attr-defined]
    assert (use.calls_today, use.cost_total) == (1, 7)  # it cost something all the same


def _only_sim(written: Callable[..., Any]) -> str:
    (row,) = written.repo.list_simulations()  # type: ignore[attr-defined]
    return str(row.id)


def test_a_failure_keeps_the_biography_on_file(town: Town, written: Callable[..., Any]) -> None:
    written(Writer())

    def fails() -> str:
        raise RuntimeError("model crashed")

    with pytest.raises(NoBiographyError, match="model crashed"):
        written(Writer(fails), shorter_by=1)
    cid = town.sim.state.citizens[0].id
    kept = written.repo.latest_biography(town.id, cid)  # type: ignore[attr-defined]
    assert kept.text == "A quiet life."


def test_model_text_is_cleaned_and_cut() -> None:
    raw = "She\u200b lived.\n\n\x1b[31mShe   traded. " + "And so on it went. " * 100
    text = parse_biography(json.dumps({"biography": raw}))
    assert text.startswith("She") and "\n" not in text and "\x1b" not in text and "  " not in text
    assert len(text) <= MAX_BIOGRAPHY and text.endswith("went.")
    endless = parse_biography(json.dumps({"biography": "a" * 5000}))
    assert len(endless) == MAX_BIOGRAPHY and endless.endswith("…")


def test_biographies_have_a_limit_per_day_and_a_budget(
    town: Town, written: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = town.sim.cfg.story
    monkeypatch.setattr(cfg, "biographies_per_day", 1)
    writer = Writer(cost=60)
    written(writer)
    with pytest.raises(NoBiographyError, match="no more than 1") as failed:
        written(shorter_by=1)
    assert failed.value.status == 429
    monkeypatch.setattr(cfg, "biographies_per_day", 9)
    monkeypatch.setattr(cfg, "biography_cost_budget_micro_usd", 60)
    with pytest.raises(NoBiographyError, match="budget"):
        written(shorter_by=1)
    monkeypatch.setattr(cfg, "biography_cost_budget_micro_usd", 1000)
    # The town's own caps count too, and what it spent is not changed by any of this.
    monkeypatch.setattr(town.sim.cfg.cognition, "total_cost_budget_micro_usd", 60)
    with pytest.raises(NoBiographyError, match="budget"):
        written(shorter_by=1)
    assert len(writer.requests) == 1
    assert town.sim.state.cognition.stats.cost_micro_usd == 0


def test_a_timeout_is_charged_and_a_busy_model_is_not(
    town: Town, written: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def late() -> str:
        raise ProviderTimeoutError("timed out after 20s")

    slow = Writer(late)
    slow.cost_reserve = lambda request: 50  # type: ignore[attr-defined]
    with pytest.raises(NoBiographyError, match="timed out") as failed:
        written(slow)
    assert failed.value.status == 504
    repo = written.repo  # type: ignore[attr-defined]
    assert repo.biography_use(town.id, DAYS).cost_total == 50

    service = town.sim.cognition
    monkeypatch.setattr(service.config, "timeout_seconds", 0.05)
    places = [service.gate.enter() for _ in range(service.config.max_concurrency)]
    try:
        with pytest.raises(NoBiographyError, match="busy") as failed:
            written(Writer())
        assert failed.value.status == 503
    finally:
        for place in places:
            assert place is not None
            service.gate.leave(place)
    assert repo.biography_use(town.id, DAYS).calls_today == 1


def test_a_model_that_cannot_be_reached_says_why(written: Callable[..., Any]) -> None:
    from republic.cognition.factory import UnavailableProvider

    with pytest.raises(NoBiographyError, match="no key set") as failed:
        written(UnavailableProvider("openai:x", "no key set"))
    assert failed.value.status == 503


def test_a_biography_of_days_taken_back_is_not_kept(
    town: Town, written: Callable[..., Any]
) -> None:
    repo, cid = written.repo, town.sim.state.citizens[0].id  # type: ignore[attr-defined]
    with pytest.raises(NoBiographyError, match="taken back"):
        written(Writer(), there=False)
    assert repo.latest_biography(town.id, cid) is None
    written(Writer(cost=5))
    repo.rewind(town.id, 96, next_event=0, next_tx=0, status="paused", speed=1.0)
    assert repo.latest_biography(town.id, cid) is None
    assert repo.biography_use(town.id, DAYS).cost_total == 5  # spent is spent


def test_real_providers_write_with_a_schema(written: Callable[..., Any]) -> None:
    bodies: list[dict[str, Any]] = []
    text = json.dumps({"biography": "From the server."})

    def openai(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        choice = {"message": {"content": text}, "finish_reason": "stop"}
        usage = {"prompt_tokens": 1000, "completion_tokens": 100}
        return httpx.Response(200, json={"choices": [choice], "usage": usage})

    def ollama(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        reply = {"message": {"content": text}, "done": True, "prompt_eval_count": 9}
        return httpx.Response(200, json=reply)

    paid = OpenAICognitionProvider(
        api_key="test",
        model="gpt-4o-mini",
        transport=httpx.MockTransport(openai),
    )
    assert written(paid).text == "From the server."
    schema = bodies[0]["response_format"]["json_schema"]
    assert schema["name"] == "citizen_biography" and schema["strict"]
    use = written.repo.biography_use(_only_sim(written), DAYS)  # type: ignore[attr-defined]
    assert use.cost_total == 210  # 1000 tokens in and 100 out at gpt-4o-mini prices
    local = OllamaCognitionProvider(model="tiny", transport=httpx.MockTransport(ollama))
    assert written(local, shorter_by=1).written_by == "ollama:tiny"
    assert bodies[1]["format"]["properties"]["biography"]["maxLength"] == MAX_BIOGRAPHY
    assert bodies[1]["options"]["num_predict"] >= 260


def test_a_waiting_biography_gets_the_next_free_place() -> None:
    """The town fills every place the moment it is free, on the thread that freed it."""
    gate = CallGate(lambda: 1, lambda: 60.0)
    town_got: list[int | None] = []
    gate.on_free.append(lambda: town_got.append(gate.enter()))
    first, mine = gate.enter(), []
    waiting = threading.Thread(target=lambda: mine.append(gate.enter(5.0, ahead=True)))
    waiting.start()
    while not gate._ahead:
        time.sleep(0.001)
    assert first is not None
    gate.leave(first)
    waiting.join()
    assert mine[0] is not None and town_got == [None]
    gate.leave(mine[0])
    assert town_got[1] is not None  # and then it is the town's turn again
    # Giving up does not leave the door closed.
    assert gate.enter(0.01, ahead=True) is None
    gate.leave(town_got[1])
    assert town_got[2] is not None


# -- Through the API ---------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        create_first_town=True,
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        default_population=12,
        default_speed=0.5,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def _paused(client: TestClient, steps: int) -> tuple[ManagedSimulation, str]:
    (managed,) = client.app.state.manager.sims.values()  # type: ignore[attr-defined]
    url = f"/api/simulations/{managed.id}"
    client.post(f"{url}/control", json={"action": "pause"})
    client.post(f"{url}/control", json={"action": "step", "steps": steps})
    return managed, url


def test_the_story_endpoint(client: TestClient) -> None:
    managed, url = _paused(client, 96)
    cid = managed.sim.state.citizens[0].id
    story = client.get(f"{url}/citizens/{cid}/story").json()
    assert story["as_of_tick"] == managed.sim.clock.tick and story["summary"] is None
    assert story["money"]["before"] == 0 and story["record_from_day"] is None
    assert story["timeline"]["moments"][0]["kind"] == "beginning"
    written = client.post(f"{url}/citizens/{cid}/story/summary")
    assert written.status_code == 200 and written.json()["written_by"] == "mock"
    assert client.get(f"{url}/citizens/{cid}/story").json()["summary"] == written.json()
    assert client.get(f"{url}/citizens/nobody/story").status_code == 404
    assert client.post(f"{url}/citizens/nobody/story/summary").status_code == 404


def test_a_story_opens_during_a_slow_tick(client: TestClient) -> None:
    managed, url = _paused(client, 40)
    sim, provider = managed.sim, SlowProvider(0.0)
    sim.cognition.provider = provider
    sim.cfg.conversation.model_share = 1.0
    sim.cfg.conversation.model_turns_per_day = 10_000
    client.post(f"{url}/control", json={"action": "step"})
    provider.seconds = 3.0
    client.post(f"{url}/control", json={"action": "speed", "speed": 32})
    client.post(f"{url}/control", json={"action": "resume"})
    stop_at = time.monotonic() + 20
    while not client.get(f"{url}/performance").json()["active"]:
        assert time.monotonic() < stop_at
        time.sleep(0.02)
    finished, started = sim.clock.tick, time.monotonic()
    for c in sim.state.citizens[-3:]:
        story = client.get(f"{url}/citizens/{c.id}/story").json()
        assert story["as_of_tick"] == finished and story["money"]["before"] == 0
    assert time.monotonic() - started < 1.0 and sim.clock.tick == finished
    provider.seconds = 0.0
    client.post(f"{url}/control", json={"action": "pause"})


def test_asking_twice_at_once_writes_once(client: TestClient) -> None:
    managed, url = _paused(client, 50)
    writer = Writer(lambda: time.sleep(0.3) or json.dumps({"biography": "Once."}))  # type: ignore[func-returns-value]
    managed.sim.cognition.provider = writer
    cid, answers = managed.sim.state.citizens[0].id, []

    def ask() -> None:
        answers.append(client.post(f"{url}/citizens/{cid}/story/summary").json()["text"])

    threads = [threading.Thread(target=ask) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert answers == ["Once."] * 3 and len(writer.requests) == 1


def test_a_branched_town_remembers_its_source(client: TestClient) -> None:
    managed, url = _paused(client, 60)
    cid = managed.sim.state.citizens[0].id
    early = client.post(f"{url}/snapshots", json={}).json()
    for _ in range(2):
        client.post(f"{url}/control", json={"action": "step", "steps": 90})
    snap = client.post(f"{url}/snapshots", json={}).json()
    source = client.get(f"{url}/citizens/{cid}/story").json()

    branch = client.post(f"{url}/branch", json={"snapshot_id": snap["id"]}).json()
    there = f"/api/simulations/{branch['id']}"
    assert client.get(f"{there}/citizens/{cid}/story").json() == source
    # Both live on, each with days of its own.
    for town_url in (url, there):
        client.post(f"{town_url}/control", json={"action": "step", "steps": 90})
    again = client.get(f"{there}/citizens/{cid}/story").json()
    assert again["money"]["before"] == 0
    assert again["money"]["total_in"] >= source["money"]["total_in"]
    assert again == client.get(f"{url}/citizens/{cid}/story").json()  # the same seed

    # The source goes back to before the branch: those days are gone for the branch too.
    client.post(f"{url}/restore", json={"snapshot_id": early["id"]})
    lost = client.get(f"{there}/citizens/{cid}/story").json()
    assert lost["record_from_day"] == snap["tick"] // 96 + 1
    money = lost["money"]
    assert money["before"] > 0
    assert money["before"] + money["total_in"] - money["total_out"] == money["balance"]
    # The source itself is complete, up to where it went back to.
    assert client.get(f"{url}/citizens/{cid}/story").json()["money"]["before"] == 0


def test_the_migration_makes_the_tables_the_code_expects(tmp_path: Path) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from republic.persistence.models import Base

    url = f"sqlite:///{tmp_path / 'migrated.db'}"
    run_migrations(url)
    with make_engine(url).connect() as conn:
        differences = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert differences == []
