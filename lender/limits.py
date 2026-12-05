"""The limits that keep a public demo on Groq's free tier: per borrower and per
address, a minute and a day; across everyone, real calls a day. Counted in the
app's own Postgres, which survives a restart; addresses are stored as keyed
hashes, never as they are."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from lender import sealing
from lender.config import get_settings
from lender.models import Counter

IST = ZoneInfo("Asia/Kolkata")
RESTING = "The demo is resting until midnight IST. Please come back then."


@dataclass(slots=True)
class Refusal:
    message: str
    retry_after_s: int


def _midnight_ist(now: datetime) -> datetime:
    local = now.astimezone(IST)
    return (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


async def _bump(session: AsyncSession, key: str, until: datetime) -> int:
    statement = (
        pg_insert(Counter)
        .values(key=key, count=1, expires_at=until)
        .on_conflict_do_update(index_elements=[Counter.key], set_={"count": Counter.count + 1})
        .returning(Counter.count)
    )
    return int((await session.execute(statement)).scalar_one())


async def take_message(session: AsyncSession, borrower_id: str, ip: str) -> Refusal | None:
    """Count one message; refuse past any limit. Counted before the call, so a
    burst cannot slip through while calls are in flight."""
    settings = get_settings()
    now = datetime.now(UTC)
    minute = now.replace(second=0, microsecond=0)
    day = now.astimezone(IST).date().isoformat()
    midnight = _midnight_ist(now)
    address = sealing.pseudonym(ip)
    for who in (f"b:{borrower_id}", f"ip:{address}"):
        if await _bump(session, f"{who}:m:{minute:%Y%m%d%H%M}", minute + timedelta(minutes=1)) > (
            settings.messages_per_minute
        ):
            return Refusal("You're sending messages quickly. Please wait a minute.", 60)
        if await _bump(session, f"{who}:d:{day}", midnight) > settings.messages_per_day:
            seconds = int((midnight - now).total_seconds())
            return Refusal(
                "That's today's limit for this demo. You can chat again after midnight IST.",
                seconds,
            )
    if await _bump(session, f"all:d:{day}", midnight) > settings.calls_per_day:
        return Refusal(RESTING, int((midnight - now).total_seconds()))
    return None


async def sweep(session: AsyncSession) -> int:
    result = await session.execute(delete(Counter).where(Counter.expires_at < func.now()))
    return int(getattr(result, "rowcount", 0) or 0)
