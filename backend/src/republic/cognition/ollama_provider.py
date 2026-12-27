"""Tier 3 through a local Ollama server (https://ollama.com), free and offline.

Uses Ollama's native /api/chat endpoint with `format` set to the answer's JSON
schema, which makes Ollama constrain the model's output to that schema. A
per-request `seed` with a low temperature makes answers close to repeatable
on the same machine and model, though not guaranteed; runs are still
recorded, so they can be replayed exactly.
"""

from __future__ import annotations

import time

import httpx

from republic.cognition import prompt
from republic.cognition.http import ProviderError, post_json
from republic.cognition.provider import CognitionRequest, ProviderResult, estimate_tokens

DEFAULT_OLLAMA_MODEL = "llama3.2:3b"
DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"


class OllamaCognitionProvider:
    def __init__(
        self,
        *,
        model: str = DEFAULT_OLLAMA_MODEL,
        base_url: str = DEFAULT_OLLAMA_BASE_URL,
        temperature: float | None = 0.3,
        max_output_tokens: int = 300,
        timeout_seconds: float = 60.0,
        max_retries: int = 1,
        keep_alive: str = "10m",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self.name = f"ollama:{model}"
        self.temperature = temperature
        self.max_output_tokens = max_output_tokens
        self.max_retries = max_retries
        self.keep_alive = keep_alive
        self._url = base_url.rstrip("/") + "/api/chat"
        self._client = httpx.Client(timeout=timeout_seconds, transport=transport)

    def payload(self, request: CognitionRequest) -> dict[str, object]:
        options: dict[str, object] = {
            "num_predict": self.max_output_tokens,
            "seed": prompt.request_seed(request),
        }
        if self.temperature is not None:
            options["temperature"] = self.temperature
        return {
            "model": self.model,
            "messages": prompt.messages(request),
            "stream": False,
            "format": prompt.response_schema(request),
            "options": options,
            # Keep the model loaded between ticks instead of reloading it.
            "keep_alive": self.keep_alive,
        }

    def decide(self, request: CognitionRequest) -> ProviderResult:
        started = time.monotonic()
        try:
            data = post_json(
                self._client, self._url, self.payload(request), retries=self.max_retries
            )
        except ProviderError as exc:
            if "not found" in str(exc):
                raise ProviderError(
                    f"{exc}. Run `ollama pull {self.model}` on the Ollama machine."
                ) from exc
            raise
        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise ProviderError(f"empty answer (done_reason={data.get('done_reason')})")
        raw = prompt.strip_code_fence(content)
        tokens_in = _int(data.get("prompt_eval_count")) or estimate_tokens(
            prompt.user_message(request)
        )
        tokens_out = _int(data.get("eval_count")) or estimate_tokens(raw)
        return ProviderResult(
            raw_text=raw,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_micro_usd=0,  # runs on your own hardware
            latency_ms=round((time.monotonic() - started) * 1000),
        )

    def close(self) -> None:
        self._client.close()


def _int(value: object) -> int:
    return value if isinstance(value, int) and value >= 0 else 0
