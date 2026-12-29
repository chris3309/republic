"""The small HTTP layer shared by the OpenAI and Ollama providers.

We call both APIs directly with httpx instead of through LiteLLM: each is one
POST with a JSON body, and this keeps the dependency list short (see
docs/DECISION_ENGINE.md, "Providers"). Errors raise `ProviderError`; the
cognition service records the message and the citizen falls back to Tier 2.
Messages never include request headers, so an API key cannot leak into a
record.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import httpx

# Rate limits and server-side failures are worth one more try; a bad request,
# a wrong key or a missing model are not.
RETRY_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504})
MAX_BACKOFF_SECONDS = 4.0


class ProviderError(RuntimeError):
    """A provider call failed. The message is safe to store and display."""


class ProviderTimeoutError(ProviderError, TimeoutError):
    """The remote service may have processed this request."""


def post_json(
    client: httpx.Client,
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
    retries: int = 1,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """POST `payload` and return the decoded JSON object, retrying transient errors."""
    attempt = 0
    while True:
        try:
            resp = client.post(url, json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"timed out after {client.timeout.read}s") from exc
        except httpx.TransportError as exc:
            if attempt < retries:
                attempt += 1
                sleep(min(MAX_BACKOFF_SECONDS, 0.5 * 2**attempt))
                continue
            raise ProviderError(f"could not reach {url}: {type(exc).__name__}") from exc
        if resp.status_code in RETRY_STATUS and attempt < retries:
            attempt += 1
            sleep(_backoff(resp, attempt))
            continue
        if resp.status_code >= 400:
            raise ProviderError(f"HTTP {resp.status_code}: {_error_detail(resp)}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError("response body is not JSON") from exc
        if not isinstance(data, dict):
            raise ProviderError("response body is not a JSON object")
        return data


def _backoff(resp: httpx.Response, attempt: int) -> float:
    retry_after = resp.headers.get("retry-after")
    if retry_after:
        try:
            return min(MAX_BACKOFF_SECONDS, max(0.0, float(retry_after)))
        except ValueError:
            pass
    return min(MAX_BACKOFF_SECONDS, 0.5 * 2**attempt)


def _error_detail(resp: httpx.Response) -> str:
    """The API's own error message, if it sent one (OpenAI and Ollama both do)."""
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200]
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict) and isinstance(err.get("message"), str):
            return str(err["message"])[:200]
        if isinstance(err, str):
            return err[:200]
    return str(body)[:200]
