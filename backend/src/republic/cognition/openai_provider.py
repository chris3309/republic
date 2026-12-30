"""Tier 3 through OpenAI's Chat Completions API.

Works with api.openai.com and with any server that speaks the same API (set
OPENAI_BASE_URL), for example vLLM, LM Studio or Ollama's /v1 endpoint.

The answer is constrained with Structured Outputs (`response_format` with a
strict JSON schema whose `action_id` is an enum of the offered ids), and the
engine still validates it again.

Cost is computed from the token counts the API reports and a price per
million tokens (`OpenAIPrices`). Prices change: check them on OpenAI's pricing
page and set COGNITION_PRICE_INPUT_PER_MTOK / COGNITION_PRICE_OUTPUT_PER_MTOK
for the model you use.
"""

from __future__ import annotations

import json
import time

import httpx
from pydantic import BaseModel

from republic.cognition import biography, mind, prompt, speech
from republic.cognition.biography import BiographyRequest
from republic.cognition.http import ProviderError, post_json
from republic.cognition.mind import MindRequest
from republic.cognition.provider import CognitionRequest, ProviderResult, estimate_tokens
from republic.cognition.speech import SpeechRequest

DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"


class OpenAIPrices(BaseModel):
    """USD per one million tokens."""

    input_per_mtok: float = 0.0
    output_per_mtok: float = 0.0

    def cost_micro_usd(self, tokens_in: int, tokens_out: int) -> int:
        # USD per 1M tokens equals micro-USD per token, so no scaling is needed.
        return round(tokens_in * self.input_per_mtok + tokens_out * self.output_per_mtok)


# Standard-tier prices from OpenAI's pricing page, read on 2026-12-27.
# Used only when no price is set in the environment. Unknown models cost 0
# here, so set the prices yourself if you want the cost budget to apply.
KNOWN_PRICES: dict[str, OpenAIPrices] = {
    "gpt-4o-mini": OpenAIPrices(input_per_mtok=0.15, output_per_mtok=0.60),
    "gpt-4.1-mini": OpenAIPrices(input_per_mtok=0.40, output_per_mtok=1.60),
    "gpt-6-luna": OpenAIPrices(input_per_mtok=0.10, output_per_mtok=0.50),
}


class OpenAICognitionProvider:
    def __init__(
        self,
        *,
        api_key: str | None,
        model: str = DEFAULT_OPENAI_MODEL,
        base_url: str = DEFAULT_OPENAI_BASE_URL,
        prices: OpenAIPrices | None = None,
        temperature: float | None = None,
        max_output_tokens: int = 300,
        timeout_seconds: float = 20.0,
        max_retries: int = 1,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        # The name is stored with every record, so replays and the event feed
        # show which model made each decision.
        self.name = f"openai:{model}"
        self.prices = prices or KNOWN_PRICES.get(model, OpenAIPrices())
        self.temperature = temperature
        self.max_output_tokens = max_output_tokens
        self.max_retries = max_retries
        # Set once an answer did not fit in a small limit (see `_most_tokens`).
        self._needs_room = False
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        # httpx.Client is safe to share between the service's worker threads.
        self._client = httpx.Client(timeout=timeout_seconds, transport=transport)

    def payload(
        self,
        messages: list[dict[str, str]],
        schema: dict[str, object],
        name: str,
        max_tokens: int | None = None,
    ) -> dict[str, object]:
        body: dict[str, object] = {
            "model": self.model,
            "messages": messages,
            "max_completion_tokens": self._most_tokens(max_tokens),
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": name, "strict": True, "schema": schema},
            },
        }
        if self.temperature is not None:
            body["temperature"] = self.temperature
        return body

    def _most_tokens(self, wanted: int | None) -> int:
        """The limit for one answer. Models that reason before they answer use
        up a small limit doing so. The first answer that does not fit shows
        that this is one of them, and the next ones get the full limit."""
        if wanted is None or self._needs_room:
            return self.max_output_tokens
        return min(wanted, self.max_output_tokens)

    def cost_reserve(
        self, request: CognitionRequest | SpeechRequest | MindRequest | BiographyRequest
    ) -> int:
        """Conservative allowance before dispatch, including schema and completion."""
        most = self.max_output_tokens
        if isinstance(request, MindRequest):
            most = self._most_tokens(request.max_tokens)
            body = self.payload(
                mind.mind_messages(request), mind.mind_schema(request), "citizen_mind", most
            )
        elif isinstance(request, BiographyRequest):
            most = self._most_tokens(request.max_tokens)
            body = self.payload(
                biography.biography_messages(request),
                biography.biography_schema(),
                "citizen_biography",
                most,
            )
        elif isinstance(request, SpeechRequest):
            body = self.payload(
                speech.speech_messages(request), speech.speech_schema(request), "citizen_speech"
            )
        else:
            body = self.payload(
                prompt.messages(request), prompt.response_schema(request), "citizen_decision"
            )
        # Budget one token per serialized byte. Actual usage replaces this estimate.
        return self.prices.cost_micro_usd(len(json.dumps(body).encode()), most)

    def decide(self, request: CognitionRequest) -> ProviderResult:
        return self.complete(
            prompt.messages(request), prompt.response_schema(request), "citizen_decision"
        )

    def speak(self, request: SpeechRequest) -> ProviderResult:
        return self.complete(
            speech.speech_messages(request),
            speech.speech_schema(request),
            "citizen_speech",
            request.max_tokens,
        )

    def answer(self, request: MindRequest) -> ProviderResult:
        return self.complete(
            mind.mind_messages(request),
            mind.mind_schema(request),
            "citizen_mind",
            request.max_tokens,
        )

    def write(self, request: BiographyRequest) -> ProviderResult:
        return self.complete(
            biography.biography_messages(request),
            biography.biography_schema(),
            "citizen_biography",
            request.max_tokens,
        )

    def complete(
        self,
        messages: list[dict[str, str]],
        schema: dict[str, object],
        name: str,
        max_tokens: int | None = None,
    ) -> ProviderResult:
        started = time.monotonic()
        data = post_json(
            self._client,
            self._url,
            self.payload(messages, schema, name, max_tokens),
            headers=self._headers,
            retries=self.max_retries,
        )
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ProviderError("response has no choices")
        message = choices[0].get("message") or {}
        if not isinstance(message, dict):
            raise ProviderError("response has no message")
        if message.get("refusal"):
            raise ProviderError(f"model refused: {str(message['refusal'])[:150]}")
        content = message.get("content")
        reason = choices[0].get("finish_reason")
        if reason == "length":
            self._needs_room = True
        if not isinstance(content, str) or not content.strip():
            raise ProviderError(f"empty answer (finish_reason={reason})")
        raw = prompt.strip_code_fence(content)

        usage = data.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        # Fall back to an estimate if a compatible server reports no usage.
        tokens_in = _int(usage.get("prompt_tokens")) or estimate_tokens(json.dumps(messages))
        tokens_out = _int(usage.get("completion_tokens")) or estimate_tokens(raw)
        return ProviderResult(
            raw_text=raw,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_micro_usd=self.prices.cost_micro_usd(tokens_in, tokens_out),
            latency_ms=round((time.monotonic() - started) * 1000),
        )

    def close(self) -> None:
        self._client.close()


def _int(value: object) -> int:
    return value if isinstance(value, int) and value >= 0 else 0
