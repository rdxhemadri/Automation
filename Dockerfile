# syntax=docker/dockerfile:1.7
#
# Steward — identity daemon, MCP servers and CLI in one image.
#
    # Everything mutable lives in /data (config, SQLite, Hermes profiles), so the
# container is disposable and the volume is the installation. The desktop half
# (browser profiles, app launch) still needs a real desktop session: run Hermes
# on the machine whose screen people use, or use the agent's own container
# (`steward-hermes`, started by docker-compose.yml) with a chat gateway.
ARG PYTHON_VERSION=3.12

# ---------------------------------------------------------------- build ----
# Wheels, not a source install: the runtime stage never needs a compiler, and
# hatchling gets the README and the example config it force-includes.
FROM python:${PYTHON_VERSION}-slim AS build

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /src
COPY pyproject.toml README.md steward.example.yaml ./
COPY src ./src
RUN pip wheel --wheel-dir /wheels .

# -------------------------------------------------------------- runtime ----
FROM python:${PYTHON_VERSION}-slim AS runtime

ARG STEWARD_VERSION=0.5.1
ARG VCS_REF=unknown
ARG BUILD_DATE=unknown

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    STEWARD_CONFIG=/data/steward.yaml \
    STEWARD_DB=/data/var/steward.db \
    HERMES_HOME=/data/hermes \
    XDG_CACHE_HOME=/data/cache \
    STEWARD_MCP_TRANSPORT=http

# gosu drops from root to the steward uid after the entrypoint has fixed
# ownership of a bind-mounted volume. Nothing else is needed at runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends gosu \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /wheels /wheels
RUN pip install /wheels/*.whl && rm -rf /wheels

COPY docker/entrypoint.sh /usr/local/bin/steward-entrypoint
COPY steward.example.yaml /app/steward.example.yaml
RUN chmod 0755 /usr/local/bin/steward-entrypoint \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin steward \
    && mkdir -p /data/var /data/hermes /data/cache \
    && chown -R steward:steward /data /app

WORKDIR /data
VOLUME ["/data"]
EXPOSE 8790

LABEL org.opencontainers.image.title="Steward" \
      org.opencontainers.image.description="Identity-aware automation agent for a home or small office" \
      org.opencontainers.image.source="https://github.com/rdxhemadri/Automation" \
      org.opencontainers.image.documentation="https://github.com/rdxhemadri/Automation/blob/main/docs/SETUP-DOCKER.md" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${STEWARD_VERSION}" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.created="${BUILD_DATE}"

# /healthz is unauthenticated and returns no data, which is exactly what a
# container healthcheck wants. It is the same probe OPERATIONS.md tells you to
# script in a monitor.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8790/healthz', timeout=4)"

# 0.0.0.0 inside the container; compose publishes it on loopback only, because
# the process holds the Home Assistant token.
ENTRYPOINT ["/usr/local/bin/steward-entrypoint"]
CMD ["steward", "run", "--host", "0.0.0.0", "--port", "8790"]
