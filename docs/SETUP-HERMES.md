# Set up Hermes Agent

Hermes is the agent Steward runs inside: it owns the model loop, memory, skills,
tools and chat gateways. Steward does not fork it and does not patch it. If
Hermes is not working, Steward has nothing to attach to — so this guide ends with
a hard gate: **one clean chat before any tools.**

Official docs: <https://hermes-agent.nousresearch.com/docs/getting-started/installation>

---

## 1. Pick your platform

| Platform | Recommended install | Notes |
|---|---|---|
| Windows 11 22H2+ | Hermes Desktop installer, or PowerShell script | No admin rights needed |
| macOS 13+ | Hermes Desktop installer (`.dmg`) | Apple Silicon only; Intel Macs are not supported by Hermes |
| Linux | `install.sh` | Ubuntu/Debian/Fedora tested upstream |
| WSL2 | `install.sh` inside the distro | Best option for Windows users who want Linux tooling |
| Android (Termux) | upstream Termux guide | Not supported by Steward's desktop tools |
| Server / NAS | Docker image | Gateway mode only — no desktop control |

Steward's desktop tools (browser profiles, launching apps) need a **real desktop
session**. A headless server can run the daemon and the home tools; put Hermes on
the machine whose screen people actually use.

---

## 2. Install

### Windows / macOS — desktop installer (easiest)

1. Download the installer from <https://hermes-agent.nousresearch.com>.
2. Run it. It installs the desktop app and the `hermes` CLI.
3. Open a **new** terminal so `PATH` is refreshed, then:

```powershell
hermes --version
```

### Windows — CLI only

```powershell
iex (irm hermes-agent.nousresearch.com/install.ps1)
```

### Linux / macOS / WSL2 — one line

```bash
curl -fsSL hermes-agent.nousresearch.com/install.sh | bash
```

### Docker (server, gateway only)

```bash
docker run -d --name hermes --restart unless-stopped \
  -v ~/.hermes:/opt/data -p 8642:8642 \
  nousresearch/hermes-agent gateway run
```

Run `hermes setup` in the container first (`docker exec -it hermes hermes setup`)
or mount an already-configured `~/.hermes`.

### What the installer writes

| Path | Contents |
|---|---|
| `~/.hermes/` | your data: `config.yaml`, `.env`, `SOUL.md`, `memories/`, `skills/`, `sessions/`, `cron/`, `logs/` |
| `~/.hermes/hermes-agent/` | the source checkout (CLI install) |
| `~/.local/bin/hermes` | launcher (macOS/Linux); on Windows the installer adds its own directory to `PATH` |

Everything Steward does lives inside `~/.hermes/`, so a backup of that directory
plus `steward.yaml` and `var/steward.db` is a complete backup.

---

## 3. First run

```bash
hermes setup
```

The wizard asks for a provider and a key. Two shortcuts worth knowing:

* `hermes setup --portal` — one OAuth login to Nous Portal, which also switches
  on their hosted web-search / image / TTS / browser tools. Good default for a
  demo machine.
* `hermes model` — the provider wizard on its own. Use this when you already ran
  `setup` and only want to change the model. It is also the only place that can
  add a *new* provider; `/model` inside a session can only switch between
  providers you already configured.

**Local model?** Choose **Custom endpoint** (see
[SETUP-LLM.md](SETUP-LLM.md) for the exact answers).

---

## 4. Checkpoint — the gate

```bash
hermes chat
```

Ask something with no tools involved:

```
Explain in two sentences what you can do.
```

You want: a normal answer, no errors, no "context limit: 2048 tokens" warning.

Then quit (`/quit` or Ctrl-C twice) and confirm what got saved:

```bash
hermes config get model
```

Expected shape: a provider and a model name, e.g. `openrouter / anthropic/claude-sonnet-4.5`
or `custom / qwen3:8b`.

**Do not continue until this works.** Adding MCP servers to an agent whose model
is broken produces three unrelated-looking errors and wastes an hour.

---

## 5. Profiles: one per person

A profile is a separate Hermes home: its own `config.yaml`, `.env`, `SOUL.md`,
memory, sessions, skills, cron jobs and gateway state. Hermes recognises a
directory under `~/.hermes/profiles/` as a profile only if it contains one of
those identity files (`config.yaml`, `.env`, `SOUL.md`, `profile.yaml`,
`auth.json`, `state.db`).

```bash
hermes profile list          # * marks the active one
hermes profile show arjun    # path, model, gateway, skills, alias
```

**Do not create profiles by hand for Steward.** `steward init` creates one per
person, writes their `SOUL.md` and `.env`, and registers the MCP servers in each.
Creating them yourself first is harmless (Steward will reuse the directory) but
pointless.

Names must be valid directory names: lowercase letters, digits, `-`, `_`. Keep
them identical to `id:` in `steward.yaml`; changing an `id` later orphans that
person's memories.

Every profile gets a shell alias at `~/.local/bin/<name>`, so `arjun chat` runs a
chat *as that person's profile*:

```bash
arjun chat
arjun gateway status
```

On Windows the alias is a `.cmd`/`.exe` in the Hermes install directory; open a
new terminal after `steward init` so it is on `PATH`.

---

## 6. Messaging (optional)

A phone is the most convenient remote control, and it proves *which account* is
talking (not which person is in the room — Steward keeps those separate).

```bash
hermes gateway setup       # arrow-key wizard: pick Telegram, paste token + your user ID
hermes gateway status
hermes gateway install     # systemd/launchd/Task Scheduler service
```

Telegram, from scratch:

1. Message **@BotFather** → `/newbot` → copy the token.
2. Message **@userinfobot** → copy your numeric ID (not your @username).
3. `hermes gateway setup` → Telegram → paste both.
4. `hermes gateway run` to test, then `hermes gateway install`.

**Set the allowlist.** Without `TELEGRAM_ALLOWED_USERS` the bot answers anyone
who finds it, and this agent has tools. One bot token per profile: two profiles
cannot share one.

For a household, either give each person their own bot, or run one gateway with
`gateway.profile_routes` — see
[HERMES-INTEGRATION.md](HERMES-INTEGRATION.md#5-messaging-gateways-route-people-to-profiles).

---

## 7. Upgrades and removal

```bash
hermes update          # once per machine; syncs skills to every profile
hermes doctor          # if your build ships it
```

Profiles, `mcp_servers` and `.env` survive an upgrade. If an upgrade rewrites
`config.yaml`, re-run `steward init` to re-apply the MCP block (it merges, it does
not overwrite your model).

To remove Hermes: delete `~/.hermes/` and the launcher. Steward's own data is
separate (`steward.yaml`, `.env`, `var/steward.db`).

---

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `hermes: command not found` after install | `PATH` not refreshed | open a new terminal; on Windows re-run the installer or add its bin directory to `PATH` |
| `hermes chat` exits with an auth error | key missing or wrong provider | `hermes model`; check `~/.hermes/.env` |
| "Context limit: 2048 tokens" at startup | local server reports a small window | set `model.context_length: 64000` — see [SETUP-LLM.md](SETUP-LLM.md#7-the-context-length-trap) |
| Answers are cut off mid-sentence | output cap, not context | raise `model.max_tokens` or the server's default max tokens |
| `arjun chat` → "no such profile" | profile dir has no identity file | `steward init` (it writes `config.yaml` + `SOUL.md`) |
| Two profiles fight over one bot | one token per bot, always | create a second bot with BotFather, or use `profile_routes` |
| Windows: installer succeeded but `hermes` opens the wrong Python | two installs on `PATH` | `where hermes`, keep the one under the Hermes install directory |
| Docker: desktop/browser tools do nothing | no desktop session in the container | run Hermes on the desktop host for desktop work |
