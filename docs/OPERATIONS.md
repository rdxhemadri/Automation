# Operations

Everything here assumes `steward doctor` passes and `hermes chat` works. The
daemon and Hermes are two processes; both must survive a reboot for the install
to feel like a product.

Before relying on a feature, check [STATUS.md](STATUS.md) — it separates what is
working, what is partial, and what is not built.

---

## 1. Run as a service

### Windows — Task Scheduler

Run once, in an **Administrator** PowerShell (creates a task, does not need a
service account):

```powershell
$action  = New-ScheduledTaskAction -Execute "C:\steward\.venv\Scripts\steward.exe" `
           -Argument "run" -WorkingDirectory "C:\steward"
$trigger = New-ScheduledTaskTrigger -AtLogOn
$set     = New-ScheduledTaskSettingsSet -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
           -StartWhenAvailable
Register-ScheduledTask -TaskName "Steward" -Action $action -Trigger $trigger -Settings $set
```

Or with `schtasks`:

```
schtasks /create /tn Steward /tr "C:\steward\.venv\Scripts\steward.exe run" /sc onlogon /rl limited
```

Hermes gateway, if you use it: `hermes gateway install` registers its own task.

Check: `Get-ScheduledTask Steward | Get-ScheduledTaskInfo`; logs in
`Event Viewer → Task Scheduler`.

### Linux — systemd (user unit)

`~/.config/systemd/user/steward.service`:

```ini
[Unit]
Description=Steward identity daemon
After=network-online.target

[Service]
WorkingDirectory=%h/steward
EnvironmentFile=%h/steward/.env
ExecStart=%h/steward/.venv/bin/steward run
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now steward
systemctl --user status steward
journalctl --user -u steward -f
loginctl enable-linger "$USER"     # keep it running without a login session
```

Copy: [`examples/systemd/steward.service`](../examples/systemd/steward.service)

### macOS — launchd

`~/Library/LaunchAgents/com.steward.daemon.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.steward.daemon</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/you/steward/.venv/bin/steward</string>
    <string>run</string>
  </array>
  <key>WorkingDirectory</key><string>/Users/you/steward</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/Users/you/steward/var/steward.log</string>
  <key>StandardErrorPath</key><string>/Users/you/steward/var/steward.err.log</string>
</dict></plist>
```

```bash
launchctl load ~/Library/LaunchAgents/com.steward.daemon.plist
launchctl list | grep steward
```

### Docker — the daemon in a container (all platforms)

```bash
docker compose up -d                              # both containers; first start writes config, token, profiles
docker compose exec steward steward doctor
docker compose logs -f --tail 100 steward
docker logs -f --tail 100 steward-hermes          # the agent harness
```

`docker compose run --rm -it steward steward init` is the interactive version
of that first start, for changing the model or the hub by hand. Every command
below is unchanged: the volume is the installation. `docker compose up -d
steward` starts only the control plane.

Docker Desktop for Windows and macOS, plain Docker on Linux and Docker Desktop
inside WSL2 all use the same three commands; the image is the same one the
`docker` workflow builds and publishes. Set `STEWARD_UID=$(id -u)` and
`STEWARD_GID=$(id -g)` on Linux and WSL2 so the files in `var/` belong to you.

Everything the install owns is `var/` — `steward.yaml`, `.env`, `steward.db`
(with the audit log and voice prints) and `hermes/`. Back that one directory up
and nothing is left over on the host. For a clone-built image, upgrade with
`git pull && docker compose up -d --build`; for the published image,
`docker compose pull && docker compose up -d`. There is no migration step in 0.x.

The `steward` container runs the control plane and `steward-hermes` runs the
agent on the same volume. Neither can open your browser or launch a desktop app —
no GUI session inside a container. For desktop control, run Hermes on the
machine whose screen people use with `STEWARD_URL` pointing at this daemon
([HERMES-INTEGRATION.md](HERMES-INTEGRATION.md)); for a headless install, give
the `steward-hermes` container a chat gateway token.

Full guide, including the Windows/WSL2 specifics and a symptom table:
[SETUP-DOCKER.md](SETUP-DOCKER.md).

---

## 2. Health

```bash
curl -s http://127.0.0.1:8790/healthz
curl -s -H "Authorization: Bearer $STEWARD_TOKEN" http://127.0.0.1:8790/v1/identity
steward doctor
```

`/healthz` is deliberately unauthenticated (it returns no data); every `/v1/*`
route needs the bearer token and returns `401` without it. That is the check to
script in a monitor.

What to watch:

| Signal | Meaning |
|---|---|
| `doctor` → `daemon` FAIL | process down, wrong port, or token mismatch |
| `doctor` → `model endpoint` FAIL | local server stopped (Ollama/LM Studio) |
| `doctor` → `mcp wired` FAIL | Hermes config was rewritten (upgrade) → `steward init` |
| actions returning "cannot reach Steward" | same as daemon down, from the agent's side |

Resource footprint: the daemon is a FastAPI process with SQLite, typically well
under 150 MB. Voice adds ~600 MB when the speaker model is loaded; it is lazy, so
a text-only install never pays it.

### Measured capacity

Numbers from the load test in [LAB.md](LAB.md) (`scripts/stress.py`), on a
16-core machine, 24 concurrent clients, a mixed read/write workload:

| Machine | Load | Throughput | p50 / p95 / p99 | Errors |
|---|---|---|---|---|
| 16-core laptop | 1,600 requests, 16 clients | 257 req/s | 51 / 87 / 107 ms | 0 |
| GitHub `ubuntu-24.04`, 4 vCPU | 2,400 requests, 24 clients (the CI gate) | 186–218 req/s | 91–110 / 215–248 / 272–344 ms | 0 |

The second row is the number that matters for a client: four shared vCPUs, a
real Home Assistant and a real model server on the same box, and p95 still has
~2× headroom against the 400 ms gate.

A household generates a few requests a minute. The daemon is not the bottleneck
at any realistic size; if p95 climbs, look for a second process holding the
SQLite write lock rather than adding hardware.

Run it yourself before a site visit:

```bash
python scripts/stress.py --base-url http://127.0.0.1:8790 \
  --token "$STEWARD_TOKEN" --concurrency 24 --requests 2400
```

---

## 3. Backup and restore

Back up four things, in this order:

| What | Where | Contains |
|---|---|---|
| `var/steward.db` | project | signals, decisions, audit, **voice embeddings** |
| `steward.yaml` | project | people, policy, scenes |
| `.env` | project | daemon token, HA token, model choice |
| `~/.hermes/` | home | profiles, `SOUL.md`, memories, sessions, keys, plugin |

```bash
# stop the daemon first so SQLite is idle
tar czf steward-backup-$(date +%F).tgz steward.yaml .env var/steward.db ~/.hermes
```

Restore: extract over a fresh install, `pip install -e .`, `steward init`
(re-wires the MCP block into the restored profiles), `steward run`.

The database is WAL mode; copying `steward.db` without `steward.db-wal` while the
daemon runs can lose the last few transactions. Stop the daemon, or use
`sqlite3 var/steward.db ".backup 'backup.db'"`.

---

## 4. Upgrades

```bash
# Steward
git pull
pip install -e .
steward init          # re-apply MCP blocks, keep the model
steward doctor

# Hermes (once per machine)
hermes update
```

Schema changes are additive (`CREATE TABLE IF NOT EXISTS`), so 0.x needs no
migration step. If a Hermes upgrade rewrites `config.yaml`, `steward init` merges
the MCP block back without touching the model.

After any upgrade, run the two checks that catch 90 % of breakage:

```bash
steward doctor
hermes chat  →  "who's here?"
```

---

## 5. Routine changes

**Rotate the daemon token**

```bash
# remove the line, then regenerate and re-sync every profile
sed -i '/^STEWARD_TOKEN=/d' .env      # Windows: edit .env by hand
steward init
# restart the daemon and any running Hermes session
```

**Change the model** — `steward llm --provider <name> --model <id>`, then
`steward doctor`. Running chats keep the old endpoint until restarted.

**Add a person** — edit `people:`, run `steward init`, restart the daemon. Their
profile, `SOUL.md` and browser data dir appear; nothing else changes.

**Remove a person** — delete their entry, run `steward init`, then delete
`~/.hermes/profiles/<id>` and `var/browser-profiles/<id>`. Their audit rows stay
(they are the record of what happened) — prune by date if policy requires it.

**Quiet hours** — `policy.quiet_hours` in `steward.yaml`; local time from
`site.timezone`. Outside them only safety-critical actions run.

---

## 6. Audit and privacy

```bash
sqlite3 var/steward.db "select at, person, action, risk, outcome from audit order by id desc limit 20;"
sqlite3 var/steward.db "select at, person, decision, confidence from decisions order by id desc limit 20;"
```

`server.audit_retention_days` (default 90) is the retention window, and the
daemon enforces it on every start: signals older than twice `identity.max_age_seconds`
are dropped, and decisions plus audit rows older than the window are deleted.
Nothing needs a cron job, and `steward run` reports the counts in the audit log.

To apply it immediately without waiting for a restart:

```bash
python -c "from steward import db; from steward.config import load_config; \
c=load_config(); print(db.enforce_retention(db.init_db('var/steward.db'), \
signal_max_age=c.identity.max_age_seconds, \
audit_retention_days=(c.raw.get('server') or {}).get('audit_retention_days', 90)))"
```

Biometric deletion: `DELETE FROM enrollments WHERE person_id = 'arjun';` — that
row is the only copy of the voice print. Raw audio is never stored.

There is no telemetry, no phone-home and no licence check in this build. Say that
plainly to clients; it is a selling point and it is true (see `docs/SECURITY.md`).
