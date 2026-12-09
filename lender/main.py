"""Demo Lender's backend: a borrower API in front of Sentrara.

It also serves the built frontend (LENDER_WEB_ROOT), so the browser talks to one
origin and there is no CORS. Message text is never logged: nothing here logs a
body, and the image runs uvicorn without an access log.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.exceptions import HTTPException

from lender import cleanup, gateway
from lender.api import router
from lender.config import get_settings
from lender.db import dispose
from lender.security import CSRF_COOKIE, HEADERS, csrf_ok, issue_csrf


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    get_settings()
    sweeper = asyncio.create_task(cleanup.run(), name="borrower-cleanup")
    try:
        yield
    finally:
        sweeper.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sweeper
        await gateway.aclose()
        await dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Demo Lender",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.middleware("http")
    async def guard(request: Request, call_next: Any) -> Any:
        if request.url.path.startswith("/api/") and not csrf_ok(request):
            response: Any = JSONResponse(
                status_code=403,
                content={
                    "error": {"code": "csrf_failed", "message": "Reload the page and try again."}
                },
            )
        else:
            response = await call_next(request)
        settings = get_settings()
        if (
            request.url.path.startswith("/api/")
            and settings.cookie_name(CSRF_COOKIE) not in request.cookies
            and not any(
                h.startswith(f"{settings.cookie_name(CSRF_COOKIE)}=")
                for h in response.headers.getlist("set-cookie")
            )
        ):
            issue_csrf(response)
        for name, value in HEADERS.items():
            response.headers[name] = value
        # Strict-Transport-Security is Caddy's alone: it terminates TLS, and a
        # second copy from here made two headers on every answer.
        return response

    web_root = get_settings().web_root
    site = Path(web_root).resolve() if web_root else None

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        if (
            site is not None
            and exc.status_code == 404
            and request.method in ("GET", "HEAD")
            and not request.url.path.startswith("/api/")
        ):
            return _page(site, request.url.path.lstrip("/"))
        codes = {401: "no_borrower", 404: "not_found", 400: "bad_request", 502: "unavailable"}
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": codes.get(exc.status_code, "error"), "message": exc.detail}},
            # A 405 keeps its Allow header.
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "invalid", "message": "That request was not valid."}},
        )

    app.include_router(router)

    @app.get("/health", include_in_schema=False)
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def _page(root: Path, path: str) -> FileResponse:
    """The built frontend, for any path no route answers. An unknown path gets
    the page shell, so the browser's router decides what it means; nothing
    outside `root` is ever read."""
    target = (root / path).resolve()
    if path and target.is_relative_to(root) and target.is_file():
        # Hashed names: cached until the name changes.
        immutable = path.startswith("assets/")
        cache = "public, max-age=31536000, immutable" if immutable else "no-cache"
        return FileResponse(target, headers={"Cache-Control": cache})
    return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})


app = create_app()
