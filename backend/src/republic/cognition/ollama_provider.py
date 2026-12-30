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

from republic.cognition import biography, mind, prompt, speech
from republic.cognition.biography import BiographyRequest
from republic.cognition.http import ProviderError, post_json
from republic.cognition.mind import MindRequest
from republic.cognition.provider import CognitionRequest, ProviderResult, estimate_tokens
from republic.cognition.speech import SpeechRequest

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
        think: bool | None = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self.name = f"ollama:{model}"
        self.temperature = temperature
        self.max_output_tokens = max_output_tokens
        self.max_retries = max_retries
        self.keep_alive = keep_alive
        # False asks models that can reason step by step ("think") to answer
        # straight away; None leaves it to Ollama. Not saved in snapshots: it
        # changes speed, and recorded runs replay without a model anyway.
        self.think = think
        # Set once an answer did not fit in a small limit (see `_most_tokens`).
        self._needs_room = False
        self._url = base_url.rstrip("/") + "/api/chat"
        self._client = httpx.Client(timeout=timeout_seconds, transport=transport)

    def payload(
        self,
        messages: list[dict[str, str]],
        schema: dict[str, object],
        seed: int,
        max_tokens: int | None = None,
    ) -> dict[str, object]:
        options: dict[str, object] = {
            "num_predict": self._most_tokens(max_tokens),
            "seed": seed,
        }
        if self.temperature is not None:
            options["temperature"] = self.temperature
        body: dict[str, object] = {
            "model": self.model,
            "messages": messages,
            # Piece by piece, so that a call nobody waits for any more can hang up.
            "stream": True,
            "format": schema,
            "options": options,
            # Keep the model loaded between ticks instead of reloading it.
            "keep_alive": self.keep_alive,
        }
        if self.think is not None:
            body["think"] = self.think
        return body

    def _most_tokens(self, wanted: int | None) -> int:
        """The limit for one answer. Short ones have a small limit, unless the
        model may think first: that counts too and would use all of it."""
        if wanted is None or self.think is not False or self._needs_room:
            return self.max_output_tokens
        return min(wanted, self.max_output_tokens)

    def decide(self, request: CognitionRequest) -> ProviderResult:
        return self.complete(
            prompt.messages(request), prompt.response_schema(request), _seed(request.request_hash())
        )

    def speak(self, request: SpeechRequest) -> ProviderResult:
        return self.complete(
            speech.speech_messages(request),
            speech.speech_schema(request),
            _seed(request.request_hash()) if request.seed is None else request.seed,
            request.max_tokens,
        )

    def answer(self, request: MindRequest) -> ProviderResult:
        # The seed comes from the citizen, so each has their own way of deciding.
        return self.complete(
            mind.mind_messages(request),
            mind.mind_schema(request, bounded=True),
            request.seed,
            request.max_tokens,
        )

    def write(self, request: BiographyRequest) -> ProviderResult:
        return self.complete(
            biography.biography_messages(request),
            biography.biography_schema(bounded=True),
            _seed(request.request_hash()),
            request.max_tokens,
        )

    def complete(
        self,
        messages: list[dict[str, str]],
        schema: dict[str, object],
        seed: int,
        max_tokens: int | None = None,
    ) -> ProviderResult:
        started = time.monotonic()
        try:
            data = post_json(
                self._client,
                self._url,
                self.payload(messages, schema, seed, max_tokens),
                retries=self.max_retries,
            )
        except ProviderError as exc:
            if self.think is not None and "support thinking" in str(exc):
                # Some Ollama versions refuse the flag for models that cannot
                # think at all. Stop sending it and ask again.
                self.think = None
                return self.complete(messages, schema, seed, max_tokens)
            if "not found" in str(exc):
                raise ProviderError(
                    f"{exc}. Run `ollama pull {self.model}` on the Ollama machine."
                ) from exc
            raise
        message = data.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if data.get("done_reason") == "length":
            self._needs_room = True  # the next ones get the full limit
        if not isinstance(content, str) or not content.strip():
            raise ProviderError(f"empty answer (done_reason={data.get('done_reason')})")
        raw = prompt.strip_code_fence(content)
        tokens_in = _int(data.get("prompt_eval_count")) or estimate_tokens(messages[-1]["content"])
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


def _seed(request_hash: str) -> int:
    """A stable per-request seed: the same request gets the same sampling."""
    return int(request_hash[:8], 16)
