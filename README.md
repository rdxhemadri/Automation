<div align="center">

# Steward

### Identity-aware automation for a home or a small office.

It works out *who* is asking — from voice, OS session, device presence and habit —
then runs that person's own agent profile, opens *their* browser and accounts, and
operates Home Assistant, desktop apps and services through LLM tool calls.

[![CI](https://github.com/rdxhemadri/Automation/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rdxhemadri/Automation/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-0f766e.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-0f766e.svg)](pyproject.toml)
[![Runs on Hermes](https://img.shields.io/badge/runs%20on-Hermes%20Agent-0f766e.svg)](https://hermes-agent.nousresearch.com)

[Quickstart](docs/QUICKSTART.md) · [Docs](docs/README.md) · [Demo](docs/DEMO.md) · [Security](docs/SECURITY.md) · [Why it is built this way](docs/ARCHITECTURE.md)

</div>

---

Steward is a product shell around the [Hermes agent
harness](https://github.com/NousResearch/hermes-agent). Hermes supplies the model
loop, memory, skills, MCP tool runtime and messaging gateways. Steward supplies
the part Hermes deliberately does not have: **per-person identity, per-person
isolation, and a policy layer that refuses the dangerous 2 %**.

A customer configures one file (`steward.yaml`), points it at a model and a hub,
and gets a working house or office agent. Nothing else is hand-wired.

## See it in 90 seconds

No GPU, no Home Assistant, no microphone, no API key, no configuration:

```bash
git clone https://github.com/rdxhemadri/Automation.git && cd Automation
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e .
steward demo
```

<img src="docs/assets/demo.svg" alt="steward demo output: identity fused as confident, three tool calls allowed, an unlock refused by policy" width="880">

It simulates two identity signals, prints the fused decision with the evidence that
produced it, then runs four tool calls against a fake hub — three succeed, and
`home.lock.unlock` is refused by the policy layer *even when the model asks for it
with `confirmed=true`*.

Then `steward doctor` tells you exactly which of the five links — model, Hermes,
hub, browser, daemon — is still missing, and [docs/QUICKSTART.md](docs/QUICKSTART.md)
closes them one at a time.

## How it fits together

<img src="docs/assets/architecture.svg" alt="Steward architecture: identity signals fuse into one decision, the policy engine decides, three MCP servers act, one Hermes profile per person" width="880">

| Layer | What it owns | Why it is separate |
|---|---|---|
| **Identity service** | signals → one explainable "who is here" verdict | a chat transcript is the wrong place for biometric evidence |
| **Policy engine** | allow / confirm / deny, in code | prompts are persuadable; a module is not |
| **Three MCP servers** | Home Assistant, browser profiles, accounts | the model gets tools, not credentials |
| **One Hermes profile per person** | memory, `SOUL.md`, sessions, gateway | real separation instead of "the model pretends to be Arjun" |

## What it can do

| Tool | Example request | Guardrail |
|---|---|---|
| `who_is_here` | "who's in the study?" | read-only |
| `person_profile` | "what does Arjun usually open?" | read-only |
| `home_status` | "is the kitchen light on?" | read-only |
| `set_device` | "dim the living room to 30 %" | low risk |
| `run_scene` | "movie time" | low risk |
| `open_url_as` | "open my YouTube" | needs confident identity |
| `open_service_as` | "open Priya's Spotify" | medium risk |
| `open_app` | "launch Figma" | app must be in that person's list |
| `list_accounts` | "which Google account is this?" | labels only, never tokens |
| `confirm_person` | "it's me" | explicit signal, still logged |

## What it refuses

Refused at *any* confidence: unlocking a door, disarming an alarm, disabling a
camera, moving money, sending a message as someone else, running a shell command.
That list is `IMMUTABLE_DENY` in
[`src/steward/policy/engine.py`](src/steward/policy/engine.py) — code, not a
prompt, not a config file the customer can empty.

<img src="docs/assets/risk-matrix.svg" alt="Risk matrix: every action Steward can perform, classified low to critical, with the hard-denied ones marked" width="880">

Every attempt — allowed, refused or failed — becomes an audit row with the reason.
The matrix above is generated from the same table the daemon enforces
(`python tools/make_figures.py`), so it cannot drift from the code.

## How identity actually works

Signals are fused with log-odds, decayed by age, normalised against the strongest
rival — and then a separate rule caps evidence that is not strong enough to justify
an account switch. Behaviour alone can rank people; it can never declare one.

<img src="docs/assets/fusion.svg" alt="Left: evidence decays by half every 90 seconds. Right: confidence rises with the margin over the runner-up; the confident zone starts at 1.5 log-odds" width="880">

Both curves are computed from [`src/steward/identity/fusion.py`](src/steward/identity/fusion.py)
with the shipped defaults (90 s half-life, confident floor 2.0, margin 1.5).
The full maths, signal weights and privacy notes are in [docs/IDENTITY.md](docs/IDENTITY.md).

## Requirements

| Component | Needed for | Notes |
|---|---|---|
| Python 3.10+ | Steward | 3.12 recommended |
| [Hermes Agent](https://hermes-agent.nousresearch.com/docs/getting-started/installation) | the agent loop | MIT, one-line installer |
| A model | reasoning | local **or** cloud — [docs/SETUP-LLM.md](docs/SETUP-LLM.md) |
| Home Assistant | devices | optional; demo and desktop tools work without it |
| Chrome or Edge | account switching | one isolated profile per person |
| Docker 24+ | the one-command install | optional; Docker Desktop, WSL2 or a Linux host |

## Install (30 minutes, once)

Two ways in. **With Docker** the whole install is one command and one volume:
it pulls the image, starts the control plane and the Hermes agent, and the first
start writes the config, the profiles, their skills and their memory. From a
clone, `docker compose up -d` does the same and builds the image from the
checkout, so it needs no registry account: [SETUP-DOCKER.md](docs/SETUP-DOCKER.md). It works the same on Docker Desktop for
Windows and macOS, on Linux and inside WSL2. The catch is the same one the design
already names: a container has no desktop session, so opening *your* signed-in
Chrome still needs Hermes on the machine whose screen people use.

**Without Docker**, five steps, each with its own guide and a checkpoint. Do them
in order; do not skip step 1's "one clean chat" check.

| # | Step | Guide | Verify with |
|---|---|---|---|
| 1 | Install Hermes and get one plain chat working | [SETUP-HERMES.md](docs/SETUP-HERMES.md) | `hermes chat` answers |
| 2 | Choose local or cloud model, wire the endpoint | [SETUP-LLM.md](docs/SETUP-LLM.md) | `hermes chat` answers *again* |
| 3 | Home Assistant + a long-lived token (optional) | [SETUP-HOME-ASSISTANT.md](docs/SETUP-HOME-ASSISTANT.md) | `curl` returns states |
| 4 | Install Steward, describe your people, enrol | [SETUP-STEWARD.md](docs/SETUP-STEWARD.md) | `steward doctor` passes |
| 5 | Run the full demo | [DEMO.md](docs/DEMO.md) | "open my YouTube" works |

### The Docker path: one command

That one line pulls the image, creates the volume and starts both containers:
Steward (identity, MCP servers, CLI) and the Hermes agent. On first start
Steward writes `steward.yaml`, the daemon token, one Hermes profile per person,
the shipped skills and memory context, and the plugin; the Hermes container then
starts on the same volume with all of it already in place. The profiles reach
Steward's tools over HTTP (the Hermes image has no Steward package, so a stdio
command cannot start there), and the script ends by asking that endpoint a real
MCP question — `steward doctor` prints `3 servers over http`. The second
command is the conversation: `docker exec -it steward-hermes /opt/hermes/.venv/bin/hermes chat`
(or a bot token, for a gateway).

```bash
curl -fsSL https://raw.githubusercontent.com/rdxhemadri/Automation/main/scripts/install_container.sh \
  | OPENAI_API_KEY=sk-… bash
curl -fsS http://127.0.0.1:8790/healthz     # {"ok":true}
docker exec steward steward doctor         # PASS/FAIL for each link
```

A key served by a gateway, proxy or self-hosted endpoint needs that endpoint on
the same line — `STEWARD_LLM_BASE_URL=https://your-gateway/v1` — or the requests
will go to the vendor. No key? Use a local model instead of the cloud one — same
command, no variable: `ollama pull qwen3:8b` on the host first. Add a hub by prefixing the line with
`STEWARD_HA_URL=http://host.docker.internal:8123 STEWARD_HA_TOKEN=…`; the hub is
optional, everything else works without it. `--no-hermes` (or
`STEWARD_HERMES=0`) starts the control plane alone. The UI is
<http://127.0.0.1:8790/ui>.

From a clone instead — no registry login, `docker compose` builds
`steward:local` on first use and starts both containers:

```bash
git clone https://github.com/rdxhemadri/Automation.git && cd Automation
OPENAI_API_KEY=sk-… docker compose up -d
```

The image is public and pulls without `docker login`;
`python scripts/check_registry.py` proves it by asking the registry
anonymously, the same way a client's Docker daemon does.

The whole customer-facing configuration is one file (`steward.yaml`) plus one
secret (`STEWARD_TOKEN`, generated for you). `steward init` writes the Hermes
profiles, `SOUL.md` per person, the MCP server registrations, the native plugin and
the per-profile `.env` files — idempotently, without overwriting keys it does not
own.

```bash
cp .env.example .env      # every variable Steward reads, documented
steward init              # guided: model, hub, profiles, MCP wiring
steward doctor            # the honest gate: PASS/FAIL per link
```

### Operating it (0.3)

| You want to… | Command |
|---|---|
| see who is here, and confirm "it's me" | `steward ui` |
| prove the refusals before a client sees it | `steward redteam` |
| try it for a week without executing anything | `steward shadow` |
| quote accuracy instead of describing it | `steward pilot` |
| tune a threshold against last week's traffic | `steward replay --days 7 --set confident_floor=2.3` |
| fix "it worked last month" | `steward apply` |
| see the month's model spend | `steward cost` |
| erase one person's biometrics | `steward privacy delete <person> --yes` |
| sign the signals your sensors send | `steward signal-key <source>` |
| watch a microphone without keeping audio | `steward listen` |
| talk to it from Home Assistant Assist | `steward assist` |

The full client walkthrough is [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Choose your model

| | Local | Cloud |
|---|---|---|
| Setup | install Ollama, pull one model | paste one API key |
| Cost | hardware + electricity | per token |
| Privacy | prompts never leave the machine | device and person names reach the provider |
| Quality | good at 8 GB, close at 24 GB | strongest |
| Offline | yes | no |

Switching later is one command, in either direction:

```bash
steward llm --provider ollama --model qwen3:8b
steward llm --provider openrouter --model anthropic/claude-sonnet-4.5
```

Hardware tiers, model picks per VRAM and the context-length trap are in
[docs/SETUP-LLM.md](docs/SETUP-LLM.md).

## Repository map

```
src/steward/
  models.py            Person / Signal / Estimate — the vocabulary
  config.py            steward.yaml loading and validation
  db.py                SQLite: signals, decisions, enrolments, usage, audit
  identity/
    fusion.py          log-odds fusion with recency decay and rival normalisation
    behaviour.py       usage + time-of-day priors, keystroke cadence similarity
    voice.py           optional ECAPA-TDNN embeddings (SpeechBrain)
    service.py         ingest → refit → decision, enrolment, snapshots
  policy/engine.py     risk table, hard denies, guests, quiet hours, confirmation
  adapters/            Home Assistant, browser profiles, OS session, app launcher
  actions.py           the only place a side effect happens
  mcp/                 three stdio MCP servers (identity, home, desktop)
  server.py            local HTTP API for the daemon (loopback + bearer token)
  cli.py               init / llm / demo / doctor / run / enroll / who / act / simulate
  hermes/
    models.py          provider table → the `model:` block Hermes reads
    profiles.py        per-person profile generator (config, SOUL, .env, plugin)
    plugin/            native Hermes plugin (tools + hooks)
docs/                  quickstart, per-layer setup guides, demo, operations, design
docs/assets/           the figures above, generated by tools/make_figures.py
examples/              copy-paste configs: Ollama, OpenRouter, HA compose, systemd
tests/                 fusion, policy, adapters, config, actions, server, hermes
```

## Status

Verified in this repository's test suite and by five CI workflows on real
hardware you do not own:

* **233 tests pass**; `ruff check src tests tools scripts` is clean; `python -m build --wheel`
  produces a wheel containing the plugin, the MCP modules and the example site.
* `python tools/smoke.py` passes all 17 checks: real daemon over HTTP (auth,
  ingest, a refusal, the audit trail) and all three MCP servers over stdio.
* A **fresh clone of the default branch** installs, runs `steward demo`, then
  `tools/onboard_check.py` walks the documented first run — `init`, `doctor`,
  daemon, 401, `/ui`, `redteam`, `pilot`, `apply --plan`, `shadow` — in that same
  job. A guide that drifts from the CLI fails it (`tests/test_docs.py` also
  checks every documented command, flag and relative link).
* `steward demo`, `steward simulate`, `steward act --dry-run` run with no network.
* The daemon answers `/healthz` and `/v1/identity`; `/v1/identity` returns 401
  without the bearer token, and applies the documented audit retention on start.
* All three MCP servers start over stdio and exit 0, and answer `tools/list`.
* `steward init` writes valid Hermes profiles, plugin and MCP blocks (asserted by
  `tests/test_hermes.py`).

On real hardware, in the cloud, free ([details](docs/LAB.md)):

* **Real stack** (`integration.yml`): a real Home Assistant (124 entities), a real
  Ollama, a real Mosquitto, real Chrome under Xvfb, a real MCP stdio handshake.
  2,400 requests at 314 req/s, p95 144 ms, zero failures.
* **Windows and macOS** (`platform.yml`): `quser` and PowerShell `AppActivate` on
  Windows Server 2025, `open -a` and the console login on macOS 26, two real
  Chrome profiles written to disk on both, and a real daemon on each filesystem.
* **Voice** (`voice.yml`): a live 16 kHz capture through PulseAudio, and real
  speaker separation with ECAPA — same voice 0.83 against different voice 0.60.
* **Radio path** (`integration.yml`): a real broker and Home Assistant's own MQTT
  integration, with a coordinator on zigbee2mqtt's exact topics; a light toggles
  end to end and the audit row names it.
* **Soak** (`soak.yml`): 25 minutes of steady load — 192,101 requests, 0 failed,
  worst p95 264 ms, 117–166 req/s throughout, RSS 72.8 → 70.3 MB, descriptors
  flat at 15 — while the database grew 4.6 → 21.3 MB.
* **Container** (`docker.yml`): the published image is built, then used the way
  [SETUP-DOCKER.md](docs/SETUP-DOCKER.md) says to use it — the one-command first
  start with only a model key (config, token, profiles, skills and memory all
  written by the container), the daemon healthy on the published port, `401`
  without the token, files in the volume owned by the calling user.

**Still needs the customer's own site:** a physical microphone in a real room, a
Zigbee/Z-Wave stick and its devices, browser profiles that are signed in, and a
live Hermes install. `steward doctor` on the target machine remains the honest
acceptance gate there. See [docs/RESEARCH.md](docs/RESEARCH.md) for what breaks in
the field, and [docs/MAINTAINING.md](docs/MAINTAINING.md) for how this repository
is kept honest.

## Documentation

Start at [docs/README.md](docs/README.md) — a one-screen index of every guide.

| Doc | What it answers |
|---|---|
| [QUICKSTART](docs/QUICKSTART.md) | the whole install on one page |
| [SETUP-HERMES](docs/SETUP-HERMES.md) | Hermes from zero, on Windows/macOS/Linux/Docker |
| [SETUP-LLM](docs/SETUP-LLM.md) | local and cloud models, hardware, context length |
| [SETUP-HOME-ASSISTANT](docs/SETUP-HOME-ASSISTANT.md) | a hub, a token, demo entities without hardware |
| [SETUP-STEWARD](docs/SETUP-STEWARD.md) | people, enrolment, daemon, service install |
| [SETUP-DOCKER](docs/SETUP-DOCKER.md) | the one-container install: Windows, macOS, Linux, WSL2 |
| [DEMO](docs/DEMO.md) | 90-second, 10-minute and "no hardware" demos |
| [OPERATIONS](docs/OPERATIONS.md) | keep it running, upgrade it, back it up |
| [TROUBLESHOOTING](docs/TROUBLESHOOTING.md) | symptom → cause → fix, by layer |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | components, data flow, why each boundary exists |
| [IDENTITY](docs/IDENTITY.md) | signal weights, fusion maths, thresholds, privacy |
| [HERMES-INTEGRATION](docs/HERMES-INTEGRATION.md) | exact `mcp_servers` YAML, profiles, plugin, hooks |
| [SECURITY](docs/SECURITY.md) | threat model, guardrails, data handling |
| [RESEARCH](docs/RESEARCH.md) | what exists today and what actually breaks |
| [COMMERCIAL](docs/COMMERCIAL.md) | packaging, pricing, licensing, white-label |
| [MAINTAINING](docs/MAINTAINING.md) | CI, releases, dependency updates, support policy |
| [LAB](docs/LAB.md) | test it on real hardware for free: Actions, Oracle VM, Colab |

## License

MIT for Steward's own code — see [LICENSE](LICENSE). Hermes Agent is MIT. Model
weights carry their own licences (`speechbrain/spkrec-ecapa-voxceleb` is
Apache-2.0); check each one before reselling a bundle, as described in
[docs/COMMERCIAL.md](docs/COMMERCIAL.md).
