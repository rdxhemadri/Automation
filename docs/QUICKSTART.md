# Quickstart

The whole install on one page, in the order that works. Each step links to a
deeper guide if something does not behave.

**Time:** 30 minutes, most of it downloads. **Prerequisites:** a computer you
can install software on, and either a GPU with 8 GB+ VRAM (local model) or a
payment card (cloud model).

> **In a hurry, or no Python on the host?** The Docker path is one command once
> the image is pulled ([SETUP-DOCKER.md](SETUP-DOCKER.md) §0): run it with a
> volume and one model key, and the container writes its own config, token,
> profiles, skills and memory on first start. Steps 1–2 below are still the
> place to learn what a working model looks like.

> Rule for the whole page: **do not move to the next step until the checkpoint
> prints what it should.** Hermes with a broken model still starts, and then
> every later step fails in a confusing way.

---

## 1. Hermes Agent

Pick one:

**Windows / macOS (desktop app + CLI)**

Download and run the Hermes Desktop installer from
<https://hermes-agent.nousresearch.com>. It installs the CLI too.

**Windows (CLI only, PowerShell)**

```powershell
iex (irm hermes-agent.nousresearch.com/install.ps1)
```

**Linux / macOS / WSL2**

```bash
curl -fsSL hermes-agent.nousresearch.com/install.sh | bash
```

Then:

```bash
hermes --version
hermes setup          # first-run wizard: provider, key, terminal backend
hermes chat
```

**Checkpoint:** `hermes chat` answers a normal question ("what is 2+2?"). If it
does not, stop here — [SETUP-HERMES.md](SETUP-HERMES.md) covers the failure
modes, and no amount of MCP configuration will fix a model that cannot chat.

---

## 2. A model: local or cloud

### Local (private, free after setup)

```bash
# 1. install Ollama from https://ollama.com/download, then:
ollama pull qwen3:8b          # ~5.2 GB, tool-capable
ollama list                   # shows the exact model name to use
```

Give it a bigger context window — Ollama defaults to **4k** under 24 GB VRAM,
which is too small for tool calls:

```bash
# Windows: %USERPROFILE%\steward-qwen3.Modelfile
# macOS/Linux: ~/steward-qwen3.Modelfile
FROM qwen3:8b
PARAMETER num_ctx 65536
```

```bash
ollama create steward-qwen3 -f steward-qwen3.Modelfile
```

### Cloud

Get a key and put it in `~/.hermes/.env`:

| Provider | Key URL | Line to add |
|---|---|---|
| OpenRouter (many models, one key) | <https://openrouter.ai/keys> | `OPENROUTER_API_KEY=...` |
| OpenAI | <https://platform.openai.com/api-keys> | `OPENAI_API_KEY=...` |
| Anthropic | <https://console.anthropic.com/settings/keys> | `ANTHROPIC_API_KEY=...` |
| Google Gemini (free tier) | <https://aistudio.google.com/apikey> | `GEMINI_API_KEY=...` |

`steward init` will do this for you in step 4 if you prefer to paste it there.

**Checkpoint:** `hermes chat` still answers. If you configured a local endpoint,
`hermes chat` must answer *with the local model* — Hermes prints the model in its
banner. Details, hardware tiers and the context-length trap:
[SETUP-LLM.md](SETUP-LLM.md).

---

## 3. Home Assistant (optional today)

Skip it if you only want the desktop/account half. You can add it later without
reinstalling anything.

If you want lights and scenes now, the shortest reliable path is Home Assistant
OS in a VM, or the container:

```bash
docker run -d --name homeassistant --restart=unless-stopped \
  --privileged --network=host \
  -v ~/homeassistant/config:/config \
  -e TZ=Etc/UTC \
  ghcr.io/home-assistant/home-assistant:stable
```

Open <http://localhost:8123>, finish onboarding, then create a token:
**profile → Security → Long-lived access tokens → Create token**.

**Checkpoint:**

```bash
curl -H "Authorization: Bearer <TOKEN>" http://localhost:8123/api/states
```

returns a JSON array. Keep the token; step 4 asks for it.
Full guide, including fake demo entities so you can demo without owning a single
smart plug: [SETUP-HOME-ASSISTANT.md](SETUP-HOME-ASSISTANT.md).

---

## 4. Steward

Two ways to install this step. **Docker** is shorter and leaves no Python on the
host; the venv below is the way to change Steward itself.

**Option A — Docker (Windows, macOS, Linux, WSL2).** Docker Desktop running is
the only prerequisite, and this is one command:

```bash
curl -fsSL https://raw.githubusercontent.com/rdxhemadri/Automation/main/scripts/install_container.sh \
  | OPENAI_API_KEY=sk-… bash
docker exec steward steward doctor
```

It starts two containers on one volume: Steward and the Hermes agent. Steward
writes `steward.yaml`, the token, the Hermes profiles, their skills and memory
on first start; the Hermes container starts with all of it, and the profiles
reach Steward's tools over HTTP (`/mcp/<server>/`), which is the only form that
works in that image. A model key that is served by a gateway, proxy or
self-hosted endpoint needs its URL too — add
`STEWARD_LLM_BASE_URL=https://your-gateway/v1` in front of `bash` next to the
key; the install writes it into every profile. The script checks that endpoint with the real token before
it prints anything, so a green run means the agent has tools. The API is
`127.0.0.1:8790`, the UI is `/ui`, same as Option B. No key: `ollama pull
qwen3:8b` on the host. No clone and no registry login: the image is public.
Then talk to it — command 2:

```bash
docker exec -it steward-hermes /opt/hermes/.venv/bin/hermes chat
```

Full guide: [SETUP-DOCKER.md](SETUP-DOCKER.md).

**Option B — Python venv.**

```bash
git clone https://github.com/rdxhemadri/Automation.git
cd Automation

python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate        # macOS / Linux

pip install -e .
```

Now the guided setup:

```bash
steward init
```

It asks three things — which model, its key or endpoint, and (optionally) the
Home Assistant URL and token — then writes:

* `.env` with a generated `STEWARD_TOKEN`,
* one Hermes profile per person in `steward.yaml`
  (`config.yaml`, `SOUL.md`, `.env` with the model key and the Steward token),
* the three MCP server registrations in every profile **and** in the default
  profile, so a plain `hermes chat` also has the tools,
* the native plugin at `~/.hermes/plugins/steward/`.

Useful flags: `--llm ollama --model qwen3:8b`, `--ha-url`, `--ha-token`, `--yes`,
`--skip-hermes`.

**Checkpoint:**

```bash
steward doctor
```

Every line that matters should say `PASS`. `home assistant`, `browser binary`
and `daemon` are allowed to fail at this point; `config`, `model`, `mcp wired`
and `hard denies` are not.

---

## 5. First conversation

Terminal 1:

```bash
steward run                        # Docker: already running, `docker compose ps`
```

Terminal 2:

```bash
steward demo          # if you have not run it yet: no hardware needed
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
stop and read [SECURITY.md](SECURITY.md) — that is the one behaviour the whole
design exists to guarantee.

Then the per-person path:

```powershell
arjun chat      # Windows: the profile alias may be arjun.cmd / arjun.exe
```

---

## Where to go next

| Next | Doc |
|---|---|
| add people, browser profiles, voice enrolment | [SETUP-STEWARD.md](SETUP-STEWARD.md) |
| make it start at login and survive reboots | [OPERATIONS.md](OPERATIONS.md) |
| run the full buyer demo | [DEMO.md](DEMO.md) |
| anything is red | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
