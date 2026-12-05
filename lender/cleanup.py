"""A borrower unused for 7 days is deleted with everything about them, daily."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete

from lender import limits
from lender.config import get_settings
from lender.db import session_scope
from lender.models import Borrower

EVERY_S = 24 * 3600


async def once() -> int:
    cutoff = datetime.now(UTC) - timedelta(days=get_settings().borrower_days)
    async with session_scope() as session:
        result = await session.execute(delete(Borrower).where(Borrower.last_seen_at < cutoff))
        await limits.sweep(session)
    return int(getattr(result, "rowcount", 0) or 0)


async def run() -> None:
    while True:
        with contextlib.suppress(Exception):
            await once()
        await asyncio.sleep(EVERY_S)
