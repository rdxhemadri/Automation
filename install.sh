#!/usr/bin/env bash
# Steward installer for macOS / Linux.
#
#   curl -fsSL https://<your-host>/install.sh | bash
#
# It creates a virtual environment next to the checkout (or in ~/.steward/app),
# installs the package, and starts the guided setup. Nothing is written outside
# the install directory except ~/.hermes (Hermes itself) and ~/.steward.
set -euo pipefail

REPO_URL="${STEWARD_REPO:-https://github.com/rdxhemadri/Automation.git}"
INSTALL_DIR="${STEWARD_HOME:-$HOME/.steward/app}"
PYTHON_BIN="${PYTHON:-python3}"

say() { printf '%s\n' "$*"; }

command -v "$PYTHON_BIN" >/dev/null 2>&1 || {
  say "Python 3.10+ is required. Install it, then re-run this script."
  exit 1
}

if [ ! -d "$INSTALL_DIR/.git" ]; then
  say "→ fetching Steward into $INSTALL_DIR"
  command -v git >/dev/null 2>&1 || { say "git is required"; exit 1; }
  mkdir -p "$(dirname "$INSTALL_DIR")"
  git clone --depth 1 "$REPO_URL" "$INSTALL_DIR"
else
  say "→ updating $INSTALL_DIR"
  git -C "$INSTALL_DIR" pull --ff-only || true
fi

cd "$INSTALL_DIR"
say "→ creating virtual environment"
"$PYTHON_BIN" -m venv .venv
.venv/bin/python -m pip install -U pip >/dev/null
say "→ installing Steward (voice extras included; skip with STEWARD_NO_VOICE=1)"
if [ "${STEWARD_NO_VOICE:-0}" = "1" ]; then
  .venv/bin/python -m pip install -e .
else
  .venv/bin/python -m pip install -e ".[voice]"
fi

say "→ linking \`steward\` into ~/.local/bin"
mkdir -p "$HOME/.local/bin"
ln -sf "$INSTALL_DIR/.venv/bin/steward" "$HOME/.local/bin/steward"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) say "  note: add ~/.local/bin to PATH to run \`steward\` from anywhere" ;;
esac

say ""
say "Steward installed. Starting guided setup…"
say "(needs Hermes Agent: https://hermes-agent.nousresearch.com/docs/getting-started/installation)"
say ""
# `curl … | bash` hands this script the pipe as stdin, so a plain `steward init`
# would read EOF and silently accept every default. When a terminal exists, use
# it; when there is none (CI, unattended), the defaults are the right answer.
if [ -r /dev/tty ]; then
  "$INSTALL_DIR/.venv/bin/steward" init < /dev/tty
else
  "$INSTALL_DIR/.venv/bin/steward" init
fi
