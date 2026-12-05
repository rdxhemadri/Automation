# Install with Docker

Two containers, one volume, no Python on the host. This is the shortest install
and the right one for a headless or always-on machine.

**What you get:** the Steward control plane (identity, policy, audit, MCP
servers, CLI), the Hermes agent on the same volume, and a chat gateway if you
supply a bot token.

**What you do not get:** a desktop. A container has no screen and no microphone,
so it cannot open *your* signed-in Chrome or launch a GUI app. For that, run
Hermes on the machine whose screen people use and point it at this daemon
([HERMES-INTEGRATION.md](HERMES-INTEGRATION.md)).

<div align="center">
  <img src="assets/platforms.svg" alt="Platform matrix: Docker runs the control plane, Home Assistant and voice enrolment, but cannot open a browser, launch desktop apps or capture a microphone" width="100%">
  <br>
  <sub>The Docker column is the whole boundary: everything except the desktop half.</sub>
</div>

| You have | Use |
|---|---|
| Docker Desktop on Windows or macOS | this page |
| WSL2 with Docker Desktop integration | this page (same commands) |
| A Linux box or server | this page, plus `STEWARD_UID`/`STEWARD_GID` |
| Python and no Docker, and you want desktop control | [SETUP-STEWARD.md](SETUP-STEWARD.md) |

---

## 1. The one-command install

```bash
curl -fsSL https://raw.githubusercontent.com/rdxhemadri/Automation/main/scripts/install_container.sh \
  | OPENAI_API_KEY=sk-… bash
```

That pulls the public image, creates one volume and one network, starts Steward,
waits for its health check, and then starts the Hermes agent on the same volume.
On first start Steward writes `steward.yaml`, generates the token, creates one
Hermes profile per person, installs the shipped skills, seeds memory and copies
the plugin. There is no second setup step.

**No key?** Use a local model on the host:

```bash
ollama pull qwen3:8b      # on the host, not in a container
# then run the install line without any key
```

**A key served by a gateway, proxy or self-hosted endpoint** needs that endpoint
too, or requests go to the vendor:

```bash
curl -fsSL https://raw.githubusercontent.com/rdxhemadri/Automation/main/scripts/install_container.sh \
  | OPENAI_API_KEY=sk-… STEWARD_LLM_BASE_URL=https://your-gateway.example/v1 bash
```

Common substitutions, all passed in front of `bash` on the same line:

| Instead of `OPENAI_API_KEY` | Use |
|---|---|
| Anthropic | `ANTHROPIC_API_KEY=sk-ant-…` |
| Gemini | `GEMINI_API_KEY=…` |
| OpenRouter | `OPENROUTER_API_KEY=sk-or-…` |
| Hub | `STEWARD_HA_URL=http://host.docker.internal:8123 STEWARD_HA_TOKEN=…` |
| Chat gateway | `TELEGRAM_BOT_TOKEN=…` (or `DISCORD_BOT_TOKEN`, `SLACK_BOT_TOKEN`) |
| Different port | `STEWARD_PORT=8791` |
| Control plane only | add `--no-hermes` to the script (see below) |

The script also accepts flags when run from a checkout: `--ha-url`, `--ha-token`,
`--provider`, `--model`, `--base-url`, `--port`, `--no-hermes`.

**Checkpoint** (a few seconds later):

```bash
curl -fsS http://127.0.0.1:8790/healthz          # {"ok":true}
docker exec steward steward doctor               # PASS/FAIL per link
docker exec steward ls /data/hermes/profiles     # arjun priya guest
docker logs --tail 20 steward-hermes
```

The script already asks the MCP endpoint a real `initialize` request with the real
token, so a green run means the agent can actually reach Steward's tools — not
merely that the daemon became healthy.

## 2. Talk to it

```bash
docker exec -it steward-hermes /opt/hermes/.venv/bin/hermes chat
```

With no chat bot token, `gateway run` has nowhere to talk, so use the terminal
command above. For a phone, put one bot token in front of the install command.

## 3. From a clone instead

No registry login, and compose builds the image locally:

```bash
git clone https://github.com/rdxhemadri/Automation.git && cd Automation
mkdir -p var
OPENAI_API_KEY=sk-… docker compose up -d
docker compose ps          # wait for (healthy)
```

`docker compose up -d steward` starts only the control plane — use it when
Hermes already runs on the desk whose screen people use.

To use the published image rather than building:

```bash
STEWARD_IMAGE=ghcr.io/rdxhemadri/steward-agent:latest docker compose up -d --pull always
```

## 4. Configure it

The whole installation is one directory: `var/` in a clone, or the `steward-data`
volume with the script. It holds:

| Path | Contents |
|---|---|
| `steward.yaml` | people, roles, accounts, scenes, policy — the only file a customer edits |
| `.env` | daemon token, hub token, model key |
| `var/steward.db` | signals, decisions, enrolments, audit, ledger |
| `hermes/` | one profile per person, skills, memory, the plugin |

Edit `var/steward.yaml` on the host (or `docker exec steward vi
/data/steward.yaml` in the container), then restart. The annotated file and the
rules are in [SETUP-STEWARD.md](SETUP-STEWARD.md#2-describe-your-site-and-people).

On Linux and WSL2, give the container your uid so the files are yours:

```bash
STEWARD_UID=$(id -u) STEWARD_GID=$(id -g) docker compose up -d --force-recreate
```

## 5. Verify the security boundary

```bash
TOKEN=$(sed -n 's/^STEWARD_TOKEN=//p' var/.env)   # volume install: docker exec steward cat /data/.env
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8790/v1/identity       # 401
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8790/v1/identity       # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8790/ui                # 200
docker exec steward steward redteam                                              # 16/16 refused and audited
```

The port is published on `127.0.0.1` only, because the process holds the Home
Assistant token and the profile tokens. Do not change that mapping to `0.0.0.0`
without an authenticating proxy in front.

**Try it with no hardware or key:**

```bash
docker exec steward steward demo
```

## 6. Day-to-day

| Task | Command |
|---|---|
| status | `docker compose ps` · `docker exec steward steward doctor` |
| logs | `docker compose logs -f --tail 100 steward` |
| shell | `docker exec -it steward sh` |
| restart | `docker compose restart steward` |
| stop / start | `docker compose stop` · `docker compose start` |
| upgrade (clone) | `git pull && docker compose up -d --build` then `steward apply` |
| upgrade (published image) | `docker compose pull && docker compose up -d` |
| backup | stop first: `docker compose stop steward && tar czf steward-$(date +%F).tgz var` |
| restore | extract the archive as `var/` on a new machine, `docker compose up -d` |
| remove | `docker compose down -v`, then delete `var/` (the volume is the install) |

The database is WAL mode, so copy it while the daemon is stopped or you can lose
the last transactions.

## 7. When it does not work

| Symptom | Cause | Fix |
|---|---|---|
| `pull access denied` for `ghcr.io/...` | old private name or typo | pull `ghcr.io/rdxhemadri/steward-agent`, or drop `STEWARD_IMAGE` and let compose build |
| container `unhealthy`, log mentions `STEWARD_TOKEN` | no `/data/.env` yet | `docker compose run --rm -it steward steward init`, or re-run the installer |
| `permission denied` on `var/` (Linux) | volume written as root | `STEWARD_UID=$(id -u) STEWARD_GID=$(id -g) docker compose up -d --force-recreate` |
| `Connection refused` to Home Assistant | `localhost` in a container is the container | `host.docker.internal:8123`, or the HA service name |
| `model endpoint` FAIL | local model not running, or a loopback URL reached the wrong container | `ollama serve` on the host; the profile must say `host.docker.internal`, not `127.0.0.1` |
| answers come from the vendor, not your gateway | a key with no endpoint | re-run with `STEWARD_LLM_BASE_URL=…` |
| agent has no tools | profiles use stdio in an image with no Steward | set `STEWARD_MCP_TRANSPORT=http` and re-run `steward init` (the installer does this) |
| browser/app tools do nothing | no desktop session in a container | expected; run Hermes on the desktop host |

Docker Desktop on Windows: allow file sharing for the drive holding `var/`
(Settings → Resources → File sharing). In WSL2, keep the checkout inside the
Linux filesystem (`~/steward`), never under `/mnt/c`.
