# What actually works

<div align="center">
  <img src="assets/reality.svg" alt="Working: identity, policy, audit, Home Assistant, MCP, profiles, Docker. Partial: desktop control, live Hermes, voice accuracy, Assist, manual services. Not built: face recogniser, presence adapters, native installers, office backends." width="100%">
</div>

This page exists so nobody has to guess what they are buying. It is the
authoritative status list for this build (0.5.2). If another guide disagrees with
this page, this page wins — and that is a documentation bug worth reporting.

Three labels are used:

* ✅ **Working** — implemented, covered by automated tests, and exercised in CI
  or in the documented demo.
* ⚠️ **Partial** — the code exists and the happy path works, but it needs
  something from your machine, or it is only proven by unit tests, or its
  accuracy depends on the environment.
* ❌ **Not built** — no implementation. Do not plan around it.

## 1. The core

| Area | Status | What it does | Verified by |
|---|---|---|---|
| Identity fusion | ✅ | Fuses voice, device, OS session, app usage and explicit confirmation into a person + confidence + evidence list. Decays old evidence; behaviour alone can never reach `confident`. | Unit tests; `steward demo`, `steward who --explain` |
| Policy engine | ✅ | Risk table, immutable denies, guest rules, quiet hours, identity gate, human confirmation. Refusals are audit rows, not exceptions. | Unit tests + 16-case adversarial corpus (`steward redteam`) |
| Audit trail | ✅ | Every action attempt is stored with person, action, risk, outcome and reason; retention is enforced on daemon start. | Unit tests, daemon smoke test |
| SQLite store | ⚠️ | Signals, decisions, enrolments, usage, ledger and audit. WAL mode with a locked connection. Comfortable to roughly 50 people and a few thousand actions a day; there is no Postgres backend. | Load and soak tests |
| HTTP daemon | ✅ | FastAPI on `127.0.0.1:8790`. `/healthz` is open; every `/v1/*` needs the bearer token. | Smoke test, stress test, soak test |
| Three MCP servers | ✅ | `steward-identity`, `steward-home`, `steward-desktop`, over stdio or Streamable HTTP. | stdio handshake test; HTTP handshake test |
| CLI | ✅ | The full CLI: `init`, `doctor`, `demo`, `run`, `redteam`, `shadow`, `pilot`, `apply`, `privacy`, `cost`, `ui` and the rest. | Every documented command is parsed by `tests/test_docs.py` |
| Local UI | ✅ | Identity and evidence, audit log, "It's me" confirmation. Static page; token stays in session storage. | Unit test for the shell; not a full browser test |
| Signed sensor signals | ✅ | Source allowlist, HMAC, per-kind max age, single-use nonce, future-clock guard. | Unit tests |
| Replay / shadow / pilot | ✅ | Offline re-decision, observe-only mode, five measured numbers with a minimum sample size. | Unit tests; documented first-run walkthrough |
| Privacy lifecycle | ✅ | JSON export, deletion that keeps the audit trail pseudonymous, generated retention policy. | Unit tests |
| Cost ledger | ⚠️ | Tracks usage posted to `/v1/usage`, shows p50/p95 and a monthly projection, and can move to a local model when a cap is exceeded. It only knows what the harness reports; it cannot see provider billing. | Unit tests |

## 2. Identity signals

| Signal | Status | Reality |
|---|---|---|
| `explicit` ("it's me" in the UI or CLI) | ✅ | A real human action, logged like everything else. A chat message is not this. |
| `voice` | ⚠️ | ECAPA-TDNN embeddings, 192 floats, no audio retained. Requires `pip install -e ".[voice]"` (~2 GB of torch). Accuracy depends on the microphone and on enrolling in the actual room. Same voice vs different voice separation has been measured in CI, but not in your room. |
| `face` | ❌ matcher | The signal kind, weight and per-kind age exist so a custom sensor can post one. **There is no built-in face recogniser and no face enrolment command.** |
| `os_session` | ✅ | Windows `quser`, macOS console login, Linux `loginctl`. A medium-weight signal, never sufficient alone. |
| `device` | ⚠️ | Any sensor you run can POST a device signal. There is **no built-in BLE/Wi-Fi/phone-presence adapter**; you write the few lines that post it, or use Home Assistant automations. |
| `app_usage` | ✅ | Laplace-smoothed (person, app, hour) history. A tie-breaker, hard-capped. |
| `calendar` | ❌ | The signal kind has a weight, but no calendar adapter ships. |

## 3. Acting on the world

| Surface | Status | Reality |
|---|---|---|
| Home Assistant read/control/scene | ✅ | REST API with a long-lived token. Verified against a real Home Assistant with 124 entities in CI. |
| Browser profiles | ⚠️ | Implemented with one `--user-data-dir` per person and per browser. It can only run on a machine with a real desktop session; a container cannot open your Chrome. Signing each person in once is your job. |
| App launch and focus | ⚠️ | Process-spawning only; no synthetic keystrokes. Works on a real desktop. A headless host reports that it cannot do it. |
| Home Assistant Assist bridge | ⚠️ | `steward assist` speaks HA's conversation contract, and a reference custom component ships in `examples/`. The contract is tested; it has not been run inside every HA version. |
| Chat gateways | ⚠️ | Telegram/Discord/Slack are Hermes features. Steward generates per-person routing stubs. You create the bots and tokens. |
| Microphone gateway | ⚠️ | `steward listen` (with the `listen` extra) captures, segments and posts audio without writing it to disk. Live capture is proven on Linux CI; macOS needs a microphone permission grant; containers should not be used for this. |
| Voice enrolment | ⚠️ | `steward enroll <person> --voice clip.wav …` stores only the centroid. Quality depends on 3–8 clean clips recorded in the room. |

## 4. Packaging and platforms

| Path | Status | Reality |
|---|---|---|
| Docker one-command install | ✅ | Public image, one volume, both containers, self-configuring first start. Exercised by CI. No desktop and no microphone inside. |
| `docker compose` from a clone | ✅ | Builds `steward:local`; no registry login. |
| Windows host | ⚠️ | Python, Hermes, browser and app control work; the service story is a Task Scheduler command, not an MSI. Covered by a Windows CI runner, not by your desktop. |
| macOS host | ⚠️ | Requires macOS 13+ on Apple Silicon (Hermes' own requirement). Desktop control works; the service story is a hand-written launchd plist. Covered by CI. |
| Linux host | ✅ | Best-supported headless host; systemd unit included. |
| WSL2 | ⚠️ | Fine as a host for the daemon; not for desktop control. Keep the checkout in the Linux filesystem, not `/mnt/c`. |
| Cloud VM | ⚠️ | Headless half only: daemon, hub, audit, gateways. No desktop, no browser, no microphone, no USB radio. Reach the loopback API through an SSH tunnel. |
| Live Hermes install | ⚠️ | Steward writes Hermes profiles, `SOUL.md`, memories, skills, MCP registrations and the plugin. Unit-tested. The actual Hermes version on your machine is the acceptance test: run `steward doctor`. |
| Upgrades | ⚠️ | `steward apply` reports and repairs drift. Schema changes are additive in 0.x; take a backup first. |

## 5. What is not built

These are deliberate gaps, not hidden bugs:

* A built-in face recogniser or face enrolment.
* BLE, Wi-Fi or phone-presence adapters (use `POST /v1/signals` or HA automations).
* A Windows MSI, a signed macOS app, or an auto-update channel.
* Postgres for audit at office scale.
* SSO for the local UI, per-department policy profiles, manager approvals.
* Microsoft Graph / Google Workspace / Slack / Teams presence adapters.
* Multi-tenant hosting of several sites' biometric data.
* Pixel-level computer use. Steward deliberately delegates that to
  Windows-MCP / agent-desktop and stays the identity, policy and audit layer.

## 6. What is not verified

No automated test can prove these, because they depend on your site:

* Your microphone, your room acoustics, your number of people.
* Your Zigbee/Z-Wave stick, its firmware and its range.
* Browser profiles that are actually signed in with the right accounts.
* A live Hermes install on your machine.
* Your model provider's behaviour, latency and billing.
* False-accept and time-to-identify numbers on your household.

The honest acceptance test is `steward doctor` on the target machine, followed by
one week of `steward shadow` and one week of `steward pilot` (see
[DEPLOYMENT.md](DEPLOYMENT.md)). Do not quote an accuracy number that your own
pilot has not produced.

## 7. Numbers in this repository

| Claim | Where it comes from |
|---|---|
| 251 tests | `pytest -q` on this commit |
| Lint clean | `ruff check src tests tools scripts` |
| Demo works offline | CI runs `steward demo` in an empty directory with no config |
| Documented first run works | `tools/onboard_check.py` on a fresh clone in CI |
| Daemon capacity | `scripts/stress.py` and the soak workflow; a household needs a few requests a minute, so this is headroom, not a target |
| Docker install works | `docker.yml`: build the image, run the one-command install with only a model key, assert config/token/profiles/skills/memory, check `401` without the token |

If one of these numbers changes, the README and this page must change with it.
