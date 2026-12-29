"""Build the Tier 3 provider a run asks for.

What a run uses (provider name, model, budgets) lives in `CognitionConfig`
and is saved in snapshots. How to reach it (API key, server URL, prices)
comes from environment variables or a `.env` file, read here, so snapshots
and logs never contain secrets:

    COGNITION_PROVIDER       mock | openai | ollama (default for new runs: mock)
    COGNITION_MODEL          model name (default per provider)
    OPENAI_API_KEY           required for provider "openai" on api.openai.com
    OPENAI_BASE_URL          default https://api.openai.com/v1
    COGNITION_PRICE_INPUT_PER_MTOK / COGNITION_PRICE_OUTPUT_PER_MTOK
                             USD per 1M tokens, for cost tracking and budgets
    OLLAMA_BASE_URL          default http://localhost:11434
    OLLAMA_THINK             false (default) | true | empty: whether models that
                             can "think" before answering should do so. Off
                             is much faster and the answer is a short JSON
                             object anyway. Empty sends nothing (Ollama decides).

Settings for new runs on slow machines (saved in the run like other
`CognitionConfig` values; empty keeps the default):

    COGNITION_MAX_OUTPUT_TOKENS   cap on tokens per answer (default 300)
    COGNITION_TIMEOUT_SECONDS     per call (default 20, at least 60 for Ollama)
    COGNITION_MAX_CONCURRENCY     calls at once (default 4; use 1 when one
                                  small machine serves the model)

An empty value (as Docker Compose passes for an unset `${VAR:-}`) counts as
not set.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from republic.cognition.mind import MindRequest
from republic.cognition.mock import MockCognitionProvider
from republic.cognition.ollama_provider import (
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    OllamaCognitionProvider,
)
from republic.cognition.openai_provider import (
    DEFAULT_OPENAI_BASE_URL,
    DEFAULT_OPENAI_MODEL,
    KNOWN_PRICES,
    OpenAICognitionProvider,
    OpenAIPrices,
)
from republic.cognition.provider import CognitionProvider, CognitionRequest, ProviderResult
from republic.cognition.speech import SpeechRequest
from republic.simulation.config import CognitionConfig

PROVIDERS = ("mock", "openai", "ollama")
ProviderName = Literal["mock", "openai", "ollama"]


class ProviderConfigError(ValueError):
    """The run asks for a provider that cannot be set up (unknown, or no API key)."""


class ProviderSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    cognition_provider: ProviderName = "mock"
    cognition_model: str | None = None
    openai_api_key: str | None = None
    openai_base_url: str = DEFAULT_OPENAI_BASE_URL
    cognition_price_input_per_mtok: float | None = None
    cognition_price_output_per_mtok: float | None = None
    ollama_base_url: str = DEFAULT_OLLAMA_BASE_URL
    ollama_think: bool | None = False
    cognition_max_output_tokens: int | None = Field(default=None, ge=16, le=4000)
    cognition_timeout_seconds: float | None = Field(default=None, gt=0)
    cognition_max_concurrency: int | None = Field(default=None, ge=1, le=32)

    # mode="before" runs on the raw text from the environment, before pydantic
    # tries to turn "" into a number and fails.
    @field_validator(
        "cognition_model",
        "openai_api_key",
        "cognition_price_input_per_mtok",
        "cognition_price_output_per_mtok",
        "ollama_think",
        "cognition_max_output_tokens",
        "cognition_timeout_seconds",
        "cognition_max_concurrency",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    def apply_defaults(self, cfg: CognitionConfig) -> None:
        """Give a *new* run the provider and model chosen in the environment."""
        cfg.provider = self.cognition_provider
        if self.cognition_model:
            cfg.model = self.cognition_model
        if self.cognition_max_output_tokens is not None:
            cfg.max_output_tokens = self.cognition_max_output_tokens
        if self.cognition_max_concurrency is not None:
            cfg.max_concurrency = self.cognition_max_concurrency
        if self.cognition_timeout_seconds is not None:
            cfg.timeout_seconds = self.cognition_timeout_seconds
        elif cfg.provider == "ollama" and cfg.timeout_seconds < 60:
            # Local models on a CPU can take a while for the first call.
            cfg.timeout_seconds = 60.0


def default_model(provider: str) -> str | None:
    return {"openai": DEFAULT_OPENAI_MODEL, "ollama": DEFAULT_OLLAMA_MODEL}.get(provider)


def provider_label(cfg: CognitionConfig) -> str:
    """The name a provider made from `cfg` goes by, e.g. "mock" or "ollama:llama3.2:3b"."""
    if cfg.provider == "mock":
        return "mock"
    return f"{cfg.provider}:{cfg.model or default_model(cfg.provider) or ''}"


def setup_problem(cfg: CognitionConfig, env: ProviderSettings) -> str | None:
    """Why a provider for `cfg` cannot be made on this machine, or None if it can.

    Only what can be told without calling the model (a missing API key, an
    unknown provider); whether the model answers shows once it is asked.
    """
    if cfg.provider not in PROVIDERS:
        return f"unknown cognition provider {cfg.provider!r} (choose from {', '.join(PROVIDERS)})"
    using_openai = env.openai_base_url.rstrip("/") == DEFAULT_OPENAI_BASE_URL
    if cfg.provider == "openai" and using_openai and not env.openai_api_key:
        return "provider 'openai' needs OPENAI_API_KEY (set it in the environment or .env)"
    return None


def make_provider(cfg: CognitionConfig, env: ProviderSettings | None = None) -> CognitionProvider:
    if cfg.provider == "mock":
        return MockCognitionProvider()
    env = env or ProviderSettings()
    model = cfg.model or default_model(cfg.provider) or ""
    if cfg.provider == "openai":
        problem = setup_problem(cfg, env)
        if problem:
            raise ProviderConfigError(problem)
        base = KNOWN_PRICES.get(model, OpenAIPrices())
        prices = OpenAIPrices(
            input_per_mtok=(
                env.cognition_price_input_per_mtok
                if env.cognition_price_input_per_mtok is not None
                else base.input_per_mtok
            ),
            output_per_mtok=(
                env.cognition_price_output_per_mtok
                if env.cognition_price_output_per_mtok is not None
                else base.output_per_mtok
            ),
        )
        return OpenAICognitionProvider(
            api_key=env.openai_api_key,
            model=model,
            base_url=env.openai_base_url,
            prices=prices,
            temperature=cfg.temperature,
            max_output_tokens=cfg.max_output_tokens,
            timeout_seconds=cfg.timeout_seconds,
            max_retries=cfg.max_retries,
        )
    if cfg.provider == "ollama":
        return OllamaCognitionProvider(
            model=model,
            base_url=env.ollama_base_url,
            temperature=cfg.temperature if cfg.temperature is not None else 0.3,
            max_output_tokens=cfg.max_output_tokens,
            timeout_seconds=cfg.timeout_seconds,
            max_retries=cfg.max_retries,
            think=env.ollama_think,
        )
    raise ProviderConfigError(
        f"unknown cognition provider {cfg.provider!r} (choose from {', '.join(PROVIDERS)})"
    )


class UnavailableProvider:
    """Stands in when a saved run's provider cannot be set up on this machine.

    Every Tier 3 call fails with `reason`, which is recorded, and citizens fall
    back to Tier 2, so the run keeps going instead of refusing to load.
    """

    # Conversations skip it and use the rule-based speaker.
    available = False

    def __init__(self, name: str, reason: str) -> None:
        self.name = name
        self.reason = reason

    def decide(self, request: CognitionRequest) -> ProviderResult:
        raise ProviderConfigError(self.reason)

    def speak(self, request: SpeechRequest) -> ProviderResult:
        raise ProviderConfigError(self.reason)

    def answer(self, request: MindRequest) -> ProviderResult:
        raise ProviderConfigError(self.reason)
