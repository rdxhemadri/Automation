# Steward

**An identity-aware automation agent for a home or a small office.** It works out
*who* is asking — from voice, device presence, the OS session and their habits —
then runs that person's own agent profile, opens *their* browser/YouTube/Gmail
profile, and operates Home Assistant, desktop apps and accounts through LLM tool
calls.

Steward is a small product shell around the [Hermes agent
harness](https://github.com/NousResearch/hermes-agent). Hermes supplies the model
loop, memory, skills, MCP tool runtime and messaging gateways. Steward supplies
the part Hermes deliberately does not have: **per-person identity, per-person
isolation, and a policy layer that refuses the dangerous 2 %**.

```
  voice / face ────────▶┌──────────────────────────────────────────────┐
  phone / watch BLE ───▶│  Identity Service  (FastAPI, SQLite, local)  │
  OS login session ────▶│  signals → log-odds fusion → "who is here?"  │
  app-usage history ───▶│  confidence + evidence + audit trail         │
                        └───────────────┬──────────────────────────────┘
                                        │ confident(person)
                        ┌───────────────▼──────────────────────────────┐
                        │  Policy engine  (deny-by-default, hard denies)│
                        └───────────────┬──────────────────────────────┘
             ┌──────────────────────────┼───────────────────────────────┐
             ▼                          ▼                               ▼
   ┌──────────────────┐      ┌────────────────────┐        ┌──────────────────┐
   │ MCP: steward.home│      │ MCP: steward.desktop│       │ MCP: steward.id  │
   │ Home Assistant   │      │ Chrome/Edge profile │       │ who / confirm /  │
   │ scenes, devices  │      │ apps, accounts      │       │ enrol            │
   └────────┬─────────┘      └─────────┬──────────┘        └────────┬─────────┘
            └──────────────┬───────────┴────────────────────────────┘
                           ▼
              ┌───────────────────────────────┐
              │  Hermes agent (one profile    │
              │  per person: SOUL.md, memory, │
              │  skills, toolsets, gateway)   │
              └───────────────┬───────────────┘
                              ▼
                    model: local (Ollama / LM Studio /
                    llama.cpp / vLLM) or cloud (OpenAI /
                    Claude / Gemini / OpenRouter / Nous)
```

## See it in 90 seconds

No GPU, no Home Assistant, no microphone, no API key:

```bash
git clone https://github.com/rdxhemadri/Automation.git && cd Automation
python -m venv .venv && .venv/Scripts/activate      # Windows
# source .venv/bin/activate                          # macOS / Linux
pip install -e .

steward demo
```

It simulates two identity signals, prints the fused decision with the evidence
that produced it, then runs four tool calls against a fake hub — three succeed,
and `home.lock.unlock` is refused by the policy layer even when the model asks
for it with `confirmed=true`.

Then `steward doctor` tells you exactly which of the five links (model, Hermes,
hub, browser, daemon) is still missing, and
[docs/QUICKSTART.md](docs/QUICKSTART.md) closes them one at a time.

## What it actually does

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
| `list_accounts` | "which Google account is this?" | returns labels, never tokens |
| `confirm_person` | "it's me" | explicit signal, still logged |

Refused at *any* confidence: unlocking a door, disarming an alarm, disabling a
camera, moving money, sending a message as someone else, running a shell
command. That list is `IMMUTABLE_DENY` in
[`src/steward/policy/engine.py`](src/steward/policy/engine.py) — code, not a
prompt, not a config file the customer can empty.

## Why this shape

* **Identity is a service, not a prompt.** A model cannot be trusted to remember
  who is talking, and a chat transcript is the wrong place for biometric
  evidence. Steward fuses signals *outside* the LLM and hands it one explainable
  verdict. Behaviour-only evidence is hard-capped so habit can never unlock an
  account.
* **One Hermes profile per person.** A Hermes profile is a separate
  `HERMES_HOME`: its own config, `.env`, `SOUL.md`, memory, sessions and gateway
  state. Mapping a person → profile gives real separation instead of "the model
  pretends to be Arjun".
* **The browser is the account.** YouTube, Gmail and Netflix have no "switch
  user" API worth trusting. One dedicated Chrome/Edge `--user-data-dir` per
  person means the right account is already signed in — no cookie scraping, no
  stored passwords.
* **Guardrails are code.** Prompts are persuadable; a policy module is not.

## Requirements

| Component | Needed for | Notes |
|---|---|---|
| Python 3.10+ | Steward | 3.12 recommended |
| [Hermes Agent](https://hermes-agent.nousresearch.com/docs/getting-started/installation) | the agent loop | MIT, one-line installer |
| A model | reasoning | local **or** cloud — [docs/SETUP-LLM.md](docs/SETUP-LLM.md) |
| Home Assistant | devices | optional; the demo and desktop tools work without it |
| Chrome or Edge | account switching | one isolated profile per person |

## Install (30 minutes, once)

Five steps, each with its own guide. Do them in order; do not skip step 1's
"one clean chat" check.

| # | Step | Guide | Verify with |
|---|---|---|---|
| 1 | Install Hermes and get one plain chat working | [SETUP-HERMES.md](docs/SETUP-HERMES.md) | `hermes chat` answers |
| 2 | Choose local or cloud model, wire the endpoint | [SETUP-LLM.md](docs/SETUP-LLM.md) | `hermes chat` answers *again* |
| 3 | Home Assistant + a long-lived token (optional) | [SETUP-HOME-ASSISTANT.md](docs/SETUP-HOME-ASSISTANT.md) | `curl` returns states |
| 4 | Install Steward, describe your people, enrol | [SETUP-STEWARD.md](docs/SETUP-STEWARD.md) | `steward doctor` passes |
| 5 | Run the full demo | [DEMO.md](docs/DEMO.md) | "open my YouTube" works |

The whole customer-facing configuration is one file (`steward.yaml`) plus one
secret (`STEWARD_TOKEN`, generated for you). `steward init` writes the Hermes
profiles, `SOUL.md` per person, the MCP server registrations, the native plugin
and the per-profile `.env` files — idempotently, without overwriting keys it
does not own.

## Choose your model

| | Local | Cloud |
|---|---|---|
| Setup | install Ollama, pull one model | paste one API key |
| Cost | hardware + electricity | per token |
| Privacy | prompts never leave the machine | device and person names reach the provider |
| Quality | good at 8 GB, close at 24 GB | strongest |
| Offline | yes | no |

`steward llm --provider ollama` and `steward llm --provider openrouter` switch
every profile in one command, so the choice is not a one-way door. Hardware
tiers, model picks per VRAM and context-length traps are in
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
examples/              copy-paste configs: Ollama, OpenRouter, HA compose, systemd
tests/                 fusion, policy, adapters, config, actions, server, hermes
```

## Status

Verified in this repository's test suite and manual runs:

* 96 tests pass; `ruff check src tests` is clean; `python -m build --wheel`
  produces a wheel that contains the plugin, MCP modules and the example site.
* `steward demo`, `steward simulate`, `steward act --dry-run` run with no
  network.
* The daemon answers `/healthz` and `/v1/identity`; `/v1/identity` returns 401
  without the bearer token.
* All three MCP servers start over stdio and exit 0.
* `steward init` writes valid Hermes profiles, plugin and MCP blocks (asserted by
  `tests/test_hermes.py`).

**Not verified here, because the hardware was not available:** a live Hermes
install, a real Home Assistant instance, the ~2 GB voice extras, and an actual
browser profile switch. Those paths are covered by unit tests against doubles
and by `steward doctor`, which is the honest gate to run on the target machine.
See [docs/RESEARCH.md](docs/RESEARCH.md) for what breaks in the field.

## Documentation

Start at [docs/README.md](docs/README.md) — a one-screen index of every guide.

| Doc | What it answers |
|---|---|
| [QUICKSTART](docs/QUICKSTART.md) | the whole install on one page |
| [SETUP-HERMES](docs/SETUP-HERMES.md) | Hermes from zero, on Windows/macOS/Linux/Docker |
| [SETUP-LLM](docs/SETUP-LLM.md) | local and cloud models, hardware, context length |
| [SETUP-HOME-ASSISTANT](docs/SETUP-HOME-ASSISTANT.md) | a hub, a token, demo entities without hardware |
| [SETUP-STEWARD](docs/SETUP-STEWARD.md) | people, enrolment, daemon, service install |
| [DEMO](docs/DEMO.md) | 90-second, 10-minute and "no hardware" demos |
| [OPERATIONS](docs/OPERATIONS.md) | keep it running, upgrade it, back it up |
| [TROUBLESHOOTING](docs/TROUBLESHOOTING.md) | symptom → cause → fix, by layer |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | components, data flow, why each boundary exists |
| [IDENTITY](docs/IDENTITY.md) | signal weights, fusion maths, thresholds, privacy |
| [SECURITY](docs/SECURITY.md) | threat model, guardrails, data handling |
| [RESEARCH](docs/RESEARCH.md) | what exists today and what actually breaks |
| [COMMERCIAL](docs/COMMERCIAL.md) | packaging, pricing, licensing, white-label |
| [MAINTAINING](docs/MAINTAINING.md) | CI, releases, dependency updates, support policy |

## License

MIT for Steward's own code — see [LICENSE](LICENSE). Hermes Agent is MIT. Model
weights carry their own licences (`speechbrain/spkrec-ecapa-voxceleb` is
Apache-2.0); check each one before reselling a bundle, as described in
[docs/COMMERCIAL.md](docs/COMMERCIAL.md).
