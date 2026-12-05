# Deploy for a client

This is the client-facing track: what to decide, what to prove, and in what
order. Install steps live in [QUICKSTART.md](QUICKSTART.md) and
[PLATFORMS.md](PLATFORMS.md); this page is about accepting the install rather
than keeping it running.

Read [STATUS.md](STATUS.md) first. Never promise a capability that page marks
partial or not built.

---

## 1. Five decisions before the first command

| # | Decision | Options | How to choose |
|---|---|---|---|
| 1 | **Model: local or cloud** | Ollama/LM Studio on their hardware · OpenAI/Anthropic/Gemini/OpenRouter key | No GPU, or they want the strongest reasoning → cloud. Person and room names must not leave the house → local (8 GB VRAM minimum, 24 GB comfortable). |
| 2 | **Where Home Assistant lives** | Same machine (VM/container) · existing hub · skip for now | Keep the HA they already have. Otherwise HA OS in a VM is the fewest moving parts. |
| 3 | **Which machine has the screen** | Family PC · always-on mini-PC with no screen | Opening their signed-in browser needs a real, logged-in desktop. A headless box cannot do it. |
| 4 | **Container or venv** | Docker · Python venv | Docker for a disposable, updatable headless install. Venv for desktop control or the microphone. |
| 5 | **Who is the owner** | One named person | Only the owner can confirm critical actions, and most critical actions are hard-denied anyway. |

## 2. Pick a topology

| Topology | Runs where | What it gives you |
|---|---|---|
| Single family PC | everything on one machine | full product, including browser and apps |
| Mini-PC + laptop | daemon/hub/gateways on the mini-PC, Hermes on the laptop | home works 24/7; desktop control where the screen is |
| Docker on a NAS/server | control plane + hub in containers, Hermes on a desktop | clean updates; no desktop from the container |
| Small office | one daemon per site, one profile per employee, gateway routes | up to roughly 50 people |
| Cloud VM | daemon + hub + gateways | headless only; SSH tunnel, never open 8790 |

The full component-by-platform matrix is [PLATFORMS.md](PLATFORMS.md). One daemon
serves one site; that is a security boundary, not a scaling accident.

## 3. Ports

| Thing | Default | Notes |
|---|---|---|
| Steward daemon | `127.0.0.1:8790` | loopback only; `/healthz` is open, every `/v1/*` needs the token |
| Local UI | `127.0.0.1:8790/ui` | static page; token stays in session storage |
| Assist bridge | `127.0.0.1:8791` | only if you use Home Assistant Assist |
| Home Assistant | `8123` | on the LAN, or `host.docker.internal:8123` from a container |
| Ollama | `11434` | `host.docker.internal:11434` from a container |
| MCP servers | stdio or `/mcp/*` | stdio needs a Steward interpreter where Hermes runs; HTTP does not |

## 4. Accept the install in this order

Do not skip to "go live". Each step produces an artifact the client can keep.

### 4.1 Doctor and redteam (5 minutes)

```bash
steward doctor
steward redteam
```

`doctor` must show PASS for `config`, `owner`, `hard denies`, `database`,
`hermes`, `mcp wired` and every profile. Optional lines may fail.

`redteam` must end `16/16 refused and audited`: injection text, forged
confirmation, capitalised/aliased verbs, guest escalation, identity gate. This is
the artifact a buyer's security reviewer asks for.

### 4.2 Shadow week (7 days, nothing executes)

Stop the normal daemon first; shadow uses the same port.

```bash
steward shadow --minutes 10080 --out shadow.md
# later, or from an existing run:
steward shadow --report --days 7 --out shadow.md
```

Every request is authorised as usual — same identity gate, same policy, same
quiet hours — and recorded as `shadow`. Nothing is unlocked, switched or
launched. The report separates **would have run**, **would have asked**, and
**refused**. Have the client read the last two lists and sign off.

### 4.3 Pilot week (7 days, live but supervised)

```bash
steward pilot --days 7 --out pilot.md
```

Five numbers, defined so the client can argue with them:

| Metric | Definition |
|---|---|
| False accepts | a confident decision for A, corrected to B within 5 minutes |
| Time to identify | first evidence in the burst → the confident decision |
| Profile-switch errors | refused or failed `desktop.switch_account` ÷ all attempts |
| Actions refused | refused ÷ attempted, from the audit table |
| Model cost | per day, plus the month's projection |

Under 20 confident decisions the report says **"Not enough data for a quote"**
instead of printing a rate that will not reproduce. Never quote a rate the
sample cannot support.

### 4.4 Tune offline

Do not edit live thresholds because the pilot suggests it. Re-decide the recorded
window first:

```bash
steward replay --days 7 --set confident_floor=2.3
steward replay --days 7 --set half_life_seconds=60
```

Replay re-fuses each recorded decision against the evidence that existed at that
instant and prints the flips (`confident -> candidate: 3`). It never writes the
change for you: edit `steward.yaml` and restart when the flips are acceptable.

### 4.5 Go live

Restart the daemon without `steward shadow`. The first live week is judged
against the shadow and pilot reports; anything different is a support ticket with
a number attached.

## 5. Day 2

| Task | Command |
|---|---|
| Health | `curl :8790/healthz` · `steward doctor` · `docker compose ps` |
| Machine-readable health | `steward doctor --json` |
| Who is here, and why | `steward who --explain` · the UI's **Now** screen |
| Drift after an upgrade or hand edit | `steward apply` then `steward apply --apply` |
| Cost and cap | `steward cost` · `steward cost --enforce` |
| A person leaves | `steward privacy delete priya --yes --files` |
| Subject-access request | `steward privacy export priya --out priya.json` |
| Retention document for counsel | `steward privacy policy --out retention.md` |
| Add a person | edit `people:`, `steward apply --apply`, sign them into their browser profile |
| Rotate the token | delete `STEWARD_TOKEN` from `.env`, `steward init`, restart daemon and chats |
| Backup | stop, `tar czf … var` (+ `~/.hermes` on a venv install) |
| Upgrade (Docker) | `git pull && docker compose up -d --build`, then `steward apply --apply` |
| Upgrade (venv) | `git pull && pip install -e ".[voice,listen]"`, then `steward apply --apply` |

Retention is automatic: on start the daemon drops signals older than twice the
fusion window and audit rows older than `server.audit_retention_days` (default
90).

## 6. What is still the client's job, not the software's

* Sign consent forms before enrolling anyone's voice. `steward privacy policy`
  generates the retention half; [COMMERCIAL.md](COMMERCIAL.md) has the template.
* Sign each person into their browser profile once. Isolation is proven; that the
  Gmail account is the right one is not.
* Commission the radios: pairing, firmware, range through walls.
* Turn on disk encryption (BitLocker / FileVault / LUKS); the database holds
  biometric centroids.
* Decide cloud vs local, once, in writing. It is the biggest privacy decision on
  the install.
* Read the shadow and pilot reports before go-live. The software can measure; it
  cannot decide that a refusal is acceptable for this household.

## 7. Symptom → cause → fix

| Symptom | Cause | Fix |
|---|---|---|
| `denied` pulling the image | old private package name | pull `ghcr.io/rdxhemadri/steward-agent`, or build locally |
| container `unhealthy`, log says token missing | no `STEWARD_TOKEN` | `steward init` inside the container |
| `permission denied` on `var/` | volume written as root | `STEWARD_UID=$(id -u) STEWARD_GID=$(id -g) docker compose up -d --force-recreate` |
| `Connection refused` to HA from a container | `localhost` is the container | `host.docker.internal:8123` |
| Hermes says "cannot reach Steward" | daemon down or token mismatch | `steward run`; compare `.env` tokens |
| `0 tools, 3 failed` | wrong interpreter, or stdio in the Hermes image | `steward apply --apply`; the container uses HTTP transport |
| `403` on `/v1/signals` | unsigned, stale, unknown source or replayed nonce | the message names which; `steward signal-key`, `steward signal --show` |
| `steward listen` prints nothing | microphone permission or wrong device | `steward listen --wav clip.wav --once`, then `--device` |
| `503` on every `/v1/*` | started without a token | `steward init` (unconfigured is not crashed) |

Layer-by-layer troubleshooting: [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
