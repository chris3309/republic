"""OpenAI and Ollama providers, tested against fake HTTP servers (no real calls).

`httpx.MockTransport` answers requests with a Python function, so these tests
check exactly what we send and how we handle every kind of answer, offline.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from republic.cli import sample_request
from republic.cognition.calls import CallStoppedError, stoppable
from republic.cognition.factory import (
    ProviderConfigError,
    ProviderSettings,
    UnavailableProvider,
    make_provider,
)
from republic.cognition.http import ProviderError
from republic.cognition.mind import AnswerForm, MindOption, MindRequest
from republic.cognition.mock import MockCognitionProvider
from republic.cognition.ollama_provider import OllamaCognitionProvider
from republic.cognition.openai_provider import OpenAICognitionProvider, OpenAIPrices
from republic.cognition.prompt import strip_code_fence, user_message
from republic.cognition.provider import parse_response
from republic.simulation.config import CognitionConfig, SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants

Handler = Callable[[httpx.Request], httpx.Response]


def openai_reply(content: str | None, usage: dict[str, int] | None = None) -> dict[str, Any]:
    return {
        "choices": [
            {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
        ],
        "usage": usage or {"prompt_tokens": 900, "completion_tokens": 40},
    }


def openai(handler: Handler, **kwargs: Any) -> OpenAICognitionProvider:
    return OpenAICognitionProvider(
        api_key="sk-test", transport=httpx.MockTransport(handler), **kwargs
    )


def ollama(handler: Handler, **kwargs: Any) -> OllamaCognitionProvider:
    return OllamaCognitionProvider(transport=httpx.MockTransport(handler), **kwargs)


# -- OpenAI --------------------------------------------------------------------


def test_openai_request_shape_and_parsed_answer() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        answer = {"action_id": "a2", "rationale": "I need income first."}
        return httpx.Response(200, json=openai_reply(json.dumps(answer)))

    provider = openai(handler, model="gpt-4o-mini")
    request = sample_request()
    result = provider.decide(request)

    req = seen[0]
    assert req.url == "https://api.openai.com/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer sk-test"
    body = json.loads(req.content)
    assert body["model"] == "gpt-4o-mini"
    assert "temperature" not in body  # left to the model unless configured
    fmt = body["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    schema = fmt["json_schema"]["schema"]
    assert schema["properties"]["action_id"]["enum"] == ["a1", "a2", "a3"]
    assert body["messages"][0]["role"] == "system"

    assert parse_response(result.raw_text).action_id == "a2"
    assert (result.tokens_in, result.tokens_out) == (900, 40)
    # gpt-4o-mini: $0.15 / $0.60 per 1M tokens -> 135 + 24 micro-USD.
    assert result.cost_micro_usd == 159
    assert provider.name == "openai:gpt-4o-mini"


def test_openai_custom_prices_base_url_and_temperature() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=openai_reply('{"action_id": "a1", "rationale": ""}'))

    provider = openai(
        handler,
        model="my-model",
        base_url="http://localhost:8001/v1/",
        prices=OpenAIPrices(input_per_mtok=1.0, output_per_mtok=2.0),
        temperature=0.2,
    )
    result = provider.decide(sample_request())
    assert seen[0].url == "http://localhost:8001/v1/chat/completions"
    assert json.loads(seen[0].content)["temperature"] == 0.2
    assert result.cost_micro_usd == 900 * 1 + 40 * 2


def test_openai_strips_code_fences() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        fenced = '```json\n{"action_id": "a3", "rationale": "woods"}\n```'
        return httpx.Response(200, json=openai_reply(fenced))

    result = openai(handler).decide(sample_request())
    assert parse_response(result.raw_text).action_id == "a3"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"choices": []}, "no choices"),
        (openai_reply(None), "empty answer"),
        (
            {"choices": [{"message": {"content": None, "refusal": "I can't help."}}]},
            "model refused",
        ),
    ],
)
def test_openai_bad_answers_raise(body: dict[str, Any], message: str) -> None:
    provider = openai(lambda req: httpx.Response(200, json=body))
    with pytest.raises(ProviderError, match=message):
        provider.decide(sample_request())


def test_openai_retries_rate_limits_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, json={})
        return httpx.Response(200, json=openai_reply('{"action_id": "a1", "rationale": ""}'))

    result = openai(handler, max_retries=1).decide(sample_request())
    assert calls["n"] == 2 and parse_response(result.raw_text).action_id == "a1"


def test_openai_auth_error_is_not_retried_and_hides_the_key() -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401, json={"error": {"message": "Incorrect API key provided."}})

    with pytest.raises(ProviderError) as info:
        openai(handler, max_retries=3).decide(sample_request())
    assert calls["n"] == 1
    assert "Incorrect API key" in str(info.value)
    assert "sk-test" not in str(info.value)


def test_timeouts_become_provider_errors() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(ProviderError, match="timed out"):
        openai(handler).decide(sample_request())


# -- Ollama --------------------------------------------------------------------


def test_ollama_request_shape_and_parsed_answer() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": '{"action_id": "a1", "rationale": "Tom"}',
                },
                "done": True,
                "prompt_eval_count": 700,
                "eval_count": 25,
            },
        )

    provider = ollama(handler, model="qwen3:4b")
    request = sample_request()
    result = provider.decide(request)
    body = json.loads(seen[0].content)
    assert seen[0].url == "http://localhost:11434/api/chat"
    assert body["model"] == "qwen3:4b" and body["stream"] is True
    assert body["format"]["properties"]["action_id"]["enum"] == ["a1", "a2", "a3"]
    assert body["options"]["temperature"] == 0.3
    # Same request, same seed.
    again: list[httpx.Request] = []
    ollama(lambda r: (again.append(r), handler(r))[1], model="qwen3:4b").decide(request)
    assert json.loads(again[0].content)["options"]["seed"] == body["options"]["seed"]
    assert parse_response(result.raw_text).action_id == "a1"
    assert (result.tokens_in, result.tokens_out, result.cost_micro_usd) == (700, 25, 0)
    assert provider.name == "ollama:qwen3:4b"


def piece(text: str, **more: object) -> bytes:
    return json.dumps({"message": {"content": text}, "done": False, **more}).encode() + b"\n"


def test_ollama_answers_piece_by_piece() -> None:
    pieces = [
        piece('{"action_id": '),
        piece('"a1", "rationale": "Tom"}'),
        piece("", done=True, done_reason="stop", prompt_eval_count=700, eval_count=25),
    ]
    result = ollama(lambda _: httpx.Response(200, content=b"".join(pieces))).decide(
        sample_request()
    )
    assert parse_response(result.raw_text).action_id == "a1"
    assert (result.tokens_in, result.tokens_out) == (700, 25)

    broken = [pieces[0], b'{"error": "model runner has stopped"}\n']
    with pytest.raises(ProviderError, match="stopped"):
        ollama(lambda _: httpx.Response(200, content=b"".join(broken))).decide(sample_request())


def test_a_call_nobody_waits_for_hangs_up() -> None:
    """The rest of an answer that is no longer needed is not read: closing the
    connection is what makes Ollama stop writing it."""
    stop = threading.Event()
    sent: list[int] = []

    def slowly() -> Iterator[bytes]:
        for i in range(100):
            if i == 3:
                stop.set()
            sent.append(i)
            yield piece("x")

    provider = ollama(lambda _: httpx.Response(200, content=slowly()))
    with stoppable(stop), pytest.raises(CallStoppedError):
        provider.decide(sample_request())
    assert len(sent) == 4
    with stoppable(stop), pytest.raises(CallStoppedError):  # nor is another one started
        provider.decide(sample_request())
    assert len(sent) == 4


def question() -> MindRequest:
    return MindRequest(
        citizen_id="c",
        tick=0,
        trigger="mind:tea:1",
        kind="tea",
        form=AnswerForm.CHOICE,
        about=[],
        situation=[],
        question="Tea or coffee?",
        options=[MindOption(id=i, key=i, text=i) for i in "ab"],
        most=1,
        seed=1,
        max_tokens=80,
    )


def test_a_model_that_thinks_first_gets_room_for_its_answer() -> None:
    """A small limit is used up by the thinking and leaves no answer."""
    limits: list[int] = []

    def thinks_first(req: httpx.Request) -> httpx.Response:
        limits.append(json.loads(req.content)["max_completion_tokens"])
        enough = limits[-1] >= 300
        reply = openai_reply('{"pick": "a", "why": "x"}' if enough else "")
        reply["choices"][0]["finish_reason"] = "stop" if enough else "length"
        return httpx.Response(200, json=reply)

    provider = openai(thinks_first)
    with pytest.raises(ProviderError, match="length"):
        provider.answer(question())
    assert provider.answer(question()).raw_text
    assert limits == [80, 300]

    asked: list[int] = []

    def answers(req: httpx.Request) -> httpx.Response:
        asked.append(json.loads(req.content)["options"]["num_predict"])
        return httpx.Response(200, content=piece('{"pick": "a", "why": "x"}', done=True))

    for think in (False, True, None):
        ollama(answers, think=think).answer(question())
    assert asked == [80, 300, 300]


def test_ollama_missing_model_says_how_to_fix_it() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model 'llama3.2:3b' not found"})

    with pytest.raises(ProviderError, match=r"ollama pull llama3\.2:3b"):
        ollama(handler).decide(sample_request())


def test_ollama_unreachable_server() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    with pytest.raises(ProviderError, match="could not reach"):
        ollama(handler, max_retries=0).decide(sample_request())


# -- Prompt ----------------------------------------------------------------------


def test_prompt_holds_only_the_citizens_view_without_internal_ids() -> None:
    request = sample_request()
    text = user_message(request)
    assert "Mara Ellis" in text and "a2: Apply for a job at the farm" in text
    assert "p1" not in text  # the friend's internal id
    assert strip_code_fence("```\n{}\n```") == "{}"


def test_long_rationale_is_trimmed_not_rejected() -> None:
    parsed = parse_response(json.dumps({"action_id": "a1", "rationale": "x" * 5000}))
    assert len(parsed.rationale) == 600


# -- Factory -------------------------------------------------------------------


def test_factory_defaults_and_errors() -> None:
    env = ProviderSettings(_env_file=None)
    assert isinstance(make_provider(CognitionConfig(), env), MockCognitionProvider)
    with pytest.raises(ProviderConfigError, match="OPENAI_API_KEY"):
        make_provider(CognitionConfig(provider="openai"), env)
    with pytest.raises(ProviderConfigError, match="unknown"):
        make_provider(CognitionConfig(provider="nope"), env)

    keyed = ProviderSettings(_env_file=None, openai_api_key="sk-x")
    p = make_provider(CognitionConfig(provider="openai"), keyed)
    assert isinstance(p, OpenAICognitionProvider) and p.model == "gpt-4o-mini"
    priced = ProviderSettings(
        _env_file=None, openai_api_key="sk-x", cognition_price_input_per_mtok=3.0
    )
    p = make_provider(CognitionConfig(provider="openai", model="gpt-4o-mini"), priced)
    assert isinstance(p, OpenAICognitionProvider)
    assert p.prices == OpenAIPrices(input_per_mtok=3.0, output_per_mtok=0.60)

    # A local OpenAI-compatible server needs no key.
    local = ProviderSettings(_env_file=None, openai_base_url="http://localhost:1234/v1")
    assert isinstance(
        make_provider(CognitionConfig(provider="openai"), local), OpenAICognitionProvider
    )

    o = make_provider(CognitionConfig(provider="ollama", model="phi4-mini"), env)
    assert isinstance(o, OllamaCognitionProvider) and o.name == "ollama:phi4-mini"


def test_environment_chooses_the_provider_for_new_runs() -> None:
    env = ProviderSettings(
        _env_file=None, cognition_provider="ollama", cognition_model="llama3.2:1b"
    )
    cfg = CognitionConfig()
    env.apply_defaults(cfg)
    assert (cfg.provider, cfg.model, cfg.timeout_seconds) == ("ollama", "llama3.2:1b", 60.0)


def test_openai_run_without_key_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    config = SimulationConfig(population=10, seed=3)
    config.cognition.provider = "openai"
    with pytest.raises(ProviderConfigError):
        Simulation.create(config)


def test_saved_run_still_loads_when_its_provider_is_not_set_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    sim = Simulation.create(SimulationConfig(population=30, seed=21))
    sim.cfg.cognition.provider = "openai"
    sim.cfg.cognition.model = "gpt-4o-mini"
    loaded = Simulation.from_snapshot_json(sim.snapshot_json())
    assert isinstance(loaded.cognition.provider, UnavailableProvider)
    assert loaded.cognition.provider.name == "openai:gpt-4o-mini"
    loaded.run(96 * 4)
    records = loaded.state.cognition.records
    assert records and not any(r.valid for r in records)
    assert all("OPENAI_API_KEY" in (r.error or "") for r in records)
    assert loaded.log.counts.get("cognition_fallback", 0) == len(records)


# -- Through the whole engine ------------------------------------------------------


class FakeModelServer:
    """Answers like OpenAI. Decisions: picks the last offered option, and every
    fifth answer names an action that was never offered. Conversation lines:
    the first offered move, said to everyone."""

    def __init__(self, cost_tokens: int = 1000) -> None:
        self.calls = 0
        self.decision_calls = 0
        self.speech_calls = 0
        self.cost_tokens = cost_tokens

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls += 1
        body = json.loads(req.content)
        schema = body["response_format"]["json_schema"]["schema"]["properties"]
        if "move" in schema:
            self.speech_calls += 1
            content = json.dumps(
                {
                    "move": schema["move"]["enum"][0],
                    "to": "everyone",
                    "tone": "warm",
                    "text": "Model line.",
                }
            )
        else:
            self.decision_calls += 1
            ids = schema["action_id"]["enum"]
            if self.decision_calls % 5 == 0:
                content = '{"action_id": "mint_money", "rationale": "I print money."}'
            else:
                content = json.dumps({"action_id": ids[-1], "rationale": "Model choice."})
        usage = {"prompt_tokens": self.cost_tokens, "completion_tokens": 50}
        return httpx.Response(200, json=openai_reply(content, usage))


def _total_money(sim: Simulation) -> int:
    return sum(c.balance for c in sim.state.citizens) + sum(b.balance for b in sim.state.businesses)


def test_simulation_runs_on_a_model_and_records_every_answer() -> None:
    server = FakeModelServer()
    provider = openai(server, model="gpt-4o-mini")
    config = SimulationConfig(population=30, seed=21)
    sim = Simulation.create(config, provider=provider)
    money = sim.ledger.totals.genesis_money
    sim.run(96 * 4)

    stats = sim.state.cognition.stats
    assert server.calls > 0 and stats.calls == server.calls
    assert sim.log.counts.get("cognition_decision", 0) > 0
    # Every fifth answer names an action that was never offered: rejected.
    assert sim.log.counts.get("cognition_fallback", 0) == server.decision_calls // 5
    assert server.speech_calls > 0 and stats.speech_calls == server.speech_calls
    assert stats.cost_micro_usd > 0 and stats.tokens_in == 1000 * server.calls
    assert all(r.provider == "openai:gpt-4o-mini" for r in sim.state.cognition.records)
    assert _total_money(sim) == money
    assert not check_invariants(sim)


def test_cost_budget_stops_tier_3() -> None:
    server = FakeModelServer(cost_tokens=100_000)  # $0.015 a call at gpt-4o-mini prices
    provider = openai(server, model="gpt-4o-mini")
    config = SimulationConfig(population=30, seed=21)
    config.cognition.total_cost_budget_micro_usd = 40_000  # $0.04 fits two calls
    config.cognition.max_concurrency = 1
    sim = Simulation.create(config, provider=provider)
    sim.run(96 * 4)
    stats = sim.state.cognition.stats
    assert server.calls == 2
    assert stats.cost_micro_usd == 30_060
    calls = server.calls
    sim.run(96 * 2)
    assert server.calls == calls
    assert stats.budget_denials > 0


def test_real_provider_runs_replay_exactly_without_the_model() -> None:
    from republic.cognition.service import ReplayCognitionProvider

    config = SimulationConfig(population=30, seed=21)
    original = Simulation.create(config, provider=openai(FakeModelServer()))
    original.run(96 * 3)
    records = list(original.state.cognition.records)
    replayed = Simulation.create(config, provider=ReplayCognitionProvider(records))
    replayed.run(96 * 3)
    assert replayed.digest == original.digest


def _ollama_ok(req: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={"message": {"role": "assistant", "content": '{"action_id": "a1", "rationale": "x"}'}},
    )


def test_ollama_think_flag_is_sent_and_dropped_if_refused() -> None:
    bodies: list[dict[str, Any]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        return _ollama_ok(req)

    ollama(handler).decide(sample_request())
    assert bodies[-1]["think"] is False  # off by default: faster, same JSON answer
    ollama(handler, think=None).decide(sample_request())
    assert "think" not in bodies[-1]  # leave it to Ollama

    refused: list[dict[str, Any]] = []

    def strict(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        refused.append(body)
        if "think" in body:
            return httpx.Response(400, json={"error": '"m" does not support thinking'})
        return _ollama_ok(req)

    provider = ollama(strict, max_retries=0)
    assert provider.decide(sample_request()).raw_text.startswith("{")
    assert ["think" in b for b in refused] == [True, False]
    provider.decide(sample_request())
    assert "think" not in refused[-1]  # remembered


def test_blank_environment_values_count_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    # Docker Compose passes `${VAR:-}` as an empty string when VAR is not set.
    for name in (
        "COGNITION_MODEL",
        "COGNITION_PRICE_INPUT_PER_MTOK",
        "COGNITION_PRICE_OUTPUT_PER_MTOK",
        "OLLAMA_THINK",
        "COGNITION_MAX_OUTPUT_TOKENS",
        "COGNITION_TIMEOUT_SECONDS",
        "COGNITION_MAX_CONCURRENCY",
    ):
        monkeypatch.setenv(name, "")
    env = ProviderSettings(_env_file=None)
    assert env.cognition_price_input_per_mtok is None
    assert env.cognition_price_output_per_mtok is None
    assert env.cognition_model is None and env.ollama_think is None
    assert env.cognition_max_output_tokens is None
    monkeypatch.setenv("COGNITION_PRICE_INPUT_PER_MTOK", "0.15")
    monkeypatch.setenv("OLLAMA_THINK", "true")
    env = ProviderSettings(_env_file=None)
    assert env.cognition_price_input_per_mtok == 0.15 and env.ollama_think is True
    monkeypatch.setenv("COGNITION_PRICE_INPUT_PER_MTOK", "cheap")
    with pytest.raises(ValueError):
        ProviderSettings(_env_file=None)


def test_slow_machine_settings_apply_to_new_runs() -> None:
    env = ProviderSettings(
        _env_file=None,
        cognition_provider="ollama",
        cognition_max_output_tokens=120,
        cognition_timeout_seconds=150,
        cognition_max_concurrency=1,
    )
    cfg = CognitionConfig()
    env.apply_defaults(cfg)
    assert (cfg.max_output_tokens, cfg.timeout_seconds, cfg.max_concurrency) == (120, 150, 1)
    provider = make_provider(cfg, env)
    assert isinstance(provider, OllamaCognitionProvider)
    assert provider.payload([], {}, 1)["options"] == {
        "num_predict": 120,
        "seed": 1,
        "temperature": 0.3,
    }


@pytest.mark.parametrize("cap", ["daily_cost_budget_micro_usd", "total_cost_budget_micro_usd"])
def test_large_batch_reserves_money_before_dispatch(cap: str) -> None:
    server = FakeModelServer(cost_tokens=100_000)
    provider = openai(server, model="gpt-4o-mini")
    cfg = SimulationConfig()
    setattr(cfg.cognition, cap, 40_000)
    service = Simulation.create(cfg, provider=provider).cognition
    requests = [sample_request().model_copy(update={"citizen_id": str(i)}) for i in range(200)]
    outcomes = service.decide_batch(requests)
    assert [o.request for o in outcomes] == requests
    assert server.calls == 2
    assert service.state.stats.cost_micro_usd == 30_060
    assert all(o.denied for o in outcomes[2:])
    service.reset_daily()
    service.decide_batch(requests[:1])
    assert server.calls == (3 if cap.startswith("daily") else 2)


def test_tiny_budget_prevents_first_priced_call() -> None:
    server = FakeModelServer()
    cfg = SimulationConfig()
    cfg.cognition.total_cost_budget_micro_usd = 1
    sim = Simulation.create(cfg, provider=openai(server, model="gpt-4o-mini"))
    assert sim.cognition.decide_batch([sample_request()])[0].denied
    assert server.calls == 0


def test_timeout_keeps_the_reserved_cost() -> None:
    def timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    provider = openai(timeout, model="gpt-4o-mini")
    request = sample_request()
    cfg = SimulationConfig()
    cfg.cognition.total_cost_budget_micro_usd = provider.cost_reserve(request)
    service = Simulation.create(cfg, provider=provider).cognition
    outcomes = service.decide_batch([request, request])
    assert outcomes[0].response is None
    assert outcomes[1].denied
    assert service.state.stats.calls == 1
    assert service.remaining_money() == 0
