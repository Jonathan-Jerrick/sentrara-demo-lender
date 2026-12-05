"""The borrower cookie, CSRF and the response headers.

A borrower is a random id bound to a signed, HttpOnly cookie: no password, and
nothing shared, so one visitor can never be another. Every state change carries
a double-submit CSRF token and must come from this site's own origin, as in
Sentrara.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import update

from lender import sealing
from lender.config import get_settings
from lender.db import SessionDep
from lender.models import Borrower

BORROWER_COOKIE = "lender_borrower"
CSRF_COOKIE = "lender_csrf"
CSRF_HEADER = "x-csrf-token"
PREFIX = "cust-demo-"
_SAFE = frozenset({"GET", "HEAD", "OPTIONS"})
# Writing last_seen_at on every request would turn reads into writes.
_SEEN_EVERY = timedelta(minutes=5)

HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'"
    ),
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
}


def new_borrower_id() -> str:
    return PREFIX + secrets.token_urlsafe(16)[:22]


def cookie_value(borrower_id: str) -> str:
    return f"{borrower_id}.{sealing.sign(borrower_id)}"


def borrower_from_cookie(raw: str | None) -> str | None:
    if not raw or "." not in raw:
        return None
    borrower_id, _, signature = raw.rpartition(".")
    if not borrower_id.startswith(PREFIX) or not sealing.verify(borrower_id, signature):
        return None
    return borrower_id


def set_borrower(response: Response, borrower_id: str) -> None:
    settings = get_settings()
    response.set_cookie(
        settings.cookie_name(BORROWER_COOKIE),
        cookie_value(borrower_id),
        max_age=settings.borrower_days * 86_400,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )


def clear_borrower(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        settings.cookie_name(BORROWER_COOKIE),
        path="/",
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
    )


def issue_csrf(response: Response) -> None:
    settings = get_settings()
    response.set_cookie(
        settings.cookie_name(CSRF_COOKIE),
        secrets.token_urlsafe(32),
        httponly=False,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )


_DEFAULT_PORTS = {"http": 80, "https": 443}


def origin_of(url: str) -> tuple[str, str, int] | None:
    """Scheme, host and port with the default port explicit; None for anything
    that is not an http(s) origin ("null", a malformed value)."""
    try:
        parts = urlsplit(url)
        scheme, host = parts.scheme.lower(), (parts.hostname or "").lower()
        port = parts.port or _DEFAULT_PORTS.get(scheme)
    except ValueError:
        return None
    if scheme not in _DEFAULT_PORTS or not host or port is None:
        return None
    # An origin is scheme, host and port, nothing else.
    if parts.path or parts.query or parts.fragment or parts.username or parts.password:
        return None
    return scheme, host, port


def same_origin(request: Request) -> bool:
    if request.headers.get("sec-fetch-site") == "cross-site":
        return False
    origin = request.headers.get("origin")
    if origin is None:
        return True
    seen = origin_of(origin)
    allowed = {
        origin_of(f"{request.url.scheme}://{request.headers.get('host') or ''}"),
        origin_of(get_settings().public_url),
    }
    return seen is not None and seen in allowed


def csrf_ok(request: Request) -> bool:
    if request.method in _SAFE:
        return True
    cookie = request.cookies.get(get_settings().cookie_name(CSRF_COOKIE)) or ""
    header = request.headers.get(CSRF_HEADER) or ""
    return (
        bool(cookie)
        and len(cookie) <= 128
        # compare_digest raises on non-ASCII text; such a token is simply wrong.
        and cookie.isascii()
        and header.isascii()
        and secrets.compare_digest(cookie, header)
        and same_origin(request)
    )


async def current_borrower(request: Request, session: SessionDep) -> Borrower:
    """The borrower this browser is, or 401. Another borrower's id cannot be
    claimed: the cookie is signed, and the id is never taken from the request."""
    borrower_id = borrower_from_cookie(
        request.cookies.get(get_settings().cookie_name(BORROWER_COOKIE))
    )
    borrower = await session.get(Borrower, borrower_id) if borrower_id else None
    if borrower is None:
        raise HTTPException(status_code=401, detail="Start as a new borrower to chat.")
    now = datetime.now(UTC)
    if now - borrower.last_seen_at > _SEEN_EVERY:
        await session.execute(
            update(Borrower).where(Borrower.id == borrower.id).values(last_seen_at=now)
        )
    return borrower


BorrowerDep = Annotated[Borrower, Depends(current_borrower)]


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""
