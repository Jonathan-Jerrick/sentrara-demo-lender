# Demo Lender in one image: the frontend is built, the locked Python environment
# resolved, and both copied into a slim image that runs as a non-root user and
# serves the API and the site. Base images are pinned by digest: to update one,
# `docker buildx imagetools inspect <name>:<tag>` and copy the top-level digest.

# Node 24 LTS, matching web/.nvmrc.
FROM node:24-alpine@sha256:116b800c3754b440ee0aa3ed2f20f5bf3d99a554bfd9adeea09ea8017f6e85f5 AS web
WORKDIR /build
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/tsconfig.json web/vite.config.ts web/index.html ./
COPY web/src/ ./src/
RUN npm run build


FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS deps
COPY --from=ghcr.io/astral-sh/uv:0.9.9@sha256:f6e3549ed287fee0ddde2460a2a74a2d74366f84b04aaa34c1f19fec40da8652 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/usr/local
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project


FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS runtime
# Debian's fixes for CVE-2026-124851 (zstd), CVE-2026-107494 and CVE-2026-124709
# (OpenSSL) and CVE-2026-136270 (glibc), until the pinned base image is rebuilt with them
RUN apt-get update \
    && apt-get install -y --no-install-recommends --only-upgrade libzstd1=1.5.7+dfsg-1+deb13u1 \
       libssl3t64=3.5.10-1~deb13u1 openssl=3.5.10-1~deb13u1 \
       openssl-provider-legacy=3.5.10-1~deb13u1 \
       libc6=2.41-12+deb13u6 libc-bin=2.41-12+deb13u6 \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 LENDER_WEB_ROOT=/app/web
WORKDIR /app
RUN groupadd --gid 10003 lender && useradd --uid 10003 --gid 10003 --no-create-home lender
COPY --from=deps /usr/local /usr/local
COPY --chown=lender:lender lender/ ./lender/
COPY --chown=lender:lender alembic/ ./alembic/
COPY --chown=lender:lender alembic.ini ./
COPY --from=web /build/dist ./web/
USER 10003:10003
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=4s --start-period=15s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"]
# No access log: a path is harmless, but nothing about a borrower needs keeping.
CMD ["uvicorn", "lender.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--no-access-log"]
