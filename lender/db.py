"""The engine and the request's session: one transaction per request."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from lender.config import get_settings


@lru_cache
def engine() -> AsyncEngine:
    return create_async_engine(
        get_settings().database_url, pool_size=5, max_overflow=5, pool_pre_ping=True
    )


@lru_cache
def sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine(), expire_on_commit=False, autoflush=False)


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    async with sessionmaker()() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def get_session() -> AsyncIterator[AsyncSession]:
    async with session_scope() as session:
        yield session


# Committed before the response goes out: a browser may use what it was just
# given (a new borrower's cookie) before a later commit would have landed.
SessionDep = Annotated[AsyncSession, Depends(get_session, scope="function")]


async def dispose() -> None:
    await engine().dispose()
