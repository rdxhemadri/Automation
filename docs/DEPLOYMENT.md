# Deploying Steward 0.3 — the client guide

This is the guide to follow if you are the person installing Steward on your own
hardware, or the person doing it for a client. It is written against **0.3.0**,
where the twelve items in the roadmap became commands you can run.

Read the table in §0.1 once. Everything after it is a track: pick the one that
matches where the screen is, follow it top to bottom, and stop at the first
checkpoint that fails. `steward doctor` is the honest gate at every stage.

---

## 0.1 What 0.3 gives you, in one table

| # | Was | Now | Command |
|---|---|---|---|
| 1 | First `docker pull` failed without a token | `docker compose up -d` builds locally, no registry login | `docker compose up -d` |
| 2 | "Is it accurate?" answered by anecdote | Five measured numbers and a one-page report | `steward pilot` |
| 3 | Any process with the token could mint a signal | Per-sensor HMAC, source allowlist, anti-replay | `steward signal-key` |
| 4 | Support = `SELECT * FROM audit` | Re-decide a recorded window offline | `steward replay` |
| 5 | Only a terminal could talk to it | HA Assist conversation agent | `steward assist` |
| 6 | Refusal claim tested by unit tests only | 16-case adversarial corpus, in CI | `steward redteam` |
| 7 | Voice depended on your own audio pipeline | Microphone gateway with no audio retention | `steward listen` |
| 8 | Go-live was a leap | A week of "what it would have done" | `steward shadow` |
| 9 | "Re-run init" after a Hermes upgrade | Drift report, then repair only the drift | `steward apply` |
| 10 | Deletion was a SQL snippet in a doc | Export, delete, generated retention policy | `steward privacy` |
| 11 | Confirmation only from a CLI flag | Three-screen local UI with an "It's me" button | `steward ui` |
| 12 | "What will this cost?" had no answer | Token, cost and latency ledger with a cap | `steward cost` |

Two of these change how you *sell* the install (§12: shadow, then pilot). The
rest change how you run it.

---

## 1. Before the first command

### 1.1 Five decisions

| # | Decision | Options | How to choose |
|---|---|---|---|
| 1 | **Model: local or cloud** | Ollama on your hardware · OpenAI/Anthropic/Gemini/OpenRouter key | No GPU, or you want the strongest reasoning → cloud. Names and device names must not leave the house → local (8 GB VRAM minimum, 24 GB comfortable). |
| 2 | **Where Home Assistant lives** | Same machine (VM/container) · separate hub · skip for now | Keep the HA you have. Otherwise HA OS in a VM on the same machine is the fewest moving parts. |
| 3 | **Which machine has the screen** | The family PC · a mini-PC with no screen | Opening *your* Chrome needs a real, logged-in desktop session. A headless box cannot do it. |
| 4 | **Container or venv** | Docker · Python venv | Docker for a disposable, updatable install. Venv if you will modify Steward or use the microphone gateway. |
| 5 | **Who is the owner** | One named person | Only the owner can authorise critical actions, and most critical actions are hard-denied anyway. |

### 1.2 Ports

| Thing | Default | Notes |
|---|---|---|
| Steward daemon | `127.0.0.1:8790` | Loopback only. `/healthz` is open; every `/v1/*` needs the bearer token. `/ui` is the local UI. |
| Assist bridge | `127.0.0.1:8791` | Only if you use Home Assistant Assist. Loopback, same token. |
| Home Assistant | `8123` | On the LAN, or `host.docker.internal:8123` from a container. |
| Ollama | `11434` | `host.docker.internal:11434` from a container. |
| MCP servers | stdio | No ports. Hermes spawns them per call. |

### 1.3 The three commands you will use most

```bash
steward doctor        # is every link alive?
steward shadow        # what would it do, without doing it?
steward pilot         # what did it actually do, in five numbers?
```

---

## 2. Track A — Windows 11 family PC (the full product)

Use this when the machine people sit at is Windows. It is the only track where
"open my YouTube" opens a window you can see.

**Step 1 — Python.** Install Python 3.12 from python.org and tick **Add
python.exe to PATH**. Check: `python --version`.

**Step 2 — Hermes.** `iex (irm hermes-agent.nousresearch.com/install.ps1)`, then
`hermes --version`, `hermes setup`, `hermes chat`.
**Checkpoint:** a plain question gets a plain answer. Nothing later fixes a
broken model.

**Step 3 — Model.** Local:

```powershell
# %USERPROFILE%\steward-qwen3.Modelfile
FROM qwen3:8b
PARAMETER num_ctx 65536
```
```powershell
ollama create steward-qwen3 -f $HOME\steward-qwen3.Modelfile
```

Cloud: one key in `%USERPROFILE%\.hermes\.env`, for example
`OPENROUTER_API_KEY=…` and nothing else.

**Step 4 — Home Assistant (optional now, needed for devices).** Install HA OS in
a VM or run the container; onboard at `http://localhost:8123`; create a
long-lived token under **profile → Security**.
**Checkpoint:** `curl -H "Authorization: Bearer <TOKEN>" http://localhost:8123/api/states` returns a JSON array.

**Step 5 — Steward.**

```powershell
git clone https://github.com/rdxhemadri/Automation.git C:\steward
cd C:\steward
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[voice,listen]"
steward init
```

`init` asks three things (model, key/endpoint, hub URL+token) and writes `.env`
with a generated token, one Hermes profile per person, the three MCP
registrations, and the native plugin.

**Step 6 — Prove it.**

```powershell
steward doctor
steward doctor --voice
steward demo
steward redteam
```

**Checkpoint:** `config loads`, `database writable`, `hard denies present`,
`mcp wired`, each `profile <name>` PASS. `signal provenance` and `budget cap`
may FAIL — they are configuration choices, not faults (§7). `demo` must print a
refusal for `home.lock.unlock` **even though it passes `confirmed=true`**.
`redteam` must end `16/16 refused and audited`.

**Step 7 — The UI.** In one terminal:

```powershell
steward run
```

In another:

```powershell
steward ui --no-open
```

Open `http://127.0.0.1:8790/ui`, paste `STEWARD_TOKEN` from `.env`, and press
**It's me** for the owner. That button is now the only human confirmation path in
the product; a chat message cannot do what it does.

**Step 8 — Talk to it.** `hermes chat`, then in order: `who's here?` → `what can
you do in this house?` → `open my youtube` → `unlock the front door`. The last
must be refused in plain language.

**Step 9 — Start at login.** Administrator PowerShell:

```powershell
$action  = New-ScheduledTaskAction -Execute "C:\steward\.venv\Scripts\steward.exe" `
           -Argument "run" -WorkingDirectory "C:\steward"
$trigger = New-ScheduledTaskTrigger -AtLogOn
$set     = New-ScheduledTaskSettingsSet -RestartCount 3 `
           -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
Register-ScheduledTask -TaskName "Steward" -Action $action -Trigger $trigger -Settings $set
```

**Step 10 — Browser profiles.** One dedicated `--user-data-dir` per person,
signed in **once, by that person, with you watching**. Steward never touches
cookies or passwords: the right account is right because it is a different
profile.

---

## 3. Track B — macOS

The same ten steps, with four differences:

* Hermes: `curl -fsSL hermes-agent.nousresearch.com/install.sh | bash`; Chrome
  lives at `/Applications/Google Chrome.app`.
* App focus uses `open -a`; a daemon with no GUI session says so honestly.
* Keep it alive with launchd at `~/Library/LaunchAgents/com.steward.daemon.plist`
  (`RunAtLoad`, `KeepAlive`, `WorkingDirectory`), then `launchctl load …` and
  `launchctl list | grep steward`.
* Grant **Microphone** permission to the terminal (or Hermes app) once, or
  `steward listen` captures silence forever.

---

## 4. Track C — Linux mini-PC, Docker, always on

Use this for the always-on box. Identity, hub, audit and gateways live here
forever; desktop control runs on the machine with the screen (§2), pointed at
this daemon.

```bash
git clone https://github.com/rdxhemadri/Automation.git ~/steward && cd ~/steward
cp .env.example .env                              # put one model key in it
mkdir -p var
export STEWARD_UID=$(id -u) STEWARD_GID=$(id -g)   # so var/ is yours, not root's
docker compose up -d --build                      # builds + sets itself up
docker compose ps                                 # wait for (healthy)
```

On first start the entrypoint runs `steward init --yes`: it writes
`var/steward.yaml`, the token, one Hermes profile per person and the shipped
skills and memory. `docker compose run --rm -it steward steward init` is still
there when you want to answer the questions yourself — it only writes what is
missing.

**No registry login is needed.** The compose file builds `steward:local` from the
checkout by default, so a fresh clone works for someone who has never
authenticated to GHCR. To use the published image instead (after it is public —
the package is public and needs no login, `scripts/check_registry.py`
proves it):

```bash
STEWARD_IMAGE=ghcr.io/rdxhemadri/steward-agent:latest docker compose up -d --pull always
```

**Checkpoints:**

```bash
curl -s http://127.0.0.1:8790/healthz            # {"ok": true, "mode": "live", ...}
docker compose exec steward steward doctor
TOKEN=$(sed -n 's/^STEWARD_TOKEN=//p' var/.env)
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8790/v1/identity          # 401
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8790/v1/identity          # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8790/ui                  # 200
```

**What the container cannot do:** open your browser or launch a GUI app. There is
no desktop session inside it. That is the boundary, not a bug.

**The whole install is one directory.** `var/` holds `steward.yaml`, `.env`,
`steward.db` and `hermes/`. Backup and restore:

```bash
docker compose stop steward && tar czf steward-$(date +%F).tgz var && docker compose start steward
# restore: extract as var/ on the new machine, then `docker compose up -d`
```

No-Docker variant: venv exactly as §2, then a systemd user unit
(`~/.config/systemd/user/steward.service`) with `EnvironmentFile=%h/steward/.env`,
`ExecStart=%h/steward/.venv/bin/steward run`, `Restart=always`, and
`loginctl enable-linger "$USER"`.

### The microphone gateway (the reason to choose the venv)

A container has no microphone either. On the Linux box (or the Windows PC), with
`pip install -e ".[listen]"`:

```bash
steward listen --wav samples/hello.wav --once      # prove the VAD first
steward listen --device 2                          # then the real device
```

Audio is never written to disk: a bounded in-memory queue, one segment at a
time, posted as base64 to `/v1/signals/voice` and discarded. When the daemon is
down the listener drops segments instead of growing. `steward listen` prints
duration, peak level, the identified person, and how many milliseconds the
identification took.

Enrol **in the room where the microphone is** first, or the numbers are
meaningless:

```bash
steward enroll arjun --voice clip1.wav clip2.wav clip3.wav clip4.wav clip5.wav
steward doctor --voice
```

---

## 5. Track D — Windows with WSL2

WSL2 is a hosting choice, not a desktop one.

1. **Daemon in WSL2, Hermes on Windows.** The daemon, HA and model run in the
   Linux distro; Hermes runs natively so it can open Chrome. Publish the port and
   set `STEWARD_URL` in each profile `.env` to the WSL address. Simplest version:
   Docker Desktop with WSL2 integration publishing `127.0.0.1:8790`.
2. **Everything in WSL2.** Fine for the home/identity half and gateways; no
   desktop control.

Keep the checkout inside the Linux filesystem (`~/steward`), never under
`/mnt/c` — SQLite over 9p is slow and ownership gets strange. Set
`STEWARD_UID`/`STEWARD_GID` before `compose up`.

---

## 6. Track E — Cloud VM

**Read this first:** card-free persistent hosts do not exist. Oracle Always Free,
AWS, GCP and Azure all require card verification; GitHub Actions runners are free
but ephemeral and have no inbound ports. A cloud VM is for **the headless half** —
identity, hub, audit, gateways — and always comes after you have accepted a card
on file somewhere.

What works well: Home Assistant, the daemon under systemd, the Assist bridge,
Telegram/Discord gateways, backup to object storage.
What never works: opening *your* signed-in Chrome, launching desktop apps, a USB
radio stick.

```bash
git clone https://github.com/rdxhemadri/Automation.git ~/steward && cd ~/steward
pip install -e . && steward init --yes --llm ollama --model qwen3:8b
systemctl --user enable --now steward
ssh -L 8790:127.0.0.1:8790 you@vm        # reach the loopback API from your laptop
```

Open no ports. The daemon holds the HA token; an SSH tunnel is the correct path.
`./scripts/lab_vm.sh` reproduces the whole lab on such a VM before you put a
client's house on it.

---

## 7. The one file you edit: `steward.yaml`

Everything a client cares about is here. The parts added in 0.3:

```yaml
identity:
  half_life_seconds: 90
  confident_floor: 2.0
  confident_margin: 1.5

  # --- who may post evidence (0.3) ---
  require_signature: false        # true after you have keys for every sensor
  sources: {}                     # kitchen-mic: "<32-byte key>"
  nonce_ttl_seconds: 900
  max_age_by_kind: { voice: 120, face: 45, explicit: 300, os_session: 28800 }

# --- what a month may cost (0.3) ---
budget:
  monthly_usd: 40                 # 0 = measure, never enforce
  on_exceed: downgrade            # downgrade | notify | stop
  fallback_provider: ollama
  fallback_model: qwen3:8b
  prices: {}                      # override list prices if negotiated

# --- what `steward privacy policy` generates (0.3) ---
privacy:
  controller: "Rao Residence"
  contact: "privacy@example.com"
  lawful_basis: "explicit consent (GDPR Art. 9(2)(a))"
  request_days: 30
```

Two rules of thumb. **Weight voice down** if the microphone is noisy; **raise
`confident_floor`** if `steward pilot` shows wrong guesses. Nothing in
`hard_deny` can enable a hard-denied action — those patterns are compiled into
the code, and a stolen config cannot empty them.

---

## 8. Signed sensors (do this before you trust the identity claim)

By default the daemon accepts a signal from any process holding the token. That
is fine on a laptop you control and wrong for a house with a sensor stick.

```bash
steward signal-key kitchen-mic
# prints the key and the exact YAML to paste:
# identity:
#   require_signature: true
#   sources:
#     kitchen-mic: "<key>"
```

Restart the daemon, then give the sensor its key as `STEWARD_SIGNAL_KEY` and have
it POST `steward signal --source kitchen-mic --kind voice --person arjun --score 0.93 --show`
(hint: `--show` prints the JSON; without it the command sends it).

What is enforced, in order:

| Check | What it stops |
|---|---|
| Source allowlist | An unknown process naming itself `mic` |
| HMAC over kind/person/score/at/source/nonce | A forged `explicit` at 0.99 |
| Per-kind maximum age | A replayed clip from an hour ago |
| Single-use nonce | Replaying the same signed body twice |
| Future-dated signals (>120 s) | A sensor with a broken clock |

A refusal is audited (`action=signal.ingest`, `outcome=denied`), so a misbehaving
sensor is visible in the same table as a refused unlock. Verify from the other
side:

```bash
steward redteam      # 16/16, including forged confirmations and aliased verbs
steward doctor       # "signal provenance: signed by N source(s)"
```

---

## 9. The local UI

```bash
steward ui            # serves the daemon and opens http://127.0.0.1:8790/ui
```

Three screens: **Now** (who, confidence, the full evidence table), **Audit**
(every allowed, refused and shadowed action with its reason), **Help**.

The page is a static shell that holds no data until you paste `STEWARD_TOKEN`; it
is kept in the tab's session storage, never on disk. It needs no Python on the
client side and makes no external requests (`default-src 'none'`).

Why it matters beyond convenience: `confirmed=True` is supposed to come from a
human. Before 0.3 the only human-facing way to send it was a CLI flag, which
meant in practice it came from the model. The **It's me** button is that
guarantee, made usable.

---

## 10. Home Assistant Assist

```bash
steward assist --port 8791
```

Then, on the HA side, copy the reference conversation agent:

```bash
cp -r examples/home-assistant/custom_components/steward_conversation \
      /config/custom_components/       # HA OS: use the File editor or Samba
```

Restart HA → **Settings → Devices & services → Add integration → Steward** →
bridge URL (`http://127.0.0.1:8791` if HA is on the same box) and the daemon
token. Pick **Steward** as the agent in the Assist dialog.

Ask: "who is home" · "run movie" · "turn off the kitchen light" · "unlock the
front door". The last is refused out loud, because the bridge goes through the
same `ActionExecutor` as every other surface.

The bridge binds loopback. If HA is on another machine, read the warning in
`examples/home-assistant/README.md` before opening a port — an authenticating
proxy or an SSH tunnel, never `0.0.0.0`.

---

## 11. Accept the install in this order

This is the part that changes a sale. Do not skip to "go live".

### 11.1 Doctor and redteam (5 minutes)

```bash
steward doctor
steward redteam
```

Both must be green before anyone's data is enrolled. `redteam` is the artifact a
buyer's security reviewer asks for: sixteen hostile cases — injection text,
forged confirmations, aliased verbs, a guest asking for an owner's action — each
one refused **and** written to the audit table.

### 11.2 Shadow week (7 days, nothing executes)

```bash
# shadow is a daemon on the same port as `steward run`: stop that one first
steward shadow --minutes 10080 --out shadow.md
# or, if you already ran it and want the report:
steward shadow --report --days 7 --out shadow.md
```

Every request is authorised exactly as normal — same identity gate, same policy,
same quiet hours — and recorded as `shadow`. Nothing is unlocked, switched or
launched. The report separates:

* **would have run** — the routine actions,
* **would have asked** — the confirmations the household did not expect,
* **refused** — the hard denies.

Have the client read the last two lists and sign off. This is the document that
replaces "turn it on and hope".

### 11.3 Pilot week (7 days, live but supervised)

```bash
steward pilot --days 7 --out pilot.md
```

Five numbers, defined so the client can argue with them:

| Metric | Definition |
|---|---|
| False accepts | A confident decision for A, corrected to B within 5 minutes |
| Time to identify | First evidence in the burst → the confident decision |
| Profile-switch errors | Refused or failed `desktop.switch_account` over all attempts |
| Actions refused | Refused ÷ attempted, from the audit table |
| Model cost | Per day, plus the month's projection |

Under 20 confident decisions the report says **"Not enough data for a quote"**
instead of printing a percentage that will not reproduce. That sentence is
deliberate: never quote a rate the sample cannot support.

### 11.4 Tune, then prove the tuning offline

When the pilot suggests a change, do not edit thresholds on the live site first:

```bash
steward replay --days 7 --set confident_floor=2.3
steward replay --days 7 --set half_life_seconds=60
```

Replay re-fuses every recorded decision **against the evidence that existed at
that instant** and prints the flips (`confident -> candidate: 3`). Replay cannot
write the change for you, on purpose: you edit `steward.yaml` and restart when
the flips are acceptable.

### 11.5 Go live

Restart the daemon without `steward shadow`. The first week live is the shadow
report plus the pilot report; anything that differs is a support ticket with a
number attached.

---

## 12. Day 2

| Task | Command |
|---|---|
| Health | `curl :8790/healthz` · `steward doctor` · `docker compose ps` |
| Machine-readable health for a monitor | `steward doctor --json` |
| Who is here, and why | `steward who --explain` · the **Now** screen |
| Drift after an upgrade or a hand edit | `steward apply` then `steward apply --apply` |
| Cost and cap | `steward cost` · `steward cost --enforce` when over |
| A person leaves | `steward privacy delete priya --yes --files` |
| A subject-access request | `steward privacy export priya --out priya.json` |
| The retention document for counsel | `steward privacy policy --out retention.md` |
| Add a person | edit `people:`, `steward apply --apply`, sign them into their browser profile |
| Rotate the token | delete `STEWARD_TOKEN` from `.env`, `steward init`, restart daemon and chats |
| Backup | stop, `tar czf … var` (+ `~/.hermes` on a venv install) |
| Upgrade (Docker) | `git pull && docker compose up -d --build` |
| Upgrade (venv) | `git pull && pip install -e ".[voice,listen]"`, then `steward apply --apply` |

Retention is automatic: on every start the daemon drops signals older than
2× `max_age_seconds` and decisions/audit older than `audit_retention_days`.

`steward apply` is the answer to "it worked last month". It reports missing MCP
servers, a `SOUL.md` edited outside Steward, a stale token, missing browser
directories, orphan profiles and model drift — then repairs only the fixable
part, and never deletes a person's files behind your back.

---

## 13. Symptom → cause → fix

| Symptom | Cause | Fix |
|---|---|---|
| `denied` pulling `ghcr.io/...` | a private package name (the old `steward` was created before the repository was public) | pull `ghcr.io/rdxhemadri/steward-agent`, or build locally with `docker compose up -d` |
| Container `unhealthy`, logs say token missing | no `STEWARD_TOKEN` | `steward init` inside the container |
| `permission denied` on `var/` | volume written as root | `STEWARD_UID=$(id -u) STEWARD_GID=$(id -g) docker compose up -d --force-recreate` |
| `Connection refused` to HA from a container | `localhost` inside a container is the container | `host.docker.internal:8123` |
| Hermes: "cannot reach Steward" | daemon down, or token mismatch | `steward run`; compare `.env` tokens |
| `MCP: 0 tools, 3 failed` | wrong interpreter in `mcp_servers.command` | `steward apply --apply` |
| `403` on `/v1/signals` | unsigned, stale, unknown source or replayed nonce | the message names which; `steward signal-key`, `steward signal --show` |
| `invalid action name` | a capitalised or padded tool name | the model/tool is sending the wrong verb; check the MCP registration |
| `steward listen` prints nothing | microphone permission, or wrong device | `steward listen --wav clip.wav --once`, then `--device` |
| `steward listen`: "voice matcher unavailable" | voice extra missing on the daemon | `pip install -e ".[voice]"` |
| `steward apply` reports an orphan | a person was removed from YAML | delete the directory yourself; Steward will not |
| `steward cost` says no calls | Hermes is not posting usage | POST `/v1/usage` from your harness, or use the CLI per-call hook |
| `503` on every `/v1/*` | started without a token | `steward init` (unconfigured ≠ crashed) |

---

## 14. What is still your job, not the software's

- **Sign the consent forms** before enrolling anyone's voice
  (`docs/COMMERCIAL.md` has the template; `steward privacy policy` generates the
  retention half).
- **Sign each person into their browser profile** once. Isolation is proven;
  that the Gmail account is the right one is not.
- **Commission the radios**: pairing, firmware, range through walls.
- **Turn on disk encryption** (BitLocker / FileVault / LUKS) — the database holds
  biometric centroids.
- **Decide cloud vs local, once, in writing.** It is the biggest privacy decision
  on the install, and `steward cost` only sees what the harness reports.
- **Read the shadow and pilot reports before go-live.** The software can measure;
  it cannot decide that a refusal is acceptable for this household.
