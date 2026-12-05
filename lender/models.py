"""The lender's own data. Conversation text is the lender's, so it lives here,
sealed; everything about a borrower goes with them after 7 days unused or on
erasure (every child row cascades from the borrower)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _borrower() -> Mapped[str]:
    return mapped_column(
        String(40), ForeignKey("borrowers.id", ondelete="CASCADE"), nullable=False, index=True
    )


class Borrower(Base):
    __tablename__ = "borrowers"

    # `cust-demo-` and 22 random characters: also the customer id Sentrara sees.
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    profile: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = _now()
    last_seen_at: Mapped[datetime] = _now()
    consent_training: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    borrower_id: Mapped[str] = _borrower()
    created_at: Mapped[datetime] = _now()


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    borrower_id: Mapped[str] = _borrower()
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    # AES-256-GCM, bound to the borrower and this row.
    ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    nonce: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = _now()
    call_id: Mapped[str | None] = mapped_column(String(64))
    outcome: Mapped[str | None] = mapped_column(String(24))
    # Category names only, from Sentrara's header ("pan,aadhaar").
    redacted_types: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    # Sentrara's refusal: its code and the rule's own customer message.
    refusal_code: Mapped[str | None] = mapped_column(String(48))
    refusal_message: Mapped[str | None] = mapped_column(Text)
    finish_reason: Mapped[str | None] = mapped_column(String(32))
    # When a suspension lifts (from retry-after) or an allowance resets.
    retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resets_on: Mapped[str | None] = mapped_column(String(32))
    idempotency_key: Mapped[str | None] = mapped_column(String(80))


class Dispute(Base):
    __tablename__ = "disputes"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    message_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    borrower_id: Mapped[str] = _borrower()
    call_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    updated_at: Mapped[datetime] = _now()


class DataRequest(Base):
    __tablename__ = "data_requests"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    borrower_id: Mapped[str] = _borrower()
    type: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = _now()
    # The access report, fetched once from Sentrara and sealed like messages.
    report_ciphertext: Mapped[str | None] = mapped_column(Text)
    report_nonce: Mapped[str | None] = mapped_column(String(32))


class Counter(Base):
    """Rate-limit windows, in the app's own database: it has no Redis."""

    __tablename__ = "counters"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
