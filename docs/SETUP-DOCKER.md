# Steward in Docker

Two containers, one volume, no Python on the host. This is the shortest install
and the one to recommend to anyone who already runs Docker Desktop: pull, start,
and the first run writes the config, the profiles, their skills and their memory.
The whole installation is disposable — delete the containers, keep the volume,
and nothing is left behind in `%APPDATA%`, `~/Library` or a half-used venv.

| You have | Use |
|---|---|
| Docker Desktop on Windows or macOS | this page, steps 1–5 |
| WSL2 with Docker Desktop integration | this page, steps 1–5 (same commands) |
| A Linux box or server | this page, steps 1–5, plus `STEWARD_UID`/`STEWARD_GID` |
| Python 3.10+ and no Docker | [SETUP-STEWARD.md](SETUP-STEWARD.md) |

**What the container can and cannot do.** It runs the identity daemon, the three
MCP servers and the CLI. It cannot open a browser on your desktop or launch a
GUI app — there is no desktop session inside a container. If you want Steward to
open *your* Chrome profile, run Hermes on the machine whose screen people use
and point it at this daemon ([HERMES-INTEGRATION.md](HERMES-INTEGRATION.md)), or
keep everything in containers and use a chat gateway instead of a desktop.

---

## 0. The shortest path (one command)

If you only read one section, read this one. This is the whole install — pull
the image, create the volume, start Steward, wait for it to set itself up, then
start the Hermes agent on the same volume:

```bash
curl -fsSL https://raw.githubusercontent.com/rdxhemadri/Automation/main/scripts/install_container.sh \
  | OPENAI_API_KEY=sk-… bash
```

A model is **a key and, for anything that is not the vendor's own endpoint, a
URL**. If your key is served by an OpenAI-compatible gateway, proxy or a
self-hosted endpoint, pass that endpoint on the same line — the install writes
it into every profile, and without it the requests go to the vendor:

```bash
curl -fsSL https://raw.githubusercontent.com/rdxhemadri/Automation/main/scripts/install_container.sh \
  | OPENAI_API_KEY=sk-… STEWARD_LLM_BASE_URL=https://your-gateway.example/v1 bash
```

`STEWARD_LLM_BASE_URL` (or `--base-url` if you run the script from a checkout)
is also what names a local server that is not on the default port; a plain
`OLLAMA_HOST` on the host is picked up too. `OPENAI_BASE_URL` works as well,
for tools that already set it.

**Command 1 is the install** (that line) and **command 2 is the conversation**:

```bash
docker exec -it steward-hermes /opt/hermes/.venv/bin/hermes chat
```

On first start Steward writes `steward.yaml`, generates the token, creates one
Hermes profile per person, installs the shipped skills, seeds each profile's
memory and copies the plugin. The Hermes container then starts on the same
volume, so it already has those profiles, skills, memory, plugin and the three
MCP servers — no second setup step and no second `steward init`.

**How the two halves are actually wired.** This is the part that is easy to get
wrong, so it is worth one paragraph:

* The agent container has **no Steward package** in it (it is the Hermes image),
  so a stdio MCP entry like `python -m steward.mcp.identity` cannot start there.
  The daemon therefore serves the same three servers over **Streamable HTTP** at
  `http://127.0.0.1:8790/mcp/identity/`, `/mcp/home/` and `/mcp/desktop/`, and
  every profile points at those URLs with the profile's `STEWARD_TOKEN` instead
  of at a command. That is what `STEWARD_MCP_TRANSPORT=http` (set in the image
  and in compose) switches, and `steward doctor` prints as `3 servers over http`.
* The agent container **shares Steward's network namespace**
  (`network_mode: service:steward`), so `127.0.0.1:8790` inside the agent is
  Steward, and the profiles' own loopback URLs need no edit.
* A model key in front of `bash` reaches the agent through its environment, and
  `steward init` also copies the provider's key into `.env` and every profile,
  so the agent keeps it if the container is recreated without `-e`. The
  endpoint travels the same way: `STEWARD_LLM_BASE_URL` is forwarded to every
  profile, and a loopback endpoint (`127.0.0.1:11434` is the container itself)
  is rewritten to `host.docker.internal`, which both containers resolve because
  the install adds `host.docker.internal:host-gateway` to each of them.
* With **no chat token** the agent runs but has nowhere to talk. Put
  `TELEGRAM_BOT_TOKEN=…` (or `DISCORD_BOT_TOKEN`, `SLACK_BOT_TOKEN`) in front of
  `bash`, or use the terminal: `docker exec -it steward-hermes … hermes chat`.

The script ends by asking the endpoint a real MCP question with the real token,
so "it installed" means "the agent can reach Steward's tools" — not merely that
the control plane became healthy.

The one substitution is the model, and the local option needs no key at all:

| Instead of `OPENAI_API_KEY=sk-…` | Use |
|---|---|
| Anthropic | `ANTHROPIC_API_KEY=sk-ant-…` |
| Gemini | `GEMINI_API_KEY=…` |
| OpenRouter | `OPENROUTER_API_KEY=sk-or-…` |
| a local model (Ollama on the host) | nothing: `ollama pull qwen3:8b` first, and the defaults find it |
| a key served by a gateway or proxy | `OPENAI_API_KEY=… STEWARD_LLM_BASE_URL=https://your-gateway/v1` |
| a local server on another host or port | `STEWARD_LLM_BASE_URL=http://192.168.1.20:11434/v1` (or `OLLAMA_HOST=…`) |
| a named provider or model | `STEWARD_LLM_PROVIDER=openrouter STEWARD_LLM_MODEL=anthropic/claude-sonnet-4.5` |
| Home Assistant | `STEWARD_HA_URL=http://host.docker.internal:8123 STEWARD_HA_TOKEN=…` |
| a chat platform for the agent | `TELEGRAM_BOT_TOKEN=…` (or `DISCORD_BOT_TOKEN`, `SLACK_BOT_TOKEN`) |

Put those in front of `bash` on the same line, together with the model key.

**Checkpoint** (a few seconds later):

```bash
curl -fsS http://127.0.0.1:8790/healthz          # {"ok":true}
docker exec steward steward doctor               # PASS/FAIL per link
docker exec steward ls /data/hermes/profiles     # arjun priya guest
docker exec steward ls /data/hermes/skills       # house devices who-is-here personal-accounts
docker exec steward cat /data/hermes/config.yaml # model: provider, default, base_url
docker logs --tail 20 steward-hermes
```

The script already checked all of this and printed a `PASS` line for each: the
profile count and model, the daemon token in every profile's `.env`, and a real
`initialize` request to `/mcp/identity/` with that token. After it, `steward
doctor` must print `[PASS] mcp wired  3 servers over http`; the `model endpoint`
line is the only one that may fail, and only while the local server or gateway is
down.

Two containers are now up: `steward` (identity daemon, MCP servers, CLI) and
`steward-hermes` (the agent harness). They share one volume, and that volume is
the whole installation — back it up and you have backed up Steward.

The example config ships with the demo household (`arjun`, `priya`, `guest`) so
the demo and the docs match. Rename them on the volume — that is the only file
a buyer edits:

```bash
docker exec steward sed -i 's/Rao Residence/Our House/' /data/steward.yaml
docker restart steward
```

**Without the script.** The same two containers come from a clone, where compose
builds the image locally and needs no registry account:

```bash
git clone https://github.com/rdxhemadri/Automation.git && cd Automation
OPENAI_API_KEY=sk-… docker compose up -d
```

`docker compose up -d steward` starts only the control plane — use it when
Hermes already runs on the desk whose screen people use
([HERMES-INTEGRATION.md](HERMES-INTEGRATION.md)). `--no-hermes` does the same
for the one-command script above.

Everything below is the same install written out step by step, for when
something does not behave or when you would rather build the image yourself.

---

## 1. Get the image

Clone the repository. `docker compose` builds `steward:local` from the checkout on
first use, so **no registry account and no `docker login` are needed**:

```bash
git clone https://github.com/rdxhemadri/Automation.git
cd Automation
```

To use the published image instead — it is public, so there is no `docker login`
and `python scripts/check_registry.py` proves an anonymous pull works:

```bash
STEWARD_IMAGE=ghcr.io/rdxhemadri/steward-agent:latest docker compose up -d --pull always
```

Building explicitly is also fine, and is what the `docker` workflow does on every
push:

```bash
docker build -t steward:local .
```

---

## 2. Create the volume directory

Everything Steward owns lives in one directory: the config, the SQLite database
with the audit log and voice prints, the Hermes profiles, and the daemon token.
Backing it up is one `tar`.

```bash
mkdir -p var
```

On **Linux and WSL2**, give the container your own uid so the files it writes are
yours to read and delete without `sudo`:

```bash
export STEWARD_UID=$(id -u)
export STEWARD_GID=$(id -g)
```

Docker Desktop on Windows and macOS does the mapping for you; skip that there.

---

## 3. First run: config and profiles

`docker compose up -d` already did this on first start: the entrypoint runs
`steward init --yes` when `/data/steward.yaml` is missing, so the daemon comes up
configured. Check the logs if you want to see the lines it wrote:

```bash
docker compose up -d
docker compose logs steward | head -30
docker compose ps          # (healthy)
```

To run it by hand instead — for example to answer the questions yourself, or to
change the model after the fact — it is one command, and `-it` is what lets it
ask:

```bash
docker compose run --rm -it steward steward init
```

Non-interactive (local Ollama defaults, Home Assistant added later):

```bash
docker compose run --rm steward steward init --yes
# or with your hub in one shot:
docker compose run --rm steward steward init --yes \
  --ha-url http://host.docker.internal:8123 --ha-token "$HA_TOKEN"
```

**Checkpoint — three files exist:**

```bash
ls var/steward.yaml var/.env var/hermes/profiles
```

Windows (PowerShell): `Get-ChildItem var` should show the same three.

Then edit `var/steward.yaml` — that is where people, scenes and quiet hours go
([SETUP-STEWARD.md](SETUP-STEWARD.md) §2 has the annotated file). Editing it on
the host is safe: the container only reads it.

`host.docker.internal` is the host from inside the container on Docker Desktop
and on Docker 20.10+ with `host-gateway`. If Home Assistant runs in a container
too, put both on one network and use the service name instead.

---

## 4. Start it

```bash
docker compose up -d
docker compose ps          # wait for (healthy)
docker compose logs -f steward
```

**Checkpoint:**

```bash
curl -s http://127.0.0.1:8790/healthz
# {"ok": true, ...}

docker compose exec steward steward doctor
```

`/healthz` needs no token and returns no data. Every `/v1/*` route needs the
bearer token from `var/.env` and answers `401` without it — that is the check to
put in a monitor:

```bash
TOKEN=$(sed -n 's/^STEWARD_TOKEN=//p' var/.env)
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8790/v1/identity
```

The port is published on `127.0.0.1` only. The process holds the Home Assistant
token and the per-person profile tokens; do not change that mapping to `0.0.0.0`
unless you have put an authenticating proxy in front of it.

---

## 5. Talk to it

**With Hermes on the host** (recommended for desktop control): install Hermes
normally ([QUICKSTART.md](QUICKSTART.md) step 1), then point its MCP block at the
container. `steward init` already wrote the profiles with `STEWARD_URL`, but the
default is `http://127.0.0.1:8790`, which is correct because the port is
published on loopback:

```bash
hermes chat
```

**With Hermes in a container as well** — the `hermes` service in
`docker-compose.yml`, which runs as `steward-hermes` on Steward's volume and
network namespace, so the loopback URLs in every profile are correct there too:

```bash
docker compose up -d
docker logs -f steward-hermes
docker exec -it steward-hermes /opt/hermes/.venv/bin/hermes chat
```

That container has no desktop either, so pair it with a gateway (Telegram,
Discord, Slack) by putting one bot token in a repo-root `.env`;
`docker compose up -d` passes it through. The daemon token is in
`var/hermes/.env`, written by `steward init`, and the model key is copied into
every profile's `.env` as well as passed through from the environment, so
recreating the container without `-e` does not remove it. A local model on the
host is reached through `host.docker.internal` (the installers add the host
entry); `OLLAMA_HOST` covers a server on another port or machine.

These profiles use the HTTP MCP endpoint (`STEWARD_MCP_TRANSPORT=http`), not a
stdio command, because the Hermes image has no Steward package. `steward doctor`
says `3 servers over http` when that is right.

**Try it without any hardware or key:**

```bash
docker compose run --rm steward steward demo
```

It fuses two fake identity signals, runs four tool calls against a fake hub, and
refuses `home.lock.unlock` even when the caller says `confirmed=true`.

---

## Day-to-day

| Task | Command |
|---|---|
| status | `docker compose ps` · `docker compose exec steward steward doctor` |
| logs | `docker compose logs -f --tail 100 steward` |
| open a shell | `docker compose exec steward sh` |
| run the stress test | `docker compose exec steward python /app/scripts/stress.py --help`* |
| restart | `docker compose restart steward` |
| stop / start | `docker compose stop` · `docker compose start` |
| update | `git pull && docker compose up -d --build` (published image: `docker compose pull && docker compose up -d`) |
| audit | `docker compose exec steward python -c "import sqlite3;c=sqlite3.connect('/data/var/steward.db');print(*c.execute('select at,person,action,outcome from audit order by id desc limit 20'),sep='\n')"` |

\* scripts are not in the image; run `scripts/stress.py` from a checkout against
the published port instead.

**Back up** — stop first so SQLite is idle, then copy the one directory:

```bash
docker compose stop steward
tar czf steward-backup-$(date +%F).tgz var
docker compose start steward
```

The database is WAL mode; copying `var/steward.db` while the daemon runs can lose
the last few transactions.

**Restore** on a new machine: install Docker, extract the archive as `var/`, run
`docker compose up -d`. The container's token, people and audit history come back
with it — nothing needs re-running.

**Uninstall**: `docker compose down -v` removes the container and the network;
`var/` stays until you delete it, which is the point.

---

## Upgrading

```bash
git pull && docker compose up -d --build
docker compose exec steward steward apply           # report drift
docker compose exec steward steward apply --apply   # repair the fixable part
docker compose exec steward steward doctor
```

Schema changes are additive, so no migration step exists in 0.x. After a Hermes
upgrade, `steward apply` replaces the old "re-run init and hope" step: it diffs
`steward.yaml` against the profiles on disk and repairs only what drifted.

---

## When it does not work

| Symptom | Cause | Fix |
|---|---|---|
| `pull access denied for ghcr.io/...` | an older private name (`.../steward`, not `.../steward-agent`) or a typo in `STEWARD_IMAGE` | pull `ghcr.io/rdxhemadri/steward-agent`, or drop `STEWARD_IMAGE` and let compose build locally |
| `no configuration file provided` | run outside the repo | `cd` into the checkout, or pass `-f` |
| `steward: no config found` on start | `init` was never run | step 3 |
| container `unhealthy` | token missing → the daemon refuses to start | `docker compose logs steward`; put `STEWARD_TOKEN` in `var/.env` |
| `permission denied` on `var/` (Linux) | volume owned by root | `STEWARD_UID=$(id -u) STEWARD_GID=$(id -g) docker compose up -d --force-recreate` |
| `Connection refused` to Home Assistant | `localhost` inside a container is the container | use `host.docker.internal` or the HA service name |
| Hermes says "cannot reach Steward" | Hermes on the host, container on another port | `STEWARD_URL` in the profile `.env` must match the published port |
| the model answers from the vendor, not your gateway | a key with no endpoint: `steward init` had no `STEWARD_LLM_BASE_URL` to write | `docker exec steward steward llm --provider openai --base-url https://your-gateway/v1` (or re-run `init` with `STEWARD_LLM_BASE_URL`) |
| `model endpoint` FAIL, chat cannot answer | local model not running, or a loopback URL reached the wrong container | `ollama serve` on the host; the profile must say `host.docker.internal`, not `127.0.0.1`, in `var/hermes/config.yaml` |
| `No API key found` inside `steward-hermes` | the container was recreated without the key, and the profile `.env` has none | `docker exec steward steward init --yes` with the key in the environment copies it into every profile |
| empty `var/hermes/profiles` | `init --yes` with no people? | add `people:` to `var/steward.yaml`, re-run `init` |

Docker Desktop on Windows: file sharing for the drive holding `var/` must be
allowed (Settings → Resources → File sharing). In WSL2, keep the checkout inside
the Linux filesystem (`~/steward`), not under `/mnt/c`, or SQLite and the volume
will be slow.
