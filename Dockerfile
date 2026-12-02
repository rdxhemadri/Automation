# Steward daemon — for always-on deployments.
#
# Desktop control (browser profiles, app launch) needs a real desktop session,
# so this image is for the *home/office control plane*, not for driving a GUI.
# Run Hermes on the host or in its own container and point its MCP servers at
# this daemon.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STEWARD_CONFIG=/data/steward.yaml \
    STEWARD_DB=/data/var/steward.db

WORKDIR /app

# Install first for better layer caching. hatchling needs the README, and the
# wheel force-includes steward.example.yaml (the image ships an example site).
COPY pyproject.toml README.md steward.example.yaml ./
COPY src ./src
RUN pip install --no-cache-dir .

# Non-root: the daemon needs no privileges and holds a hub token.
RUN useradd --create-home --uid 10001 steward \
    && mkdir -p /data/var \
    && chown -R steward:steward /data /app
USER steward

VOLUME ["/data"]
EXPOSE 8790

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:8790/healthz', timeout=3)"

# 0.0.0.0 inside the container; publish it on the host's loopback only.
CMD ["steward", "run", "--host", "0.0.0.0", "--port", "8790"]
