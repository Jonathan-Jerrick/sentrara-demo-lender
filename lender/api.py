"""The borrower's API. Every route that reads or changes data takes the borrower
from the signed cookie, and every query is filtered by that borrower's id: a
message, dispute or report id from someone else is the same 404 as one that
never existed."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
import orjson
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lender import documents, gateway, limits, sealing
from lender.config import get_settings
from lender.db import SessionDep, session_scope
from lender.models import Borrower, Conversation, DataRequest, Dispute, Message
from lender.profiles import PROFILES, system_prompt
from lender.security import BorrowerDep, clear_borrower, client_ip, new_borrower_id, set_borrower

router = APIRouter(prefix="/api")

# The reason codes the borrower picks from, as Sentrara names them.
REASONS = ("did_not_mean_that", "real_question", "other")


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewBorrower(Body):
    profile: Literal["personal", "home", "gold", "two-wheeler", "small"]


class Send(Body):
    text: str = Field(min_length=1, max_length=20_000)
    # The same key on a network retry, so the answer is not charged twice.
    idempotency_key: str = Field(min_length=8, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")


class DisputeIn(Body):
    reason: Literal["did_not_mean_that", "real_question", "other"]


class ConsentIn(Body):
    training: bool


# ---------------------------------------------------------------------------
# shapes
# ---------------------------------------------------------------------------


def _profile(borrower: Borrower) -> dict[str, Any]:
    profile = PROFILES[borrower.profile]
    return {"id": profile.id, "title": profile.title, "summary": profile.summary}


def _borrower_view(borrower: Borrower) -> dict[str, Any]:
    return {
        "profile": _profile(borrower),
        "consent_training": borrower.consent_training,
        "created_at": borrower.created_at.isoformat(),
    }


def _message_view(message: Message, dispute: Dispute | None) -> dict[str, Any]:
    text = sealing.open_sealed(
        message.ciphertext, message.nonce, message.borrower_id, str(message.id)
    )
    return {
        "id": str(message.id),
        "role": message.role,
        "text": text,
        "created_at": message.created_at.isoformat(),
        "call_id": message.call_id,
        "outcome": message.outcome,
        "redacted_types": [k for k in message.redacted_types.split(",") if k],
        "sources": message.sources,
        "refusal": {
            "code": gateway.public_code(message.refusal_code or ""),
            "message": gateway.wording(message.refusal_code or "", message.refusal_message or ""),
            "retry_at": message.retry_at.isoformat() if message.retry_at else None,
            "resets_on": message.resets_on,
        }
        if message.refusal_code
        else None,
        "finish_reason": message.finish_reason,
        "dispute": {"status": dispute.status, "reason": dispute.reason} if dispute else None,
    }


async def _conversation(session: AsyncSession, borrower: Borrower) -> Conversation:
    current = (
        await session.execute(
            select(Conversation)
            .where(Conversation.borrower_id == borrower.id)
            .order_by(Conversation.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if current is None:
        current = Conversation(borrower_id=borrower.id)
        session.add(current)
        await session.flush()
    return current


async def _messages(
    session: AsyncSession, borrower: Borrower, conversation: Conversation
) -> list[Message]:
    return list(
        (
            await session.execute(
                select(Message)
                .where(
                    Message.borrower_id == borrower.id, Message.conversation_id == conversation.id
                )
                .order_by(Message.created_at, Message.role.desc())
            )
        )
        .scalars()
        .all()
    )


def _error(status: int, code: str, message: str, retry_after: int | None = None) -> JSONResponse:
    headers = {"retry-after": str(retry_after)} if retry_after else None
    return JSONResponse(
        status_code=status, content={"error": {"code": code, "message": message}}, headers=headers
    )


# ---------------------------------------------------------------------------
# the borrower
# ---------------------------------------------------------------------------


@router.get("/session")
async def session_info(request: Request, session: SessionDep) -> dict[str, Any]:
    from lender.security import current_borrower

    try:
        borrower: Borrower | None = await current_borrower(request, session)
    except HTTPException:
        borrower = None
    return {
        "borrower": _borrower_view(borrower) if borrower else None,
        "profiles": [
            {"id": p.id, "title": p.title, "summary": p.summary} for p in PROFILES.values()
        ],
        "max_message_chars": get_settings().max_message_chars,
    }


@router.post("/borrowers", status_code=201)
async def start(body: NewBorrower, response: Response, session: SessionDep) -> dict[str, Any]:
    """A private borrower of this browser's own. No password: the signed cookie is it."""
    borrower = Borrower(id=new_borrower_id(), profile=body.profile)
    session.add(borrower)
    await session.flush()
    session.add(Conversation(borrower_id=borrower.id))
    await session.flush()
    await session.refresh(borrower)
    set_borrower(response, borrower.id)
    return _borrower_view(borrower)


@router.post("/conversations", status_code=201)
async def new_chat(borrower: BorrowerDep, session: SessionDep) -> dict[str, Any]:
    conversation = Conversation(borrower_id=borrower.id)
    session.add(conversation)
    await session.flush()
    return {"id": str(conversation.id), "messages": []}


@router.get("/conversation")
async def conversation(borrower: BorrowerDep, session: SessionDep) -> dict[str, Any]:
    current = await _conversation(session, borrower)
    messages = await _messages(session, borrower, current)
    disputes = {
        d.message_id: d
        for d in (
            await session.execute(select(Dispute).where(Dispute.borrower_id == borrower.id))
        ).scalars()
    }
    return {
        "id": str(current.id),
        "messages": [_message_view(m, disputes.get(m.id)) for m in messages],
    }


# ---------------------------------------------------------------------------
# chatting
# ---------------------------------------------------------------------------


def _sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: ".encode() + orjson.dumps(data) + b"\n\n"


@router.post("/messages", response_model=None)
async def send(
    body: Send, request: Request, borrower: BorrowerDep, session: SessionDep
) -> Response:
    settings = get_settings()
    text = body.text.strip()
    if not text or len(text) > settings.max_message_chars:
        return _error(
            400,
            "too_long",
            f"Messages are at most {settings.max_message_chars:,} characters.",
        )
    current = await _conversation(session, borrower)
    # A browser retry of a message already sent: the same message, and the same
    # Idempotency-Key to Sentrara, which replays its answer.
    mine = (
        await session.execute(
            select(Message).where(
                Message.borrower_id == borrower.id,
                Message.idempotency_key == body.idempotency_key,
                Message.role == "user",
            )
        )
    ).scalar_one_or_none()
    refused = (
        await limits.take_message(session, borrower.id, client_ip(request))
        if mine is None
        else None
    )
    if refused is not None:
        # Counted even when refused, so the counts are committed with the refusal.
        await session.commit()
        return _error(429, "rate_limited", refused.message, refused.retry_after_s)
    # Sentrara decided this one already (it has a call id): replay that. One
    # that never reached Sentrara (unreachable) is tried again.
    if mine is not None and mine.call_id:
        reply = (
            await session.execute(
                select(Message).where(
                    Message.borrower_id == borrower.id,
                    Message.role == "assistant",
                    Message.call_id == mine.call_id,
                )
            )
        ).scalar_one_or_none()
        if mine.refusal_code or reply is not None:
            # Already answered or refused: the same outcome again, not a second call.
            return StreamingResponse(
                _replay(borrower, mine, reply),
                media_type="text/event-stream",
                headers={"cache-control": "no-cache", "x-accel-buffering": "no"},
            )
    history = (
        [
            m
            for m in await _messages(session, borrower, current)
            if m.refusal_code is None and m.id != (mine.id if mine else None)
        ][-settings.history_messages :]
        if settings.history_messages
        else []
    )
    passages = documents.search(text)
    if mine is None:
        mine = Message(
            id=uuid.uuid4(),
            conversation_id=current.id,
            borrower_id=borrower.id,
            role="user",
            ciphertext="",
            nonce="",
            idempotency_key=body.idempotency_key,
            sources=[{"id": p.id, "title": p.title, "text": p.text} for p in passages],
        )
        mine.ciphertext, mine.nonce = sealing.seal(text, borrower.id, str(mine.id))
        session.add(mine)
    await session.commit()

    prompt = [{"role": "system", "content": system_prompt(PROFILES[borrower.profile], passages)}]
    for past in history:
        prompt.append(
            {
                "role": past.role,
                "content": sealing.open_sealed(
                    past.ciphertext, past.nonce, borrower.id, str(past.id)
                ),
            }
        )
    prompt.append({"role": "user", "content": text})
    return StreamingResponse(
        _relay(borrower, mine, current.id, prompt, passages, body.idempotency_key),
        media_type="text/event-stream",
        headers={"cache-control": "no-cache", "x-accel-buffering": "no"},
    )


async def _replay(borrower: Borrower, mine: Message, reply: Message | None) -> AsyncIterator[bytes]:
    """A message sent again by the browser, answered from what was recorded."""
    yield _sse("accepted", {"message_id": str(mine.id), "sources": mine.sources})
    if reply is None:
        yield _sse(
            "refused",
            {
                "status": 403 if mine.outcome == "blocked" else 429,
                "code": gateway.public_code(mine.refusal_code or ""),
                "message": gateway.wording(mine.refusal_code or "", mine.refusal_message or ""),
                "call_id": mine.call_id,
                "retry_at": mine.retry_at.isoformat() if mine.retry_at else None,
                "resets_on": mine.resets_on,
            },
        )
        return
    yield _sse(
        "meta",
        {
            "call_id": mine.call_id,
            "outcome": mine.outcome,
            "redacted_types": [k for k in mine.redacted_types.split(",") if k],
            "allowance_warning": False,
        },
    )
    yield _sse(
        "delta",
        {"text": sealing.open_sealed(reply.ciphertext, reply.nonce, borrower.id, str(reply.id))},
    )
    yield _sse("done", {"message_id": str(reply.id), "finish_reason": reply.finish_reason})


async def _consenting(borrower_id: str) -> bool:
    async with session_scope() as db:
        return bool(
            await db.scalar(select(Borrower.consent_training).where(Borrower.id == borrower_id))
        )


async def _relay(
    borrower: Borrower,
    mine: Message,
    conversation_id: uuid.UUID,
    prompt: list[dict[str, str]],
    passages: list[documents.Passage],
    idempotency_key: str,
) -> AsyncIterator[bytes]:
    """Sentrara's stream, relayed as this app's own events, and recorded."""
    answer: list[str] = []
    call_id: str | None = None
    yield _sse("accepted", {"message_id": str(mine.id), "sources": mine.sources})
    async for event in gateway.chat(
        borrower, prompt, passages, idempotency_key, lambda: _consenting(borrower.id)
    ):
        if isinstance(event, gateway.Meta):
            # A second answer after a cut-off one replaces it, never adds to it.
            answer.clear()
            call_id = event.call_id
            async with session_scope() as db:
                await db.execute(
                    update(Message)
                    .where(Message.id == mine.id, Message.borrower_id == borrower.id)
                    .values(
                        call_id=event.call_id,
                        outcome=event.outcome,
                        redacted_types=",".join(event.redacted_types),
                    )
                )
            yield _sse(
                "meta",
                {
                    "call_id": event.call_id,
                    "outcome": event.outcome,
                    "redacted_types": event.redacted_types,
                    "allowance_warning": event.allowance_warning,
                },
            )
        elif isinstance(event, gateway.Delta):
            answer.append(event.text)
            yield _sse("delta", {"text": event.text})
        elif isinstance(event, gateway.Done):
            reply = Message(
                id=uuid.uuid4(),
                conversation_id=conversation_id,
                borrower_id=borrower.id,
                role="assistant",
                ciphertext="",
                nonce="",
                call_id=call_id,
                finish_reason=event.finish_reason,
                sources=mine.sources,
            )
            reply.ciphertext, reply.nonce = sealing.seal(
                "".join(answer), borrower.id, str(reply.id)
            )
            async with session_scope() as db:
                kept = await db.scalar(
                    select(Message.id).where(
                        Message.borrower_id == borrower.id,
                        Message.role == "assistant",
                        Message.call_id == call_id,
                    )
                )
                if call_id is None or kept is None:
                    db.add(reply)
                else:
                    reply.id = kept
            yield _sse("done", {"message_id": str(reply.id), "finish_reason": event.finish_reason})
        elif isinstance(event, gateway.Refused):
            retry_at = (
                datetime.now(UTC) + timedelta(seconds=event.retry_after_s)
                if event.retry_after_s
                else None
            )
            async with session_scope() as db:
                await db.execute(
                    update(Message)
                    .where(Message.id == mine.id, Message.borrower_id == borrower.id)
                    .values(
                        call_id=event.call_id,
                        outcome="blocked" if event.status == 403 else "refused",
                        refusal_code=event.code,
                        refusal_message=event.message,
                        retry_at=retry_at,
                        resets_on=event.resets_on,
                    )
                )
            yield _sse(
                "refused",
                {
                    "status": event.status,
                    "code": event.code,
                    "message": event.message,
                    "call_id": event.call_id,
                    "retry_at": retry_at.isoformat() if retry_at else None,
                    "resets_on": event.resets_on,
                },
            )


# ---------------------------------------------------------------------------
# disputes
# ---------------------------------------------------------------------------


async def _own_message(session: AsyncSession, borrower: Borrower, message_id: str) -> Message:
    try:
        wanted = uuid.UUID(message_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No such message.") from None
    message = (
        await session.execute(
            select(Message).where(Message.id == wanted, Message.borrower_id == borrower.id)
        )
    ).scalar_one_or_none()
    if message is None:
        raise HTTPException(status_code=404, detail="No such message.")
    return message


@router.post("/messages/{message_id}/dispute", status_code=201)
async def dispute(
    message_id: str, body: DisputeIn, borrower: BorrowerDep, session: SessionDep
) -> dict[str, Any]:
    """ "This was a mistake", on a refusal. Sentrara files it as a label for
    its review queue; the borrower sees where it stands."""
    message = await _own_message(session, borrower, message_id)
    if not message.call_id or not message.refusal_code:
        raise HTTPException(status_code=400, detail="Only a refusal can be disputed.")
    existing = (
        await session.execute(select(Dispute).where(Dispute.message_id == message.id))
    ).scalar_one_or_none()
    if existing is not None:
        return {"status": existing.status, "reason": existing.reason}
    answered = await gateway.dispute(borrower, message.call_id, body.reason)
    if answered.status_code not in (200, 201):
        raise HTTPException(status_code=502, detail="The dispute could not be filed. Try again.")
    filed = answered.json()
    session.add(
        Dispute(
            id=filed["id"],
            message_id=message.id,
            borrower_id=borrower.id,
            call_id=message.call_id,
            reason=body.reason,
            status=filed["status"],
        )
    )
    return {"status": filed["status"], "reason": body.reason}


@router.get("/disputes")
async def disputes(borrower: BorrowerDep, session: SessionDep) -> dict[str, Any]:
    """Polled while one is open: Sentrara says when an analyst has decided.
    (On its own https hostname the app would hear by webhook instead.)"""
    rows = list(
        (await session.execute(select(Dispute).where(Dispute.borrower_id == borrower.id))).scalars()
    )
    for row in rows:
        if row.status != "open":
            continue
        answered = await gateway.dispute_status(borrower, row.call_id)
        if answered.status_code == 200 and answered.json().get("status") != row.status:
            row.status = str(answered.json()["status"])
            row.updated_at = datetime.now(UTC)
    return {"disputes": {str(r.message_id): {"status": r.status, "reason": r.reason} for r in rows}}


# ---------------------------------------------------------------------------
# allowance and consent
# ---------------------------------------------------------------------------


@router.get("/allowance")
async def allowance(borrower: BorrowerDep) -> dict[str, Any]:
    """Sentrara's usage API, as the borrower sees it: used and left, the
    reasons and their tips. Never the savings, which Sentrara keeps from it."""
    used = await gateway.usage(borrower)
    total = (used.get("limit") or 0) + (used.get("top_up") or 0)
    spent = int(used.get("used") or 0)
    share = spent / total if total else 0.0
    return {
        "used": spent,
        "limit": total or None,
        "left": used.get("left"),
        "resets_on": used.get("resets_on"),
        "share": round(min(share, 1.0), 4),
        "warning": bool(used.get("warning")) or share >= 0.8,
        "exhausted": bool(total) and spent >= total,
        "by_reason": [
            {"label": r["label"], "share": r["share"], "tip": r.get("tip")}
            for r in used.get("by_reason") or []
        ],
    }


@router.put("/consent")
async def consent(body: ConsentIn, borrower: BorrowerDep, session: SessionDep) -> dict[str, Any]:
    """On: calls carry Sentrara's consent header from now on. Off: a
    withdraw-consent request, so text already in its training store goes too."""
    if body.training == borrower.consent_training:
        return _borrower_view(borrower)
    if not body.training:
        answered = await gateway.data_request(borrower, "withdraw_consent")
        if answered.status_code != 201:
            raise HTTPException(status_code=502, detail="Could not withdraw consent. Try again.")
        filed = answered.json()
        session.add(
            DataRequest(
                id=filed["id"],
                borrower_id=borrower.id,
                type="withdraw_consent",
                status=filed["status"],
            )
        )
    await session.execute(
        update(Borrower).where(Borrower.id == borrower.id).values(consent_training=body.training)
    )
    borrower.consent_training = body.training
    return _borrower_view(borrower)


# ---------------------------------------------------------------------------
# my data
# ---------------------------------------------------------------------------


_DATA_REQUEST_WORDING = {
    "conflict": "You already have a request like this open.",
    "not_found": "We don't hold any data about you yet.",
}


def _data_request_refused(answered: httpx.Response) -> HTTPException:
    code = str((answered.json().get("error") or {}).get("code") or "error")
    gateway.logger.warning("sentrara refused the data request: %s", code)
    detail = _DATA_REQUEST_WORDING.get(
        code, "We couldn't file that request just now. Please try again later."
    )
    return HTTPException(status_code=answered.status_code, detail=detail)


@router.post("/my-data/report", status_code=201)
async def ask_for_report(borrower: BorrowerDep, session: SessionDep) -> dict[str, Any]:
    answered = await gateway.data_request(borrower, "access")
    if answered.status_code != 201:
        raise _data_request_refused(answered)
    filed = answered.json()
    session.add(
        DataRequest(id=filed["id"], borrower_id=borrower.id, type="access", status=filed["status"])
    )
    return {"status": filed["status"]}


@router.get("/my-data/report")
async def my_report(borrower: BorrowerDep, session: SessionDep) -> dict[str, Any]:
    """Where the latest access request stands, and once ready, the report: fetched
    from Sentrara once, kept sealed for this borrower only."""
    request = (
        await session.execute(
            select(DataRequest)
            .where(DataRequest.borrower_id == borrower.id, DataRequest.type == "access")
            .order_by(DataRequest.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if request is None:
        return {"status": None, "report": None}
    if request.report_ciphertext is None and request.status not in ("rejected", "expired"):
        state = await gateway.data_request_status(borrower, request.id)
        if state.status_code == 200:
            request.status = str(state.json()["status"])
        if request.status == "ready":
            fetched = await gateway.report(borrower, request.id)
            if fetched.status_code == 200:
                request.report_ciphertext, request.report_nonce = sealing.seal(
                    fetched.text, borrower.id, request.id
                )
                request.status = "delivered"
    report = (
        orjson.loads(
            sealing.open_sealed(
                request.report_ciphertext, request.report_nonce or "", borrower.id, request.id
            )
        )
        if request.report_ciphertext
        else None
    )
    return {"status": request.status, "report": report}


@router.post("/my-data/erase")
async def erase(borrower: BorrowerDep, session: SessionDep, response: Response) -> dict[str, Any]:
    """Sentrara erases what it holds once its Privacy officer approves; this
    app's own copy goes as soon as Sentrara has accepted the request: every
    conversation, message, dispute and report, and the borrower itself."""
    answered = await gateway.data_request(borrower, "erasure")
    if answered.status_code != 201:
        raise _data_request_refused(answered)
    reference = answered.json()["id"]
    await session.execute(delete(Borrower).where(Borrower.id == borrower.id))
    clear_borrower(response)
    return {"erased": True, "reference": reference}
