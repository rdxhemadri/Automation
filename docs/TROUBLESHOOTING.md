# Troubleshooting

Fixes are ordered by layer, because that is the order failures actually stack:
a broken model looks like a broken tool, and a broken tool looks like a broken
daemon.

## Fast triage

```bash
steward doctor                 # one screen: model, hermes, mcp, hub, browser, daemon
hermes chat                    # does a plain conversation work at all?
curl -s http://127.0.0.1:8790/healthz
```

| `doctor` line | Layer | Jump to |
|---|---|---|
| `config loads` / `owner exists` / `hard denies present` | Steward config | [§4](#4-steward-configuration) |
| `database writable` | disk/permissions | [§4](#4-steward-configuration) |
| `hermes on PATH` / `hermes home` | Hermes install | [§1](#1-installation-and-python) |
| `hermes model` / `model endpoint` / `*_API_KEY set` | model | [§2](#2-hermes-and-the-model) |
| `mcp wired` | Hermes config | [§3](#3-mcp-and-the-plugin) |
| `home assistant` | hub | [§5](#5-home-assistant) |
| `browser binary` | desktop | [§6](#6-browser-and-apps) |
| `voice model` | optional extras | [§7](#7-voice-identification) |
| `daemon` | running process | [§4](#4-steward-configuration) |

---

## 1. Installation and Python

| Symptom | Cause | Fix |
|---|---|---|
| `steward: command not found` | venv not active | activate `.venv`, or call `.venv/Scripts/steward.exe` directly |
| `ModuleNotFoundError: steward` | installed into a different interpreter | `python -m pip install -e .` with the *same* python that runs `steward` |
| `python` opens the Microsoft Store | Windows app alias | install Python from python.org, or use `py -3.12` |
| `pip install -e ".[voice]"` fails on torch | no wheel for that platform/Python | use Python 3.10–3.12; install without `[voice]` first |
| `error: Microsoft Visual C++ 14.0 required` | building a source-only dependency | install "Build Tools for Visual Studio", or use a prebuilt wheel |
| `uv build` cannot find README | building from a partial checkout | build from the repo root |
| `python -m venv` says `ensurepip is not available` | Debian/Ubuntu ships venv separately | `apt install python3-venv` (or use the python.org build) |
| `steward: error: unrecognized arguments: --…` | this build is older than the guide you are reading | `steward --version`; `git pull` and reinstall, or match the docs to your version |
| `unauthorized: authentication required` pulling `ghcr.io/...` | the GHCR package is still private | do not pull: `docker compose up -d` builds `steward:local` from the checkout. Use `STEWARD_IMAGE` only after `scripts/publish_public.sh` |
| container restarts in a loop, log says `STEWARD_TOKEN` | no `/data/.env` yet | `docker compose run --rm -it steward steward init` |
| `docker compose` cannot find `var/` or the config | compose run outside the checkout | `cd` into the repo, or pass `-f /path/docker-compose.yml` |
| files in `var/` owned by root | bind mount, no uid mapping (Linux/WSL2 only) | `STEWARD_UID=$(id -u) STEWARD_GID=$(id -g) docker compose up -d --force-recreate` |
| `docker compose exec` says no such service | profile or wrong project | `docker compose ps`, `docker compose --profile hermes ps` |

---

## 2. Hermes and the model

| Symptom | Cause | Fix |
|---|---|---|
| `hermes: command not found` | `PATH` not refreshed | new terminal; on Windows re-run the installer |
| `hermes chat` → `401` / `invalid api key` | key missing, or in the wrong profile's `.env` | `hermes model`; each profile has its own `.env` |
| `404 model not found` | model id renamed | `hermes model` → pick from the live list |
| `connection refused` | local server not running | `ollama serve` / LM Studio "Start server" / `vllm serve` |
| "Context limit: 2048 tokens" | server serving a tiny window | `num_ctx` **and** `model.context_length: 64000` |
| Agent answers but never calls a tool | model is not tool-capable | use a model with Ollama's `tools` badge; `qwen3:8b` is the safe pick |
| Agent forgets the previous turn | context exhausted or truncated | raise context; shorter sessions; `hermes` compression settings |
| `doctor` → `model endpoint` unreachable | `base_url` missing `/v1` or wrong port | `http://127.0.0.1:11434/v1`, `…:1234/v1`, `…:8000/v1` |
| Tool calls arrive as plain text | server-side tool parser | set the model's tool parser in vLLM/llama.cpp; not a Steward bug |

Deep dive: [SETUP-LLM.md](SETUP-LLM.md).

Container installs: [SETUP-DOCKER.md](SETUP-DOCKER.md#when-it-does-not-work) has
the same table for image pulls, volumes, uid mapping and `host.docker.internal`
(inside a container, `localhost` is the container, not your Home Assistant).

---

## 3. MCP and the plugin

| Symptom | Cause | Fix |
|---|---|---|
| `doctor` → `mcp wired` FAIL | Hermes config rewritten by an upgrade | `steward init` (merges, does not clobber the model) |
| Hermes shows `0 tools, 3 failed` | wrong interpreter in `command` | `steward hermes-config`, use the venv python path |
| Tools exist, every call says "cannot reach Steward" | daemon down, or `STEWARD_TOKEN` differs | `steward run`; `steward init` re-syncs tokens |
| Plugin tools missing | plugin not enabled for that profile | `hermes plugins list` → `hermes plugins enable steward`; check `plugins.enabled` |
| Tools disappeared mid-session | config changed while Hermes ran | `/reload-mcp`, or restart the session |
| `MCP server timed out` | first run imports torch on a cold disk | raise `timeout` in `mcp_servers` to 120 |
| Agent ignores `who_is_here` | `SOUL.md` replaced by an import/skill | `steward init` rewrites it |

Manual check that a server is alive, without Hermes:

```bash
python -m steward.mcp.home      # should start, print nothing, exit 0 on Ctrl-C
```

---

## 4. Steward configuration

| Symptom | Cause | Fix |
|---|---|---|
| `no steward.yaml found` | wrong working directory | `cd` to the project, or pass `--config`, or set `STEWARD_CONFIG` |
| `STEWARD_TOKEN is not set` | `.env` missing/edited | `steward init` |
| `config loads` FAIL | YAML error or no owner | the message names the field; exactly one `role: owner` |
| `at least one person must have role: owner` | removed the owner | set it back |
| `database writable` FAIL | permissions, or a directory that does not exist | run from a writable project dir; `mkdir -p var` |
| `daemon` FAIL | not running | `steward run` (foreground) or install the service |
| `address already in use` | another daemon on 8790 | `steward run --port 8791`, then update `STEWARD_URL` in `.env` and every profile |
| Port 8790 reachable from another machine | bound to `0.0.0.0` | bind `127.0.0.1`; it holds the HA token |
| Clock skew: signals dropped | system time jumped >5 s forward | enable NTP |
| Wrong person identified | stale enrolment, wrong room | `steward who --explain`, then re-enrol in situ |
| "identity is not confident enough" | expected without a strong signal | say "it's me"; or speak a sentence; or enrol voice |

---

## 5. Home Assistant

| Symptom | Cause | Fix |
|---|---|---|
| `401` from HA | token revoked or pasted with whitespace | new long-lived token, no spaces/newlines |
| `Cannot connect to host` | wrong host from the Steward machine | LAN IP instead of `localhost` when they differ |
| `home assistant` FAIL but `curl` works | daemon started before `.env` was edited | restart the daemon |
| `unknown scene 'movie'` | scene missing from `steward.yaml` | add `scenes: {movie: scene.movie}` |
| Scene exists but does nothing | scene has no snapshot | recreate the scene after configuring devices |
| `home_status` is empty | entities disabled/hidden | **Settings → Entities** → enable |
| `homeassistant.local` does not resolve | mDNS | use the IP |
| Discovery broken in Docker Desktop | host networking unsupported | HA OS in a VM instead |

Deep dive: [SETUP-HOME-ASSISTANT.md](SETUP-HOME-ASSISTANT.md).

---

## 6. Browser and apps

| Symptom | Cause | Fix |
|---|---|---|
| `browser binary` FAIL | Chrome/Edge not in a standard path | install Chrome, or set the path in `steward.yaml` |
| Opens a signed-out window | that person's data dir has no session | sign in once by hand in that window; it persists |
| Opens *your* profile instead of the person's | `--profile-directory` on an already-running Chrome | Steward uses `--user-data-dir`; quit the other Chrome first if you see this |
| Two people see each other's session | browser launch used the default dir | `steward doctor`, then check `var/browser-profiles/<id>/` exists per person |
| `desktop.open_app` refuses | app not in `people[].apps` | add it to their list |
| App launches but is not focused | OS focus rules | use `focus_window`, or accept the launch |
| Nothing happens at all on Linux headless | no display | desktop tools need a real session |

---

## 7. Voice identification

| Symptom | Cause | Fix |
|---|---|---|
| `voice model` FAIL | extras not installed | `pip install -e ".[voice]"` |
| First enrolment hangs | downloading ~20 MB of weights | wait; then check the proxy |
| `soundfile` cannot read the file | wrong format/codec | convert to 16 kHz mono WAV |
| Everyone is identified as the same person | clips too short or too similar | 3–8 clips of 3–10 s, different sentences, in the room |
| Nobody is identified | threshold too high, far-field mismatch | `STEWARD_VOICE_THRESHOLD=0.65`, re-enrol where the mic is |
| Works in the study, not the kitchen | room acoustics | enrol per room, or rely on device presence there |

Read [IDENTITY.md](IDENTITY.md) before promising accuracy: voice here is
personalisation, not authentication.

---

## 8. Getting help

Collect these before opening an issue:

```bash
steward --version
python --version
steward doctor
hermes --version
hermes config get model
uname -a || ver
```

Then the relevant log: `~/.hermes/logs/errors.log` for the agent, the daemon's
terminal output or service journal for Steward. Redact `STEWARD_TOKEN`,
`HA_TOKEN` and any API key — every one of them is a live credential.
