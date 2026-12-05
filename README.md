<div align="center">

# Steward

### A home and small-office agent that knows who is asking.

Steward runs an AI agent on your own machine. It identifies the person in front of
it from voice, device presence, the OS session and habits, then lets that person's
own agent open *their* browser and accounts, control Home Assistant devices, and
launch desktop apps — with a hard-coded policy layer that refuses the dangerous
actions no matter what the model says.

[![CI](https://github.com/rdxhemadri/Automation/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/rdxhemadri/Automation/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-0f766e.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-0f766e.svg)](pyproject.toml)
[![Runs on Hermes](https://img.shields.io/badge/runs%20on-Hermes%20Agent-0f766e.svg)](https://hermes-agent.nousresearch.com)

[Quickstart](docs/QUICKSTART.md) · [Platform guide](docs/PLATFORMS.md) · [What actually works](docs/STATUS.md) · [All docs](docs/README.md)

</div>

---

## What this project is

Steward is a small control plane you install next to
[Hermes Agent](https://hermes-agent.nousresearch.com). Hermes is the agent: the
model loop, memory, skills, tools and chat gateways. Steward adds the part Hermes
does not have:

* **Identity** — a separate service decides *who is here* from evidence, with a
  confidence score and an explanation for every decision.
* **Policy** — allow, ask, or deny is decided in Python, before any side effect.
  Unlocking a door, disarming an alarm, moving money, sending messages as
  someone else, or running a shell command is refused even if the model asks
  with `confirmed=true`.
* **Isolation** — one Hermes profile and one browser data directory per person,
  so memories, sessions and signed-in accounts do not leak between people.
* **Audit** — every attempt, including refusals, is recorded with a reason.

If you only want a chatbot, you do not need Steward. If you want an agent that
acts on a house, a desktop and real accounts, Steward is the safety and identity
layer around it.

## How it works

```
person speaks / phone joins Wi-Fi / OS session
        ↓
Steward identity service  →  "confident: Arjun" + evidence
        ↓
Hermes profile for Arjun  →  model calls a tool
        ↓
Steward MCP servers       →  policy: allow / ask / deny
        ↓
Home Assistant · Arjun's browser profile · Arjun's apps
        ↓
audit row (allowed, refused, or failed)
```

One Steward daemon per site, listening on `127.0.0.1:8790`. It is the only
process that holds the Home Assistant token and writes biometric embeddings.
The agent talks to it through three MCP servers (`identity`, `home`, `desktop`).
The model can be local or cloud; `steward llm` switches every profile at once.

<div align="center">
  <img src="docs/assets/architecture.svg" alt="Architecture: identity signals fuse into one decision, policy decides allow, ask or deny, three MCP servers act, and one Hermes profile per person sits alongside" width="900">
  <br>
  <sub>Signals become one explainable decision; only the daemon performs a side effect.</sub>
</div>

The full design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); the identity
maths and its limits are in [docs/IDENTITY.md](docs/IDENTITY.md).

## What works on which system

<div align="center">
  <img src="docs/assets/platforms.svg" alt="Support matrix: the daemon and Home Assistant work everywhere; browser, app and microphone control need a real desktop" width="900">
  <br>
  <sub>The same matrix, with the caveats written out, is in <a href="docs/PLATFORMS.md">docs/PLATFORMS.md</a>.</sub>
</div>

Short version: **the control plane runs anywhere; desktop control needs a real
signed-in desktop session; a container has neither a screen nor a microphone.**

| What you want | Windows | macOS | Linux | Docker | VM / cloud |
|---|---|---|---|---|---|
| Steward daemon, identity, policy, audit | ✅ | ✅ | ✅ | ✅ | ✅ |
| Home Assistant devices and scenes | ✅ | ✅ | ✅ | ✅ | ✅ |
| Agent chat in a terminal | ✅ | ✅ | ✅ | ✅ (inside the agent container) | ✅ over SSH |
| Telegram / Discord / Slack gateway | ✅ | ✅ | ✅ | ✅ | ✅ |
| Open *your* signed-in Chrome profile | ✅ | ✅ | ✅ | ❌ no desktop session | ❌ headless |
| Launch and focus desktop apps | ✅ | ✅ | ✅ | ❌ | ❌ |
| Microphone capture (`steward listen`) | ✅ | ✅ | ✅ | ⚠️ not practical | ❌ no microphone |
| Voice enrolment and matching | ✅ | ✅ | ✅ | ✅ (from WAV files) | ✅ |
| Runs 24/7 as a service | Task Scheduler | launchd | systemd | `restart: unless-stopped` | systemd |

Windows desktop requires Windows 11 22H2+; macOS requires macOS 13+ on Apple
Silicon. The complete component-by-platform breakdown, including what each piece
does and where it must run, is in [docs/PLATFORMS.md](docs/PLATFORMS.md).

## What actually works (no marketing)

<div align="center">
  <img src="docs/assets/reality.svg" alt="Three columns: working features, partial features that need your machine, and features that are not built" width="900">
  <br>
  <sub>If it is not green here, do not promise it to a client. Details: <a href="docs/STATUS.md">docs/STATUS.md</a>.</sub>
</div>

This is the honest summary. The detailed, evidence-linked version is
[docs/STATUS.md](docs/STATUS.md).

| Status | Area |
|---|---|
| ✅ **Working and tested** | Identity fusion, policy and immutable denials, audit, SQLite store, the three MCP servers, the HTTP daemon, the CLI, per-person Hermes profiles and browser `--user-data-dir` isolation, Home Assistant REST control, the 90-second demo, Docker image and one-command install, voice enrolment/matching (with the `voice` extra), microphone gateway (with `listen` + a microphone), Home Assistant Assist bridge, signed sensor signals, replay, shadow mode, pilot report, cost ledger, privacy export/delete, local UI. |
| ⚠️ **Works, but needs your machine** | Desktop browser/app launch is real code, but it can only work on the machine with the signed-in desktop. Voice accuracy depends on the microphone and on enrolling in the actual room. Hermes must be installed by you; Steward generates its profiles and config but does not bundle Hermes. A cloud model sees person and device names. |
| 🧪 **Built, not battle-tested in the field** | Live Hermes integration (configs are generated and unit-tested; a real Hermes install is the customer's acceptance test), Windows/macOS desktop paths (covered by CI on real runners, not on your desktop), Home Assistant Assist inside a real HA instance, multi-person households beyond the demo. |
| ❌ **Not built** | A built-in face recogniser (the `face` signal kind exists so a sensor can post one; there is no matcher), BLE/Wi-Fi presence adapters (you POST device signals yourself), a Windows MSI/service installer, macOS notarised app, Postgres backend, SSO for the UI, Slack/Teams/Graph/calendar adapters, per-department approval flows, multi-tenant hosting. |

Steward identifies *people*, it does not authenticate them. Treat voice and
behaviour as personalisation, not as a password. Dangerous actions are refused
for everyone, which is why that distinction is acceptable here.

## Requirements

| Component | Needed for | Notes |
|---|---|---|
| Python 3.10+ | Steward on the host | 3.12 recommended; 3.10–3.13 supported |
| [Hermes Agent](https://hermes-agent.nousresearch.com) | the agent loop | installed separately; MIT |
| A model | reasoning | local (Ollama/LM Studio/vLLM) or cloud (one API key) |
| Home Assistant | lights, scenes, sensors | optional; identity and desktop work without it |
| Chrome or Edge | per-person browser profiles | one isolated profile per person |
| Docker 24+ | the one-command install | optional; Docker Desktop, Linux, or WSL2 |

## Install

<div align="center">
  <img src="docs/assets/install-paths.svg" alt="Decision diagram: a host install gives the full product including browser and microphone; a Docker install gives the headless control plane and agent" width="900">
  <br>
  <sub>Host install for desktop control; Docker for a headless control plane.</sub>
</div>

Two supported paths. Pick one; do not mix them on the same machine unless you
know why.

### A. Docker — the shortest path (Windows, macOS, Linux, WSL2)

Docker Desktop (or Docker Engine on Linux) is the only prerequisite.

```bash
curl -fsSL https://raw.githubusercontent.com/rdxhemadri/Automation/main/scripts/install_container.sh \
  | OPENAI_API_KEY=sk-… bash
```

That pulls the public image, creates one volume, starts Steward and the Hermes
agent, and lets the first start write `steward.yaml`, the token, one profile per
person, their skills and memory. With no key it defaults to a local Ollama on the
host (`ollama pull qwen3:8b` first). No registry login is needed.

```bash
curl -fsS http://127.0.0.1:8790/healthz          # {"ok":true}
docker exec steward steward doctor               # PASS/FAIL per link
docker exec -it steward-hermes /opt/hermes/.venv/bin/hermes chat
```

The UI is <http://127.0.0.1:8790/ui>. A container cannot open *your* browser or
launch desktop apps; for desktop control run Hermes on the machine whose screen
people use and point it at this daemon, or use a chat gateway.
Full guide: [docs/SETUP-DOCKER.md](docs/SETUP-DOCKER.md).

From a clone, `docker compose` builds locally and needs no registry at all:

```bash
git clone https://github.com/rdxhemadri/Automation.git && cd Automation
OPENAI_API_KEY=sk-… docker compose up -d
```

### B. Host install — needed for desktop control

Windows, macOS and Linux. This is the full product: browser profiles, app launch,
and the microphone.

```bash
git clone https://github.com/rdxhemadri/Automation.git
cd Automation
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # macOS / Linux
pip install -e ".[voice,listen]"  # optional extras; plain `pip install -e .` works too
```

1. Install Hermes and get one plain chat working:
   [docs/SETUP-HERMES.md](docs/SETUP-HERMES.md).
2. Choose a model (local or cloud): [docs/SETUP-LLM.md](docs/SETUP-LLM.md).
3. Optional hub: [docs/SETUP-HOME-ASSISTANT.md](docs/SETUP-HOME-ASSISTANT.md).
4. Describe your people and wire everything:

```bash
steward init
steward doctor
steward demo
```

5. Start the daemon in one terminal and talk to it in another:

```bash
steward run
hermes chat
```

The layered walkthrough, with a checkpoint after every step, is
[docs/QUICKSTART.md](docs/QUICKSTART.md). It takes about 30 minutes, most of it
downloads.

## First five minutes, no hardware, no key

```bash
steward demo          # identity + policy + four tool calls, entirely offline
steward doctor        # exactly which link is still missing
steward who --explain # current estimate with every contribution
```

`steward demo` simulates two identity signals, prints the fused decision and its
evidence, then refuses `home.lock.unlock` **even when called with
`confirmed=true`**. That refusal is the product in one line.

## Common commands

| You want to… | Command |
|---|---|
| see what is missing | `steward doctor` |
| run the identity daemon | `steward run` |
| open the local UI | `steward ui` |
| re-run the offline demo | `steward demo` |
| identify and explain | `steward who --explain` |
| prove the refusals | `steward redteam` |
| observe without acting | `steward shadow` |
| measure accuracy and cost | `steward pilot` |
| test a threshold offline | `steward replay --days 7 --set confident_floor=2.3` |
| repair drift after an upgrade | `steward apply` |
| switch the model everywhere | `steward llm --provider ollama --model qwen3:8b` |
| export or erase personal data | `steward privacy export <person>` · `steward privacy delete <person> --yes` |

## Documentation

Start with [docs/README.md](docs/README.md). The four documents worth reading
first:

| Doc | What it answers |
|---|---|
| [docs/PLATFORMS.md](docs/PLATFORMS.md) | what runs on Windows, macOS, Linux, Docker, a VM or the cloud |
| [docs/STATUS.md](docs/STATUS.md) | what is working, what is partial, what is not built, and how each claim is verified |
| [docs/QUICKSTART.md](docs/QUICKSTART.md) | the complete install, in order |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | components, data flow, and why each boundary exists |

The remaining guides are grouped in [docs/README.md](docs/README.md): setup
per layer, Docker, demo, operations, troubleshooting, security, identity,
Hermes integration, deployment, the free test lab, the roadmap and the
commercial notes.

## Project status

* **251 tests pass**, `ruff check src tests tools scripts` is clean, and the
  wheel contains the plugin, the MCP modules, the shipped skills and the example
  site.
* CI runs the tests on Python 3.10, 3.12 and 3.13, an offline `steward demo`,
  `steward doctor` against the example site, a wheel content check, a Docker
  build, and a fresh-clone walkthrough of the documented first run. The guides
  are tested too: every documented command parses and every relative link
  resolves.
* Separate weekly workflows run a real Home Assistant, a real Ollama, a real
  MQTT broker, real Chrome under Xvfb, Windows and macOS runners, a live
  microphone capture, a 25-minute soak test, and the published container.
* **What none of that proves:** your microphone, your room, your Zigbee stick,
  your signed-in browser profiles, or your live Hermes install. `steward doctor`
  on the target machine is the acceptance gate. See
  [docs/STATUS.md](docs/STATUS.md#6-what-is-not-verified) for the full list.

This is a 0.x product: configuration and MCP surfaces can still change between
minor versions. [CHANGELOG.md](CHANGELOG.md) records every change and the symptom
it fixed.

## License

MIT for Steward's own code — see [LICENSE](LICENSE). Hermes Agent is MIT. Model
weights carry their own licences (`speechbrain/spkrec-ecapa-voxceleb` is
Apache-2.0); check each one before reselling a bundle, as described in
[docs/COMMERCIAL.md](docs/COMMERCIAL.md).
