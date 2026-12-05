# Quickstart

The whole install, in the order that works, with a checkpoint after every step.
If a checkpoint fails, stop — later steps assume it passed.

<div align="center">
  <img src="assets/first-run.svg" alt="First run: demo, Hermes, model, optional hub, steward init, then chat, with a checkpoint after each step" width="100%">
</div>

**Time:** about 30 minutes on a host install, most of it downloads; about 10
minutes with Docker. **You need:** a machine you can install software on, and
either a GPU with 8 GB+ VRAM (local model) or a payment card (cloud model).

## 0. See it working first (no hardware, no key, 2 minutes)

Before installing anything else, prove the product runs:

```bash
git clone https://github.com/rdxhemadri/Automation.git && cd Automation
python -m venv .venv
. .venv/bin/activate                      # Windows: .venv\Scripts\activate
pip install -e .
steward demo
```

**Checkpoint:** it prints `arjun / confident`, three tool calls that succeed, and
`home.lock.unlock` **refused** even though the demo passes `confirmed=true`. This
uses a throwaway database; nothing in your house is touched.

Then choose one of the two install paths:

<div align="center">
  <img src="assets/install-paths.svg" alt="Host install for desktop control; Docker install for a headless control plane" width="100%">
</div>

---

## Path A — Docker (recommended if you have Docker Desktop)

A container has no desktop session, so this path gives you the identity daemon,
the home tools, the agent and chat gateways — not "open my Chrome". If you need
desktop control, use Path B.

```bash
curl -fsSL https://raw.githubusercontent.com/rdxhemadri/Automation/main/scripts/install_container.sh \
  | OPENAI_API_KEY=sk-… bash
```

No key? Use a local model: install Ollama on the host and run
`ollama pull qwen3:8b` first; the install defaults to it.

**Checkpoint:**

```bash
curl -fsS http://127.0.0.1:8790/healthz          # {"ok":true}
docker exec steward steward doctor               # PASS/FAIL per link
```

Then talk to it:

```bash
docker exec -it steward-hermes /opt/hermes/.venv/bin/hermes chat
```

The API is `127.0.0.1:8790`, the UI is `/ui`, the install directory is the
`steward-data` volume. Full guide, including the compose-from-a-clone variant and
every flag: [SETUP-DOCKER.md](SETUP-DOCKER.md).

---

## Path B — Host install (needed for desktop control)

This gives you the full product: your browser profiles, desktop apps and
microphone. Four steps, each with its own guide.

### 1. Hermes Agent

Install Hermes from <https://hermes-agent.nousresearch.com> — the desktop
installer on Windows/macOS, or:

```bash
# Linux / macOS / WSL2
curl -fsSL hermes-agent.nousresearch.com/install.sh | bash
# Windows CLI only (PowerShell)
iex (irm hermes-agent.nousresearch.com/install.ps1)
```

Then:

```bash
hermes --version
hermes setup
hermes chat
```

**Checkpoint:** `hermes chat` answers a plain question ("what is 2+2?"). A broken
model looks like broken tools later, so do not skip this. Details and platform
requirements: [SETUP-HERMES.md](SETUP-HERMES.md).

### 2. A model — local or cloud

Local (private, no per-token cost):

```bash
ollama pull qwen3:8b
ollama list
```

Give it a usable context window — Ollama defaults to 4k under 24 GB of VRAM,
which is too small for tool calls:

```bash
# save as steward-qwen3.Modelfile
FROM qwen3:8b
PARAMETER num_ctx 65536
```

```bash
ollama create steward-qwen3 -f steward-qwen3.Modelfile
```

Cloud: put one key in `~/.hermes/.env` (`%USERPROFILE%\.hermes\.env` on Windows):

| Provider | Line |
|---|---|
| OpenRouter | `OPENROUTER_API_KEY=...` |
| OpenAI | `OPENAI_API_KEY=...` |
| Anthropic | `ANTHROPIC_API_KEY=...` |
| Gemini (free tier) | `GEMINI_API_KEY=...` |

**Checkpoint:** `hermes chat` still answers, and its banner shows the model you
chose. Hardware tiers and the context-length trap:
[SETUP-LLM.md](SETUP-LLM.md).

### 3. Home Assistant (optional)

Skip it if you only want the identity and desktop half. To add lights and
scenes, install Home Assistant (HA OS in a VM is the simplest on Windows/macOS),
onboard at <http://localhost:8123>, then create a long-lived token under
**profile → Security**.

**Checkpoint:**

```bash
curl -H "Authorization: Bearer <TOKEN>" http://localhost:8123/api/states
```

returns a JSON array. Keep the token. Full guide, including fake demo entities
so you can demo without owning a smart plug:
[SETUP-HOME-ASSISTANT.md](SETUP-HOME-ASSISTANT.md).

### 4. Steward

```bash
git clone https://github.com/rdxhemadri/Automation.git
cd Automation
python -m venv .venv
.venv\Scripts\activate                    # Windows
# source .venv/bin/activate               # macOS / Linux
pip install -e ".[voice,listen]"          # optional extras
steward init
```

`steward init` asks for the model (key or endpoint) and, optionally, the Home
Assistant URL and token. It then writes `.env` with a generated token, one Hermes
profile per person, their `SOUL.md`, skills and memory, the MCP registrations and
the plugin. It merges; re-running it is safe.

**Checkpoint:**

```bash
steward doctor
```

`config`, `owner`, `hard denies`, `database`, `hermes`, `mcp wired` and each
profile must say `PASS`. `home assistant`, `browser`, `voice` and `daemon` may
fail at this point and only disable that feature.

### 5. Run it

Terminal 1:

```bash
steward run
```

Terminal 2:

```bash
hermes chat
```

Ask, in order:

```
who's here?
what can you do in this house?
open my youtube
unlock the front door
```

The last one must be refused, in plain language, with the reason. If it is not,
stop and read [SECURITY.md](SECURITY.md) — that refusal is the whole design.

Per person, once the daemon is running:

```bash
arjun chat
```

---

## Platform differences in one table

| | Windows | macOS | Linux | Docker |
|---|---|---|---|---|
| Python | 3.10–3.13, "Add to PATH" | 3.10–3.13 | 3.10–3.13 | not needed on the host |
| Hermes | Desktop or PowerShell script | Desktop or `install.sh` | `install.sh` | agent container |
| Browser profiles | ✅ | ✅ | ✅ with a desktop session | ❌ |
| App launch | ✅ | ✅ | ✅ with a desktop session | ❌ |
| Microphone | ✅ allow permission | ✅ allow permission | ✅ best tested | ❌ |
| Start at boot | Task Scheduler | launchd | systemd | `restart: unless-stopped` |

Windows requires Windows 11 22H2+; macOS requires 13+ on Apple Silicon. The
complete matrix, including VMs, cloud and WSL2, is [PLATFORMS.md](PLATFORMS.md).

## Where to go next

| Next | Doc |
|---|---|
| add people, browser profiles, voice enrolment | [SETUP-STEWARD.md](SETUP-STEWARD.md) |
| run the buyer demo | [DEMO.md](DEMO.md) |
| keep it running and back it up | [OPERATIONS.md](OPERATIONS.md) |
| go live safely: shadow week, then pilot week | [DEPLOYMENT.md](DEPLOYMENT.md) |
| something is red | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| know what is real before promising it | [STATUS.md](STATUS.md) |
