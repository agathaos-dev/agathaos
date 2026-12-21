# The Agatha server image (server/README.md, docs/decisions/0140).
# Build from the repository root:  docker build -f server/Dockerfile -t agatha-server .
# No secret goes into any layer: keys, tokens and passwords are files mounted at
# run time (compose secrets), and the node key is created on the data volume.

# -- the web app ---------------------------------------------------------------
FROM node:24.22.0-bookworm-slim AS web
# Must equal packageManager in web/package.json.
RUN npm install --global pnpm@12.14.0
WORKDIR /src/web
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build

# -- the Python packages -------------------------------------------------------
FROM python:3.12.15-slim-bookworm AS python
COPY --from=ghcr.io/astral-sh/uv:0.13.4 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/agatha
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY core core
COPY node node
COPY server server
COPY integrations/shortcut integrations/shortcut
COPY integrations/clickup integrations/clickup
RUN uv sync --locked --no-dev --no-editable --package agathaos-server

# -- the runtime (compose: target runtime) -------------------------------------
FROM python:3.12.15-slim-bookworm AS runtime
RUN apt-get update \
    && apt-get install --yes --no-install-recommends git openssh-client \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --user-group --create-home agatha \
    && mkdir -p /data /run/agatha \
    && chown agatha:agatha /data /run/agatha \
    && chmod 0700 /run/agatha
COPY --from=python /opt/agatha /opt/agatha
COPY --from=web /src/web/dist /opt/agatha-web
# Two malloc arenas instead of eight per core: the server's threads otherwise keep
# freed memory apart and its RSS grows (docs/decisions/0186).
ENV PATH=/opt/agatha/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    MALLOC_ARENA_MAX=2 \
    AGATHA_DATA=/data \
    AGATHA_WEB_DIR=/opt/agatha-web
USER agatha
WORKDIR /data
VOLUME ["/data"]
EXPOSE 7340
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('AGATHA_PORT', '7340') + '/health', timeout=4)"]
ENTRYPOINT ["agatha-server"]
CMD ["serve"]

# -- Render (render.yaml builds this last stage) -------------------------------
# Render mounts the disk at /data and the secret files at /etc/secrets (group
# 1000); the disk's owner is not documented. The container starts as root,
# `agatha-render` gives /data to uid 10001 and runs everything as that user.
# Also the off-Render backup's tools: age, rclone and pg_dump 17 (Render
# Postgres 17) from the PostgreSQL apt repository.
FROM runtime AS render
USER root
RUN apt-get update \
    && apt-get install --yes --no-install-recommends age rclone postgresql-common \
    && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
    && apt-get install --yes --no-install-recommends postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/* \
    && (getent group 1000 >/dev/null || groupadd --gid 1000 secrets) \
    && usermod --append --groups "$(getent group 1000 | cut -d: -f1)" agatha
COPY --chmod=0755 server/deploy/agatha-render server/deploy/backup-render.sh /usr/local/bin/
ENTRYPOINT ["agatha-render"]
CMD ["serve"]

