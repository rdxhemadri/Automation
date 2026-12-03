#!/usr/bin/env bash
# Turn a fresh Ubuntu VM into a real Steward lab, then prove it works on it.
#
# This is the persistent-hardware twin of .github/workflows/integration.yml:
# same steps, same tests, but on a box that keeps running. Written for Oracle
# Cloud Always Free (VM.Standard.A1.Flex, Ubuntu 24.04, arm64) and works on any
# Ubuntu 22.04+ machine, amd64 or arm64.
#
#   ./scripts/lab_vm.sh              # install, then run the whole lab
#   ./scripts/lab_vm.sh --keep       # same, but leave the lab up afterwards
#   ./scripts/lab_vm.sh --no-install # skip apt (already provisioned)
#   ./scripts/lab_vm.sh --soak       # add a three-hour soak after the load test
#
# Exit codes: 0 everything passed, 1 a step failed, 2 wrong machine.

set -euo pipefail

cd "$(dirname "$0")/.."
ROOT=$(pwd)

KEEP=0
INSTALL=1
SOAK=0
for arg in "$@"; do
  case "$arg" in
    --keep) KEEP=1 ;;
    --no-install) INSTALL=0 ;;
    --soak) SOAK=1 ;;
    -h|--help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
fail() { printf '\033[31mFAIL\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = Linux ] || fail "this runs on the Linux box being tested, not elsewhere"

ARCH=$(uname -m)
CPUS=$(nproc)
MEM_MB=$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo)
step "Host: $ARCH, ${CPUS} vCPU, ${MEM_MB} MB RAM, $(grep -m1 PRETTY_NAME /etc/os-release | cut -d= -f2- | tr -d '\"')"

# --- prerequisites ---------------------------------------------------------
if [ "$INSTALL" = 1 ]; then
  step "Installing system prerequisites"
  sudo apt-get update -qq
  sudo apt-get install -y -qq --no-install-recommends \
    ca-certificates curl git python3 python3-venv python3-pip xvfb x11-utils \
    docker.io docker-compose-v2
  sudo usermod -aG docker "$USER" || true
  # Chrome has no arm64 Linux build, so Chromium is the browser on A1 shapes.
  # Steward looks for /usr/bin/chromium, /usr/bin/chromium-browser and
  # /snap/bin/chromium, so any of these satisfies it.
  if ! command -v chromium > /dev/null 2>&1; then
    sudo snap install chromium > /dev/null 2>&1 || sudo apt-get install -y -qq chromium-browser
  fi
  # Group membership only applies to new logins; talk to the daemon as root once.
  if ! docker info > /dev/null 2>&1; then
    sudo chmod 666 /var/run/docker.sock
  fi
fi

command -v docker > /dev/null || fail "docker is not installed"
docker compose version > /dev/null || fail "docker compose v2 is not installed"
command -v chromium > /dev/null || command -v chromium-browser > /dev/null \
  || fail "no chromium on PATH (install it, or set browser_profiles.chrome)"
command -v Xvfb > /dev/null || fail "Xvfb is not installed"

# --- python env ------------------------------------------------------------
if [ ! -d .venv ]; then
  step "Creating .venv"
  python3 -m venv .venv
fi
# shellcheck disable=SC1091
. .venv/bin/activate
step "Installing Steward with the lab extras"
python -m pip install -q -U pip
python -m pip install -q -e ".[dev,lab]"

export STEWARD_BROWSER_NO_SANDBOX=1   # Chrome's sandbox cannot start in a VM image
export STEWARD_TOKEN=lab-token

# --- the real stack --------------------------------------------------------
step "Starting Home Assistant, Ollama and the MQTT broker"
docker compose -f deploy/lab/docker-compose.yml --profile llm up -d --wait \
  mosquitto homeassistant ollama
docker compose -f deploy/lab/docker-compose.yml --profile llm run --rm ollama-pull

step "Bootstrapping Home Assistant (owner account + long-lived token)"
eval "$(python scripts/ha_bootstrap.py --base-url http://127.0.0.1:8123 \
  --mqtt-broker mosquitto)"
export HA_URL HA_TOKEN
curl -fsS -H "Authorization: Bearer $HA_TOKEN" "$HA_URL/api/" \
  | python -c "import json,sys; print('HA:', json.load(sys.stdin)['message'])"

# --- the suite -------------------------------------------------------------
step "Real-stack integration tests (real hub, real model, real browser, radio path)"
export STEWARD_INTEGRATION=1
export OLLAMA_URL=http://127.0.0.1:11434
export MQTT_HOST=127.0.0.1
export MQTT_PORT=1883
set +e
xvfb-run -a --server-args="-screen 0 1280x1024x24" \
  pytest tests/integration -q -ra --durations=10
TESTS=$?
set -e

step "Load test"
python -m steward.cli run --config steward.example.yaml --db /tmp/stress.db \
  --port 8790 > /tmp/stress-daemon.log 2>&1 &
DAEMON_PID=$!
trap '[ "$KEEP" = 1 ] || kill "$DAEMON_PID" 2>/dev/null || true' EXIT
for _ in $(seq 1 60); do
  curl -fsS http://127.0.0.1:8790/healthz > /dev/null 2>&1 && break
  sleep 0.5
done
# More concurrency than CI gets, because this box is not shared with other jobs.
set +e
python scripts/stress.py --base-url http://127.0.0.1:8790 --token "$STEWARD_TOKEN" \
  --concurrency 32 --requests 6000 --max-p95 400
STRESS=$?
set -e

# The long run a 45-minute CI job cannot do. `--soak` actually soaks: it keeps
# the same daemon under load and watches RSS, descriptors, WAL size and p95 for
# as long as you leave it, because this box is not billed by the minute.
SOAK_STATUS=0
if [ "$SOAK" = 1 ]; then
  step "Soak (Ctrl-C to stop; readings every round)"
  set +e
  python scripts/soak.py --base-url http://127.0.0.1:8790 --token "$STEWARD_TOKEN" \
    --pid "$DAEMON_PID" --db /tmp/stress.db --minutes 180 --concurrency 8 \
    --max-p95 500 --json-out /tmp/soak.json
  SOAK_STATUS=$?
  set -e
fi

step "Doctor against the real hub"
python -m steward.cli doctor --config steward.example.yaml | tee /tmp/doctor.log
grep -q "\[PASS\] home assistant" /tmp/doctor.log || fail "doctor did not pass the hub"

if [ "$KEEP" = 1 ]; then
  step "Containers left running (docker compose -f deploy/lab/docker-compose.yml ps)"
fi

printf '\n'
[ "$TESTS" = 0 ] && echo "integration suite: PASS" || echo "integration suite: FAIL (exit $TESTS)"
[ "$STRESS" = 0 ] && echo "load test: PASS" || echo "load test: FAIL (exit $STRESS)"
if [ "$SOAK" = 1 ]; then
  [ "$SOAK_STATUS" = 0 ] && echo "soak: PASS" || echo "soak: FAIL (exit $SOAK_STATUS)"
fi
echo "logs: /tmp/stress-daemon.log, /tmp/doctor.log, /tmp/soak.json"
[ "$TESTS" = 0 ] && [ "$STRESS" = 0 ] && [ "$SOAK_STATUS" = 0 ]
