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
"""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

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

    def apply_defaults(self, cfg: CognitionConfig) -> None:
        """Give a *new* run the provider and model chosen in the environment."""
        cfg.provider = self.cognition_provider
        if self.cognition_model:
            cfg.model = self.cognition_model
        if cfg.provider == "ollama" and cfg.timeout_seconds < 60:
            # Local models on a CPU can take a while for the first call.
            cfg.timeout_seconds = 60.0


def default_model(provider: str) -> str | None:
    return {"openai": DEFAULT_OPENAI_MODEL, "ollama": DEFAULT_OLLAMA_MODEL}.get(provider)


def make_provider(cfg: CognitionConfig, env: ProviderSettings | None = None) -> CognitionProvider:
    if cfg.provider == "mock":
        return MockCognitionProvider()
    env = env or ProviderSettings()
    model = cfg.model or default_model(cfg.provider) or ""
    if cfg.provider == "openai":
        using_openai = env.openai_base_url.rstrip("/") == DEFAULT_OPENAI_BASE_URL
        if using_openai and not env.openai_api_key:
            raise ProviderConfigError(
                "provider 'openai' needs OPENAI_API_KEY (set it in the environment or .env)"
            )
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
