"""The small HTTP layer shared by the OpenAI and Ollama providers.

We call both APIs directly with httpx instead of through LiteLLM: each is one
POST with a JSON body, and this keeps the dependency list short (see
docs/DECISION_ENGINE.md, "Providers"). Errors raise `ProviderError`; the
cognition service records the message and the citizen falls back to Tier 2.
Messages never include request headers, so an API key cannot leak into a
record.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

import httpx

from republic.cognition.calls import check_wanted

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
    """POST `payload` and return the decoded JSON object, retrying transient errors.

    Hangs up as soon as nobody waits for the answer any more (cognition/calls.py).
    """
    attempt = 0
    while True:
        check_wanted()
        try:
            resp = _post(client, url, payload, headers)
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
        data = _parse(resp)
        if isinstance(data.get("error"), str):  # something went wrong half-way
            raise ProviderError(data["error"][:200])
        return data


def _post(
    client: httpx.Client, url: str, payload: dict[str, Any], headers: dict[str, str] | None
) -> httpx.Response:
    """Like `client.post`, but reads the answer piece by piece as it is written,
    so that it can stop in between. Leaving `with` early closes the connection."""
    started = time.monotonic()
    limit = client.timeout.read
    with client.stream("POST", url, json=payload, headers=headers) as resp:
        body = b""
        for piece in resp.iter_bytes():
            body += piece
            check_wanted()
            # httpx itself only limits the time between two pieces.
            if limit is not None and time.monotonic() - started > limit:
                raise httpx.ReadTimeout("the answer took too long")
        plain = {k: v for k, v in resp.headers.items() if k != "content-encoding"}
        return httpx.Response(resp.status_code, headers=plain, content=body)


def _parse(resp: httpx.Response) -> dict[str, Any]:
    """The JSON object in the body. Ollama writes an answer as one object per
    line, each with the next few characters: they are put together here."""
    lines = [line for line in resp.text.splitlines() if line.strip()]
    whole = len(lines) < 2 or not _is_object(lines[0])
    try:
        parts = [json.loads(resp.text)] if whole else [json.loads(line) for line in lines]
    except ValueError as exc:
        raise ProviderError("response body is not JSON") from exc
    if not all(isinstance(p, dict) for p in parts):
        raise ProviderError("response body is not a JSON object")
    data: dict[str, Any] = parts[-1]
    if len(parts) > 1:
        said = [p["message"].get("content") for p in parts if isinstance(p.get("message"), dict)]
        data["message"] = {"content": "".join(s for s in said if isinstance(s, str))}
        data.setdefault("error", next((p["error"] for p in parts if "error" in p), None))
    return data


def _is_object(line: str) -> bool:
    try:
        return isinstance(json.loads(line), dict)
    except ValueError:
        return False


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
