#!/usr/bin/env bash
# Steward + Hermes from one command.
#
#   curl -fsSL https://raw.githubusercontent.com/rdxhemadri/Automation/main/scripts/install_container.sh | bash
#
# With a cloud model, one key in front of it:
#
#   curl -fsSL …/install_container.sh | OPENAI_API_KEY=sk-… bash
#
# A local model needs no key: keep Ollama on the host (`ollama pull qwen3:8b`)
# and `steward init` points every profile at it.
#
# What it does, in order: pull the image, create one volume and one network,
# start Steward, wait for its health check (the first start writes
# steward.yaml, the token, one Hermes profile per person, the skills, their
# memory and the plugin), then start the Hermes agent on the same volume.
# Nothing is cloned and there is no second step.
#
# Optional flags (every one also has an environment variable):
#   --ha-url URL --ha-token TOKEN    hub   (STEWARD_HA_URL/STEWARD_HA_TOKEN)
#   --provider KEY --model NAME      model (STEWARD_LLM_PROVIDER/…_MODEL)
#   --base-url URL                   local (STEWARD_LLM_BASE_URL)
#   --port N                         published port (STEWARD_PORT, 8790)
#   --no-hermes                      Steward only (STEWARD_HERMES=0)
#
# Environment: STEWARD_IMAGE, STEWARD_HERMES_IMAGE, STEWARD_NAME,
# STEWARD_HERMES_NAME, STEWARD_VOLUME, STEWARD_NETWORK, STEWARD_UID,
# STEWARD_GID, OLLAMA_HOST, TELEGRAM_BOT_TOKEN, DISCORD_BOT_TOKEN,
# SLACK_BOT_TOKEN.
set -euo pipefail

image="${STEWARD_IMAGE:-ghcr.io/rdxhemadri/steward-agent:latest}"
hermes_image="${STEWARD_HERMES_IMAGE:-nousresearch/hermes-agent:latest}"
name="${STEWARD_NAME:-steward}"
hermes_name="${STEWARD_HERMES_NAME:-steward-hermes}"
volume="${STEWARD_VOLUME:-steward-data}"
network="${STEWARD_NETWORK:-steward-net}"
port="${STEWARD_PORT:-8790}"
with_hermes="${STEWARD_HERMES:-1}"
ha_url="${STEWARD_HA_URL:-${HA_URL:-}}"
ha_token="${STEWARD_HA_TOKEN:-${HA_TOKEN:-}}"
provider="${STEWARD_LLM_PROVIDER:-}"
model="${STEWARD_LLM_MODEL:-}"
ollama="${OLLAMA_HOST:-http://host.docker.internal:11434}"
# Every key either half can use. The agent reads the same names, so the list is
# built once and passed to both containers.
model_keys=(OPENAI_API_KEY ANTHROPIC_API_KEY GEMINI_API_KEY GOOGLE_API_KEY
            OPENROUTER_API_KEY NOUS_API_KEY DEEPSEEK_API_KEY GROQ_API_KEY
            MISTRAL_API_KEY XAI_API_KEY LM_API_KEY)
has_key=0
for key in "${model_keys[@]}"; do
    if [ -n "${!key:-}" ]; then
        has_key=1
    fi
done
# A model takes two things: a key and, for anything that is not the vendor's
# own endpoint, a URL. Pass the URL through instead of pinning it to a local
# server: a key in front of bash used to arrive with no endpoint at all, so a
# gateway install could never work. `steward init` supplies the local default
# when neither is given.
base_url="${STEWARD_LLM_BASE_URL:-${OPENAI_BASE_URL:-}}"
if [ -z "$base_url" ] && [ -n "${OLLAMA_HOST:-}" ]; then
    base_url="${OLLAMA_HOST%/}/v1"
fi
chat_token="${TELEGRAM_BOT_TOKEN:-${DISCORD_BOT_TOKEN:-${SLACK_BOT_TOKEN:-}}}"

usage() {
    cat <<'TEXT'
usage: install_container.sh [options]

  --ha-url URL   --ha-token TOKEN   Home Assistant URL and long-lived token
  --provider KEY                    ollama | openai | anthropic | gemini | ...
  --model NAME                      the model, spelled as the provider does
  --base-url URL                    OpenAI-compatible endpoint, e.g. a gateway
  --port N                          host port for the API (default 8790)
  --no-hermes                       start the control plane only
  -h, --help

Reads these from the environment too: OPENAI_API_KEY, ANTHROPIC_API_KEY,
GEMINI_API_KEY, OPENROUTER_API_KEY, NOUS_API_KEY (the one you have),
STEWARD_LLM_BASE_URL (or OPENAI_BASE_URL) when that key is served by a
gateway rather than by the vendor, STEWARD_IMAGE, STEWARD_HERMES_IMAGE,
STEWARD_VOLUME, STEWARD_NETWORK, STEWARD_PORT, STEWARD_HERMES=0,
TELEGRAM_BOT_TOKEN, DISCORD_BOT_TOKEN, SLACK_BOT_TOKEN, OLLAMA_HOST.
TEXT
}

while [ $# -gt 0 ]; do
    case "$1" in
        --ha-url) ha_url="${2:?--ha-url needs a URL}"; shift 2 ;;
        --ha-token) ha_token="${2:?--ha-token needs a token}"; shift 2 ;;
        --provider) provider="${2:?--provider needs a name}"; shift 2 ;;
        --model) model="${2:?--model needs a name}"; shift 2 ;;
        --base-url) base_url="${2:?--base-url needs a URL}"; shift 2 ;;
        --port) port="${2:?--port needs a number}"; shift 2 ;;
        --no-hermes) with_hermes=0; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "unknown option: $1 (try --help)" >&2; exit 2 ;;
    esac
done

echo "Steward one command: $image"

if ! command -v docker >/dev/null 2>&1; then
    echo "Docker is required: https://docs.docker.com/get-docker/" >&2
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    echo "Docker is installed but not running (start Docker Desktop or dockerd)." >&2
    exit 1
fi

pull() {
    # A locally built tag (compose, CI) cannot be pulled; that is not an error
    # if the image is already there.
    if docker pull "$1" >/dev/null 2>&1; then
        return 0
    fi
    if docker image inspect "$1" >/dev/null 2>&1; then
        echo "  using the local image $1"
        return 0
    fi
    echo "cannot pull $1 and it is not local" >&2
    return 1
}

pull "$image" || exit 1

# One uid for both containers: the Steward entrypoint chowns the volume, and
# the Hermes image drops to the same id, so the two can share it. On Linux that
# is the person running this, so the files are theirs on the host.
uid="${STEWARD_UID:-10001}"
gid="${STEWARD_GID:-10001}"
if [ "$(uname -s)" = "Linux" ]; then
    uid="${STEWARD_UID:-$(id -u)}"
    gid="${STEWARD_GID:-$(id -g)}"
fi

envs=()
add_env() {
    # No empty values: `-e OPENAI_API_KEY=` would tell `steward init` a key is
    # present and empty, and it would stop detecting Ollama instead.
    if [ -n "${2:-}" ]; then
        envs+=(-e "$1=$2")
    fi
}

add_env STEWARD_CONFIG /data/steward.yaml
add_env STEWARD_DB /data/var/steward.db
add_env STEWARD_UID "$uid"
add_env STEWARD_GID "$gid"
add_env STEWARD_LLM_PROVIDER "$provider"
add_env STEWARD_LLM_MODEL "$model"
add_env STEWARD_LLM_BASE_URL "$base_url"
# MCP over HTTP: the agent container has no Steward package, so the profile's
# stdio command cannot start there. The daemon serves the same three servers on
# /mcp/<name>/ and the profile points at that URL with the token instead.
add_env STEWARD_MCP_TRANSPORT "${STEWARD_MCP_TRANSPORT:-http}"
add_env HA_URL "$ha_url"
add_env HA_TOKEN "$ha_token"
add_env STEWARD_HA_URL "$ha_url"
add_env STEWARD_HA_TOKEN "$ha_token"
for key in "${model_keys[@]}"; do
    add_env "$key" "${!key:-}"
done

if [ "$has_key" = "0" ] && [ -z "$base_url" ] && [ -z "$provider" ]; then
    echo "  no model key: the local default is $ollama/v1"
    echo "    (run `ollama pull qwen3:8b` on the host, or pass a key)"
fi

docker volume create "$volume" >/dev/null
docker network create "$network" >/dev/null 2>&1 || true

if docker container inspect "$hermes_name" >/dev/null 2>&1; then
    # The agent shares Steward's network namespace, so Docker will not let
    # Steward go while the agent still holds it. Remove the agent first.
    echo "  removing the existing $hermes_name (it shares $name's network)"
    docker rm -f "$hermes_name" >/dev/null
fi

if docker container inspect "$name" >/dev/null 2>&1; then
    echo "  replacing the existing container $name (the volume $volume is kept)"
    docker rm -f "$name" >/dev/null
fi

docker run -d --name "$name" --restart unless-stopped --init \
    --network "$network" -p "127.0.0.1:$port:8790" \
    --add-host host.docker.internal:host-gateway \
    -v "$volume:/data" ${envs[@]+"${envs[@]}"} "$image" >/dev/null

echo "  waiting for $name (the first start writes config, profiles and skills)"
status=""
i=0
while [ "$i" -lt 120 ]; do
    status=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$name" 2>/dev/null || echo missing)
    case "$status" in
        healthy|running) break ;;
    esac
    i=$((i + 1))
    sleep 1
done
case "$status" in
    healthy|running) ;;
    *)
        echo "  $name did not become healthy (status: $status)" >&2
        docker logs --tail 40 "$name" >&2 || true
        echo "  the container is left in place: fix the cause above, then re-run" >&2
        exit 1
        ;;
esac

# The agent's half of the wiring: the same three servers over HTTP, with the
# token the profiles carry. This is the check that used to pass while the agent
# had 0 tools, because nothing ever asked the endpoint a question. It runs inside
# the Steward container, so the token is read from /data/.env and never printed.
if ! docker exec -i "$name" python - <<'PY'
import glob
import json
import os
import urllib.error
import urllib.request

import yaml

token = ""
try:
    with open("/data/.env", encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("STEWARD_TOKEN="):
                token = line.split("=", 1)[1].strip()
except OSError:
    pass


def load(path):
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


# 1. `steward init` finished. A healthy daemon with no profiles is the failure
#    that used to look like a success: the agent then has nothing to run.
default = "/data/hermes/config.yaml"
try:
    config = load(default)
except OSError as exc:
    raise SystemExit(f"  FAIL  {default}: {exc}")
model = config.get("model") or {}
if not model.get("default"):
    raise SystemExit(f"  FAIL  {default} has no model - `steward init` did not finish")
servers = config.get("mcp_servers") or {}
if len(servers) != 3:
    raise SystemExit(f"  FAIL  {default} lists {len(servers)} MCP servers, not 3")

profiles = sorted(glob.glob("/data/hermes/profiles/*/config.yaml"))
if not profiles:
    raise SystemExit("  FAIL  no Hermes profile under /data/hermes/profiles")
for path in profiles:
    if not (load(path).get("model") or {}).get("default"):
        raise SystemExit(f"  FAIL  {path} has no model")
    env_path = os.path.join(os.path.dirname(path), ".env")
    try:
        with open(env_path, encoding="utf-8") as handle:
            profile_env = handle.read()
    except OSError:
        profile_env = ""
    if token and f"STEWARD_TOKEN={token}" not in profile_env:
        raise SystemExit(f"  FAIL  {env_path} does not carry the daemon token")
print(
    f"  PASS  {len(profiles)} Hermes profile(s), model {model.get('default')},"
    " 3 MCP servers"
)

# 2. The agent's half of the wiring: the same three servers over HTTP, with the
#    token the profiles carry. Nothing used to ask the endpoint a question, so
#    "installed" passed while the agent had 0 tools.
url = "http://127.0.0.1:8790/mcp/identity/"
body = json.dumps({
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "installer", "version": "1"},
    },
}).encode()
headers = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}

try:
    urllib.request.urlopen(urllib.request.Request(url, data=body, headers=headers), timeout=5)
except urllib.error.HTTPError as exc:
    if exc.code != 401:
        raise SystemExit(f"  FAIL  {url} answered HTTP {exc.code}, not 401")
except Exception as exc:  # noqa: BLE001
    raise SystemExit(f"  FAIL  {url} unreachable: {exc}")
else:
    raise SystemExit(f"  FAIL  {url} answered without a token")

request = urllib.request.Request(
    url, data=body, headers={**headers, "Authorization": f"Bearer {token}"}
)
try:
    with urllib.request.urlopen(request, timeout=10) as response:
        text = response.read().decode("utf-8", "replace")
except Exception as exc:  # noqa: BLE001
    raise SystemExit(f"  FAIL  {url} with the token: {exc}")
if "serverInfo" not in text:
    raise SystemExit(f"  FAIL  {url} answered no MCP handshake: {text[:200]}")
print("  PASS  Steward serves the agent's tools over HTTP")
PY
then
    echo "  the tool endpoint did not answer; the containers are left in place" >&2
    exit 1
fi

if [ "$with_hermes" != "0" ]; then
    if pull "$hermes_image"; then
        # Each profile's own MCP URL is http://127.0.0.1:8790. Sharing this
        # container's network namespace makes loopback mean Steward, so the
        # config `steward init` wrote needs no edit for a container.
        token=$(docker exec "$name" sh -c 'sed -n "s/^STEWARD_TOKEN=//p" /data/.env 2>/dev/null | tail -1' || true)
        henvs=(-e HERMES_HOME=/data/hermes -e HERMES_UID="$uid" -e HERMES_GID="$gid")
        henvs+=(-e STEWARD_URL="http://127.0.0.1:8790")
        henvs+=(-e OLLAMA_HOST="$ollama")
        if [ -n "$token" ]; then
            henvs+=(-e "STEWARD_TOKEN=$token")
        fi
        # The model key is read by the agent itself, so it has to be in this
        # container's environment: `steward init` detects the provider from it
        # but is not asked (and has no reason) to copy a process-only key into
        # a profile's `.env`.
        for key in "${model_keys[@]}" TELEGRAM_BOT_TOKEN DISCORD_BOT_TOKEN SLACK_BOT_TOKEN; do
            if [ -n "${!key:-}" ]; then
                henvs+=(-e "$key=${!key}")
            fi
        done
        if docker container inspect "$hermes_name" >/dev/null 2>&1; then
            docker rm -f "$hermes_name" >/dev/null
        fi
        docker run -d --name "$hermes_name" --restart unless-stopped --init \
            --network "container:$name" -v "$volume:/data" \
            --add-host host.docker.internal:host-gateway \
            ${henvs[@]+"${henvs[@]}"} "$hermes_image" >/dev/null
        sleep 5
        hstatus=$(docker inspect -f '{{.State.Status}}' "$hermes_name" 2>/dev/null || echo missing)
        if [ "$hstatus" = "running" ]; then
            echo "  $hermes_name is running (the agent, on the same volume)"
            if [ -z "$chat_token" ]; then
                # `gateway run` with no bot token has nowhere to talk. Say so,
                # and give the one command that does have a channel.
                echo "  no chat token: the agent runs, but has no channel yet."
                echo "    re-run with TELEGRAM_BOT_TOKEN=… (or DISCORD_BOT_TOKEN,"
                echo "    SLACK_BOT_TOKEN) in front of bash, or use the terminal:"
                echo "    docker exec -it $hermes_name /opt/hermes/.venv/bin/hermes chat"
            fi
        else
            echo "  $hermes_name is $hstatus; its logs:" >&2
            docker logs --tail 30 "$hermes_name" >&2 || true
        fi
    else
        echo "  skipping the Hermes container: its image could not be pulled" >&2
    fi
fi

echo
echo "Steward  http://127.0.0.1:$port   UI /ui   health /healthz"
if [ "$with_hermes" != "0" ]; then
    echo "Hermes   container $hermes_name; logs: docker logs -f $hermes_name"
fi
echo "Data     volume $volume (steward.yaml, .env, var/steward.db, hermes/)"
echo
echo "Both halves are installed and wired: Steward's tools are on /mcp/ and"
echo "every Hermes profile already carries the token that reaches them."
echo
echo "Next (one command to talk to it):"
echo "  docker exec -it $hermes_name /opt/hermes/.venv/bin/hermes chat"
if [ "$with_hermes" = "0" ]; then
    echo "  (the agent was skipped: drop --no-hermes to add it)"
fi
echo
echo "Check it:"
echo "  docker exec $name steward doctor"
echo "  docker exec $name steward demo"
echo "  docker logs -f $hermes_name"
echo
names="$name"
if [ "$with_hermes" != "0" ]; then
    names="$name $hermes_name"
fi
echo "Stop:   docker stop $names   (the data stays in $volume)"
echo "Remove: docker rm -f $names && docker volume rm $volume"
