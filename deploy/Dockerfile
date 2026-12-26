# syntax=docker/dockerfile:1.7
# ---------------------------------------------------------------------------
# Stage 1 — build the two Vue frontends
# ---------------------------------------------------------------------------
FROM node:22-alpine AS frontend
RUN corepack enable
WORKDIR /src
COPY frontend/package.json frontend/pnpm-workspace.yaml frontend/pnpm-lock.yaml ./
COPY frontend/web/package.json ./web/package.json
COPY frontend/admin/package.json ./admin/package.json
RUN pnpm install --frozen-lockfile
COPY frontend/tokens ./tokens
COPY frontend/web ./web
COPY frontend/admin ./admin
RUN pnpm --filter @solune/web build && pnpm --filter @solune/admin build

# ---------------------------------------------------------------------------
# Stage 2 — Python runtime with the Solune kernel, plugins and ffmpeg
# ---------------------------------------------------------------------------
FROM python:3.13-slim AS runtime
ARG VERSION=0.1.15
ARG VCS_REF=unknown
LABEL org.opencontainers.image.title="Solune" \
      org.opencontainers.image.description="Solune (拾光) — everything-is-a-plugin self-hosted media center" \
      org.opencontainers.image.source="https://github.com/ThzxxArt/Solune" \
      org.opencontainers.image.url="https://github.com/ThzxxArt/Solune" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${VCS_REF}"
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    HOME=/data \
    SOLUNE_DATA_DIR=/data \
    SOLUNE_WEB_DIST=/app/frontend/web/dist \
    SOLUNE_ADMIN_DIST=/app/frontend/admin/dist
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 solune \
    && useradd --system --uid 10001 --gid solune --home-dir /data --shell /usr/sbin/nologin solune \
    && mkdir -p /data \
    && chown solune:solune /data
COPY --from=ghcr.io/astral-sh/uv:0.11.14 /uv /uvx /usr/local/bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY backend ./backend
COPY packages ./packages
COPY plugins ./plugins
RUN uv sync --all-packages --no-dev --frozen
COPY --from=frontend /src/web/dist ./frontend/web/dist
COPY --from=frontend /src/admin/dist ./frontend/admin/dist
VOLUME ["/data"]
EXPOSE 8000
USER solune
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/healthz || exit 1
CMD ["/app/.venv/bin/solune", "serve", "--host", "0.0.0.0", "--port", "8000", "--data-dir", "/data", "--web-dist", "/app/frontend/web/dist", "--admin-dist", "/app/frontend/admin/dist"]
