# Hermes integration

Steward does not fork Hermes. It attaches to it through three documented
surfaces: **profiles**, **MCP servers**, and a **native plugin**.

---

## 1. Install Hermes first

Full walkthrough, per platform: [SETUP-HERMES.md](SETUP-HERMES.md). The short
version:

```bash
# macOS / Linux / WSL2
curl -fsSL hermes-agent.nousresearch.com/install.sh | bash
# Windows (PowerShell)
iex (irm hermes-agent.nousresearch.com/install.ps1)
# then
hermes setup          # or: hermes setup --portal
hermes chat           # confirm a plain conversation works
```

Do not add tools until a plain chat works — that is Hermes' own advice and it
saves an hour of confused debugging. Model configuration (local and cloud) is in
[SETUP-LLM.md](SETUP-LLM.md); `steward init` writes the resulting `model:` block
into every profile, so you can also let it do that step.

---

## 2. One profile per person

`steward init` creates and writes:

```
~/.hermes/
├── config.yaml                 ← default profile gets the same MCP block
├── plugins/steward/            ← native plugin (tools + hooks)
└── profiles/
    ├── arjun/
    │   ├── config.yaml         ← model + mcp_servers + plugins.enabled
    │   ├── SOUL.md             ← identity + behaviour rules for Arjun
    │   └── .env                ← STEWARD_TOKEN, STEWARD_URL
    ├── priya/…
    └── guest/…
```

Because a profile *is* a separate `HERMES_HOME`, Arjun's memories, sessions,
skills and gateway state cannot leak into Priya's. That isolation is the whole
point: the agent does not "pretend" to be someone, it runs in that person's
home.

Creating a profile with the Hermes CLI also creates a command
(`arjun chat`, `arjun gateway start`). Steward uses the CLI when it is on PATH
and falls back to writing the directory directly, which Hermes accepts as a
profile because it contains `config.yaml`.

Verify:

```bash
hermes profile list
arjun chat
```

---

## 3. MCP servers

`steward init` merges this into every profile (and into `~/.hermes/config.yaml`):

```yaml
mcp_servers:
  steward-identity:
    command: C:\path\to\.venv\Scripts\python.exe
    args: ["-m", "steward.mcp.identity"]
    env:
      STEWARD_URL: "http://127.0.0.1:8790"
      STEWARD_TOKEN: "${STEWARD_TOKEN}"
    timeout: 90
    enabled: true
  steward-home:
    command: …                      # same interpreter
    args: ["-m", "steward.mcp.home"]
    env: { STEWARD_URL: "http://127.0.0.1:8790", STEWARD_TOKEN: "${STEWARD_TOKEN}" }
    timeout: 90
    enabled: true
    tools:
      exclude: [unlock, disarm]
  steward-desktop:
    command: …
    args: ["-m", "steward.mcp.desktop"]
    env: { STEWARD_URL: "http://127.0.0.1:8790", STEWARD_TOKEN: "${STEWARD_TOKEN}" }
    timeout: 90
    enabled: true
```

Notes that cost time if learned the hard way:

* **Use the Steward virtualenv's interpreter.** `python` on PATH may be a
  different environment without `steward` installed. `steward hermes-config`
  prints the resolved block if you need to paste it manually.
* **`env` is filtered.** Hermes only passes explicitly listed variables to
  stdio servers, so `${STEWARD_TOKEN}` must be listed and present in that
  profile's `.env`.
* **`tools.exclude` is a second lock.** Steward's daemon already hard-denies
  unlock/disarm; hiding the tool as well means the model never even sees it.
* After editing config in a running session: `/reload-mcp`.

Tool inventory:

| Server | Tools |
|---|---|
| `steward-identity` | `who_is_here`, `explain_identity`, `person_profile`, `confirm_person`, `enroll_voice`, `list_enrolled` |
| `steward-home` | `home_status`, `set_device`, `run_scene`, `who_is_home` |
| `steward-desktop` | `open_service_as`, `open_url_as`, `open_app`, `list_accounts`, `focus_window` |

### The same servers over HTTP (a container, or another machine)

A stdio entry needs a Steward interpreter where Hermes runs. The
`nousresearch/hermes-agent` container has none, so `python -m
steward.mcp.identity` cannot start there. The daemon serves the same three
servers over Streamable HTTP instead, and `steward init` writes *that* form when
`STEWARD_MCP_TRANSPORT=http` (the image and `docker-compose.yml` set it; a host
install leaves it unset and keeps stdio):

```yaml
mcp_servers:
  steward-identity:
    url: http://127.0.0.1:8790/mcp/identity/
    headers:
      Authorization: "Bearer ${STEWARD_TOKEN}"
    timeout: 90
    enabled: true
  steward-home:
    url: http://127.0.0.1:8790/mcp/home/
    headers: { Authorization: "Bearer ${STEWARD_TOKEN}" }
    tools: { exclude: [unlock, disarm] }
  steward-desktop:
    url: http://127.0.0.1:8790/mcp/desktop/
    headers: { Authorization: "Bearer ${STEWARD_TOKEN}" }
```

* `${STEWARD_TOKEN}` resolves from that profile's `.env`, the same file
  `steward init` already writes. The endpoint refuses a request without it
  (`401`) exactly as `/v1/*` does.
* `127.0.0.1` is right inside the `steward-hermes` container because it shares
  Steward's network namespace. From another machine, set
  `STEWARD_MCP_URL=http://<host>:<port>` before `steward init`.
* Switching between the two forms is one command: `steward apply` reports a
  profile that still has the other transport, and `steward init` (or `steward
  apply --apply`) rewrites the block. `steward doctor` says `3 servers over
  http` or `3 stdio servers`, so there is one line to check.
* A host-side check that needs no agent: `curl -s -o /dev/null -w '%{http_code}\n' \
  -X POST http://127.0.0.1:8790/mcp/identity/` must print `401`.

---

## 4. Native plugin

`~/.hermes/plugins/steward/` contains:

```
plugin.yaml    name/version/provides_tools/provides_hooks
__init__.py    register(ctx) + pre_tool_call / post_tool_call hooks
schemas.py     JSON schemas for the three tools
tools.py       stdlib-only HTTP calls to the daemon
```

`register(ctx)` does exactly:

```python
ctx.register_tool(name="steward_who", toolset="steward",
                  schema=schemas.STEWARD_WHO, handler=tools.steward_who)
ctx.register_tool(name="steward_act", …)
ctx.register_tool(name="steward_person", …)
ctx.register_hook("pre_tool_call", pre_tool_call)
ctx.register_hook("post_tool_call", post_tool_call)
```

The hooks matter because Hermes also has a native `terminal` tool that never
touches Steward. `pre_tool_call` vetoes a short list of catastrophic commands
(recursive delete of `/`, `mkfs`, `dd if=`, `diskpart`, drive format, `shutdown`,
`cipher /w`, download-piped-to-shell) and `post_tool_call` appends a compact line
to `~/.hermes/steward-plugin-audit.jsonl`.

**The hook is a seatbelt, not the guardrail.** Hermes hook blocking semantics can
change between releases; the authoritative enforcement lives in
`steward.policy` inside the daemon, which every Steward tool must traverse.
Never move a safety rule into a hook alone.

If the plugin does not appear, check:

```bash
hermes plugins list
hermes plugins enable steward
```

and confirm `plugins.enabled` contains `steward` in that profile's
`config.yaml` (Steward writes it).

---

## 5. Messaging gateways: route people to profiles

If the household or office talks to the agent through Telegram/Slack, use
Hermes' `profile_routes` so the same bot reaches the right agent per person:

```yaml
gateway:
  multiplex_profiles: true
  profile_routes:
    - name: arjun-telegram
      platform: telegram
      chat_id: "15551234567"
      profile: arjun
    - name: priya-telegram
      platform: telegram
      chat_id: "15559876543"
      profile: priya
```

`steward.hermes.profiles.print_profile_routes()` generates a stub:

```bash
python -c "from steward.hermes.profiles import *; from steward.config import load_config; print(print_profile_routes(load_config()))"
```

Caveat: one bot token per profile. Two profiles cannot share a Telegram token,
so either create one bot per person or use one multiplexing gateway with routes.

Gateway identity is **not** the same as room identity. A Telegram message proves
which account sent it; it does not prove who is in the kitchen. Steward treats
the gateway as an `explicit`-ish channel only when the route maps to that
person's private chat, and still requires room evidence for physical actions.

---

## 6. Useful Hermes features to pair with Steward

| Hermes feature | How to use it with Steward |
|---|---|
| Cron | "Every weekday 07:30, if Arjun is home, run the good_morning scene" |
| Subagents | Delegate "find the receipts" to a child agent; identity stays in the parent |
| Skills | One per routine ("movie night", "leaving the office") — reviewed by the customer |
| `identity_header` | Stamp `X-User-Id` on your own HTTP MCP servers from the profile |
| Docker backend | Run Hermes' shell tools in a container while Steward stays on the host |
| `hermes mcp-serve` | Expose Hermes itself as an MCP server to another client |

---

## 7. Upgrades

* Hermes upgrade: profiles and `mcp_servers` survive; re-run `steward init` to
  re-apply the MCP block if Hermes rewrites `config.yaml`.
* Steward upgrade: `pip install -U steward-agent`, then `steward doctor`; the
  SQLite schema is additive (`CREATE TABLE IF NOT EXISTS`) so no migration step
  is needed for 0.x.
* Model change: `steward llm --provider <name> --model <id>` moves every profile
  at once; `hermes model` inside a single profile is the manual equivalent. The
  key is `model.default` (`model.model` is a legacy alias), and `steward init`
  will not overwrite an explicitly configured model unless you pass `--llm`.

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `MCP: … 0 tools, 3 failed` | wrong interpreter in `command` | `steward hermes-config`, use the venv python |
| `MCP: … 0 tools, 3 failed` in the container | profiles use stdio, but the Hermes image has no Steward | set `STEWARD_MCP_TRANSPORT=http` and re-run `steward init` (the one-command install does this for you) |
| `cannot reach Steward` on every call, from the container | Steward is not on `127.0.0.1` from there | use `network_mode: service:steward`, or `STEWARD_MCP_URL` |
| Tools exist but every call returns "cannot reach Steward" | daemon not running, or token mismatch | `steward run`; compare `.env` tokens |
| Plugin tools missing | plugin not enabled for that profile | `hermes plugins enable steward` |
| Agent ignores `who_is_here` | `SOUL.md` overwritten by a skill/import | re-run `steward init` |
| Wrong person identified | enrolment/threshold | `steward who --explain`, then re-enrol in situ |
