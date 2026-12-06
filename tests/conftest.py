"""A fake Sentrara for the backend's tests, and the real `lender` database
when LENDER_DATABASE_URL is set (the app's own role: the tests empty its tables).

    LENDER_DATABASE_URL=postgresql+asyncpg://lender_app:<password>@127.0.0.1:5432/lender pytest
"""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import AsyncIterator, Iterator
from typing import Any

os.environ.setdefault("LENDER_DATA_KEY", secrets.token_hex(32))
os.environ.setdefault("LENDER_SENTRARA_KEY", "sentrara_test_" + "a" * 40)
os.environ.setdefault("LENDER_SENTRARA_SMALL_KEY", "sentrara_test_" + "b" * 40)

import httpx
import orjson
import pytest
import pytest_asyncio
import time_machine
from sqlalchemy import text

from lender import gateway
from lender.db import dispose, session_scope
from lender.main import create_app

requires_db = pytest.mark.skipif(
    not os.environ.get("LENDER_DATABASE_URL"), reason="needs the lender database"
)


class FakeSentrara:
    """Answers like the gateway: a stream, or a refusal, by what the test set."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.refuse: tuple[int, dict[str, Any], dict[str, str]] | None = None
        self.answer = "Your EMI is due on the 5th."
        self.headers: dict[str, str] = {}
        self.usage = {"used": 0, "limit": 20_000, "top_up": 0, "left": 20_000,
                      "resets_on": "2026-12-01", "warning": False, "by_reason": []}  # fmt: skip
        self.disputes: dict[str, str] = {}
        self.requests_opened: list[str] = []
        self.request_status = "pending"
        self.calls = 0
        # Streams to cut off before they finish, from the first one on.
        self.cut = 0
        # Answer whole, as Sentrara replays an answer it kept.
        self.whole = False
        # A data request Sentrara refuses: (status, code, message).
        self.data_refuse: tuple[int, str, str] | None = None

    def bodies(self, path: str) -> list[dict[str, Any]]:
        return [orjson.loads(r.content) for r in self.requests if r.url.path == path]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/v1/chat/completions":
            self.calls += 1
            call = f"call-{self.calls}"
            if self.refuse:
                status, error, headers = self.refuse
                return httpx.Response(
                    status,
                    json={"error": error},
                    headers={"x-sentrara-call-id": call, **headers},
                )
            if self.whole:
                return httpx.Response(
                    200,
                    json={
                        "choices": [{"message": {"content": self.answer}, "finish_reason": "stop"}]
                    },
                    headers={"x-sentrara-call-id": call, "x-sentrara-outcome": "allowed"},
                )
            words = self.answer.split(" ")
            chunks = [
                {
                    "choices": [
                        {"index": 0, "delta": {"content": w + (" " if i < len(words) - 1 else "")}}
                    ]
                }
                for i, w in enumerate(words)
            ]
            if self.cut:
                self.cut -= 1
                chunks = chunks[:2]
                end = b""
            else:
                chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
                end = b"data: [DONE]\n\n"
            body = b"".join(b"data: " + orjson.dumps(c) + b"\n\n" for c in chunks) + end
            return httpx.Response(
                200,
                content=body,
                headers={
                    "content-type": "text/event-stream",
                    "x-sentrara-call-id": call,
                    "x-sentrara-outcome": "allowed",
                    **self.headers,
                },
            )
        if path.endswith("/usage"):
            return httpx.Response(200, json={"customer_id": "x", "month": "2026-11", **self.usage})
        if path.endswith("/disputes"):
            call = path.split("/")[3]
            if request.method == "POST":
                self.disputes[call] = "open"
                return httpx.Response(
                    201, json={"id": f"d-{call}", "call_id": call, "status": "open"}
                )
            if call in self.disputes:
                return httpx.Response(200, json={"id": f"d-{call}", "status": self.disputes[call]})
            return httpx.Response(404, json={"error": {"message": "No dispute"}})
        if path.endswith("/data-requests"):
            if self.data_refuse:
                status, code, message = self.data_refuse
                return httpx.Response(status, json={"error": {"code": code, "message": message}})
            kind = orjson.loads(request.content)["type"]
            self.requests_opened.append(kind)
            rid = f"r-{len(self.requests_opened)}"
            return httpx.Response(201, json={"id": rid, "type": kind, "status": "pending"})
        if path.endswith("/report"):
            if self.request_status != "ready":
                return httpx.Response(409, json={"error": {"message": "Not ready yet."}})
            return httpx.Response(200, json={"calls": [{"outcome": "allowed"}], "customer": "x"})
        if "/data-requests/" in path:
            rid = path.rsplit("/", 1)[1]
            if rid not in {f"r-{n}" for n in range(1, len(self.requests_opened) + 1)}:
                return httpx.Response(404, json={"error": {"message": "No such request."}})
            return httpx.Response(200, json={"id": rid, "status": self.request_status})
        return httpx.Response(404)


@pytest.fixture
def sentrara() -> Iterator[FakeSentrara]:
    fake = FakeSentrara()
    gateway.use(httpx.MockTransport(fake))
    yield fake
    gateway.use(None)


@pytest.fixture
def fresh_minute() -> Iterator[None]:
    """The limits count per calendar minute, so a burst that straddles one never
    trips them. The test's clock starts at the top of the next minute."""
    with time_machine.travel((time.time() // 60 + 1) * 60, tick=True):
        yield


async def _empty() -> None:
    async with session_scope() as db:
        await db.execute(text("DELETE FROM borrowers"))
        await db.execute(text("DELETE FROM counters"))


@pytest_asyncio.fixture
async def clean() -> AsyncIterator[None]:
    await _empty()
    yield
    await _empty()
    await dispose()


def browser(ip: str = "198.51.100.7", app: Any = None) -> httpx.AsyncClient:
    """A visitor's browser: it echoes the CSRF cookie in a header on every write."""
    holder: dict[str, httpx.AsyncClient] = {}

    async def add_token(request: httpx.Request) -> None:
        token = holder["client"].cookies.get("lender_csrf")
        if (
            token
            and request.method not in ("GET", "HEAD")
            and "x-csrf-token" not in request.headers
        ):
            request.headers["x-csrf-token"] = token

    http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app or create_app(), client=(ip, 51000)),
        base_url="http://localhost:8090",
        event_hooks={"request": [add_token]},
    )
    holder["client"] = http
    return http


async def borrower(http: httpx.AsyncClient, profile: str = "personal") -> dict[str, Any]:
    await http.get("/api/session")
    started = await http.post("/api/borrowers", json={"profile": profile})
    assert started.status_code == 201, started.text
    body: dict[str, Any] = started.json()
    return body


def events(raw: str) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in raw.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if "event" in lines:
            out.append((lines["event"], orjson.loads(lines["data"])))
    return out


async def say(
    http: httpx.AsyncClient, text: str, key: str | None = None
) -> list[tuple[str, dict[str, Any]]]:
    response = await http.post(
        "/api/messages", json={"text": text, "idempotency_key": key or secrets.token_hex(8)}
    )
    assert response.status_code == 200, response.text
    return events(response.text)
