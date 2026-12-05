"""Sentrara, as any customer's backend calls it: one base URL, one key,
OpenAI's request format plus `sentrara.context`, and its decisions read from
headers and error codes. The key stays here; the browser never sees it."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import unquote

import httpx
import orjson

from lender.config import get_settings
from lender.documents import Passage
from lender.models import Borrower
from lender.profiles import PROFILES

_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        settings = get_settings()
        _client = httpx.AsyncClient(
            base_url=settings.sentrara_url,
            timeout=httpx.Timeout(settings.gateway_timeout_s, connect=5.0),
        )
    return _client


def use(transport: httpx.AsyncBaseTransport | None) -> None:
    """Tests answer with a transport of their own."""
    global _client
    _client = (
        httpx.AsyncClient(base_url=get_settings().sentrara_url, transport=transport)
        if transport
        else None
    )


async def aclose() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


def _headers(borrower: Borrower, **extra: str) -> dict[str, str]:
    settings = get_settings()
    profile = PROFILES.get(borrower.profile)
    key = settings.sentrara_small_key if profile and profile.small else settings.sentrara_key
    return {"authorization": f"Bearer {key}", "x-sentrara-user": borrower.id, **extra}


@dataclass(slots=True)
class Meta:
    call_id: str
    outcome: str
    redacted_types: list[str]
    allowance_warning: bool


@dataclass(slots=True)
class Delta:
    text: str


@dataclass(slots=True)
class Done:
    finish_reason: str


@dataclass(slots=True)
class Refused:
    status: int
    code: str
    message: str
    call_id: str | None
    retry_after_s: int | None = None
    resets_on: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


Event = Meta | Delta | Done | Refused


# How many times a retry waits for the first attempt to finish answering.
_WAITS = 5


def _refusal(response: httpx.Response, body: dict[str, Any]) -> Refused:
    error = body.get("error") or {}
    retry = response.headers.get("retry-after")
    return Refused(
        status=response.status_code,
        code=str(error.get("code") or "error"),
        message=str(error.get("message") or "The assistant could not answer just now."),
        call_id=response.headers.get("x-sentrara-call-id"),
        retry_after_s=int(retry) if retry and retry.isdigit() else None,
        resets_on=error.get("resets_on"),
    )


async def chat(
    borrower: Borrower,
    messages: list[dict[str, str]],
    context: list[Passage],
    idempotency_key: str,
    consenting: Callable[[], Awaitable[bool]],
) -> AsyncIterator[Event]:
    """One streamed answer. A network failure, or a stream that ends without
    finishing, is tried once more with the same Idempotency-Key: Sentrara
    finishes the first attempt and replays it whole, or asks for a moment while
    it is still answering. Consent is read afresh for each attempt, so a
    withdrawal made meanwhile holds."""
    profile = PROFILES.get(borrower.profile)
    loan = [{"id": "loan", "text": profile.facts}] if profile else []
    body = {
        "model": get_settings().model,
        "stream": True,
        "messages": messages,
        # The loan's facts too, as the system message gives them, so an answer
        # from them (the EMI date, EMIs paid) is checked against what the model read.
        "sentrara": {"context": [{"id": p.id, "text": p.text} for p in context] + loan},
    }
    attempt = waits = 0
    while True:
        headers = _headers(borrower, **{"idempotency-key": idempotency_key})
        if await consenting():
            headers["x-sentrara-consent"] = "training"
        try:
            async with client().stream(
                "POST", "/v1/chat/completions", headers=headers, json=body
            ) as response:
                if response.status_code == 200 and response.headers.get(
                    "content-type", ""
                ).startswith("application/json"):
                    # A retry Sentrara answered from the first attempt: whole, not streamed.
                    whole = orjson.loads(await response.aread())
                    choice = (whole.get("choices") or [{}])[0]
                    yield Meta(
                        call_id=response.headers.get("x-sentrara-call-id", ""),
                        outcome=response.headers.get("x-sentrara-outcome", "allowed"),
                        redacted_types=[],
                        allowance_warning=False,
                    )
                    yield Delta(str((choice.get("message") or {}).get("content") or ""))
                    yield Done(str(choice.get("finish_reason") or "stop"))
                    return
                if response.status_code != 200:
                    raw = await response.aread()
                    try:
                        parsed = orjson.loads(raw)
                    except orjson.JSONDecodeError:
                        parsed = {}
                    refused = _refusal(response, parsed if isinstance(parsed, dict) else {})
                    if refused.code == "idempotency_key_in_progress" and waits < _WAITS:
                        waits += 1
                        await asyncio.sleep(min(refused.retry_after_s or 1, 2))
                        continue
                    yield refused
                    return
                kinds = response.headers.get("x-sentrara-redacted-types", "")
                yield Meta(
                    call_id=response.headers.get("x-sentrara-call-id", ""),
                    outcome=response.headers.get("x-sentrara-outcome", "allowed"),
                    redacted_types=[k for k in kinds.split(",") if k],
                    allowance_warning=response.headers.get("x-sentrara-allowance-warning")
                    == "true",
                )
                finish: str | None = None
                ended = False
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        ended = True
                        break
                    chunk = orjson.loads(data)
                    for choice in chunk.get("choices") or []:
                        text = (choice.get("delta") or {}).get("content")
                        if text:
                            yield Delta(text)
                        if choice.get("finish_reason"):
                            finish = choice["finish_reason"]
                if not ended and finish is None:
                    # Cut off before the end: not an answer to record as finished.
                    raise httpx.RemoteProtocolError("the stream ended before it finished")
                yield Done(finish or "stop")
                return
        # A timeout is retried like a dropped connection.
        except (
            httpx.ConnectError,
            httpx.ReadError,
            httpx.RemoteProtocolError,
            httpx.TimeoutException,
        ):
            if attempt == 1:
                yield Refused(503, "unreachable", "The assistant could not be reached.", None)
                return
            attempt += 1


async def usage(borrower: Borrower) -> dict[str, Any]:
    response = await client().get(f"/v1/customers/{borrower.id}/usage", headers=_headers(borrower))
    response.raise_for_status()
    result: dict[str, Any] = response.json()
    return result


async def dispute(borrower: Borrower, call_id: str, reason: str) -> httpx.Response:
    return await client().post(
        f"/v1/calls/{call_id}/disputes", headers=_headers(borrower), json={"reason": reason}
    )


async def dispute_status(borrower: Borrower, call_id: str) -> httpx.Response:
    return await client().get(f"/v1/calls/{call_id}/disputes", headers=_headers(borrower))


async def data_request(borrower: Borrower, kind: str) -> httpx.Response:
    return await client().post(
        f"/v1/customers/{borrower.id}/data-requests",
        headers=_headers(borrower),
        json={"type": kind},
    )


async def data_request_status(borrower: Borrower, request_id: str) -> httpx.Response:
    return await client().get(
        f"/v1/customers/{borrower.id}/data-requests/{request_id}", headers=_headers(borrower)
    )


async def report(borrower: Borrower, request_id: str) -> httpx.Response:
    return await client().get(
        f"/v1/customers/{borrower.id}/data-requests/{request_id}/report",
        headers=_headers(borrower),
    )


def message_header(value: str | None) -> str | None:
    return unquote(value) if value else None
