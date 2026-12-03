# Security and privacy

Steward is an agent with access to a home, a desktop and accounts. Assume it
will be attacked by a web page, a guest, and a curious teenager — in that order.

---

## Threat model

| # | Threat | Realistic? | Control |
|---|---|---|---|
| T1 | **Prompt injection** from a web page, email or document tells the agent to run something | Very — the agent browses and reads mail | Hard denies + terminal hook + no shell tool in Steward's own surface; Hermes' tool approval stays on |
| T2 | A **guest** asks the agent for the owner's mail/accounts | Yes, socially | Identity gate: account actions need `confident`; guests restricted to low risk; person deny-lists |
| T3 | **Impersonation** of a voice (recording, TTS) | Yes | Voice is personalisation, not authentication; account switching also needs device/OS/explicit evidence; critical actions never depend on identity alone |
| T4 | **Stolen `steward.yaml`** used to arm the agent | Plausible | `IMMUTABLE_DENY` in code: unlock/disarm/camera/finance/credentials/shell denied even with an empty `hard_deny` |
| T5 | **Stolen `STEWARD_TOKEN`** used to call the daemon | Plausible on a shared PC | Loopback-only bind; token rotated by `steward init`; audit shows every call |
| T6 | Malicious **MCP server** or skill added by a user | Yes | Steward does not install third-party MCP servers; Hermes' catalog trust model applies; review `mcp_servers` with the customer |
| T7 | **Biometric data** leakage | Regulated | Local embeddings only, no raw audio retained, deletion command, GDPR/BIPA notes in `docs/IDENTITY.md` |
| T8 | Model provider sees household data | Yes with cloud models | Data-flow table below; local-model path documented |
| T9 | Agent **destroys data** while "helping" | Yes | Steward has no filesystem/shell tools; Hermes terminal hook vetoes catastrophic patterns; run Hermes' shell in its Docker backend for real isolation |
| T10 | Children/employees using someone else's session | Yes | OS session is only one weighted signal; account switching needs strong evidence |

Out of scope for this build: remote multi-tenant hosting, network exposure of
the daemon, anti-tamper on the host, hardware attestation.

---

## Controls, concretely

<img src="assets/risk-matrix.svg" alt="Risk matrix of every shipped action, with the hard-denied ones marked" width="880">

1. **Single choke point.** Every side effect goes through
   `ActionExecutor.execute` (`src/steward/actions.py`). MCP tools cannot reach an
   adapter directly — they call the daemon.
2. **Deny by default.** An unknown action verb is `HIGH` risk
   (`policy.risk_of`). A new tool is not usable until someone classifies it.
3. **Immutable denies.** `IMMUTABLE_DENY` is code, not config: unlock, alarm
   disarm, camera disable, finance, credentials, shell. A stolen config cannot
   enable them.
4. **Human confirmation.** `confirmed=True` must originate from a person (UI or
   local CLI). MCP servers never send it; the model cannot self-confirm.
5. **Identity gating.** `desktop.switch_account`, `accounts.*` and enrolment
   require `decision == confident`, not merely a plausible candidate.
6. **Least data.** Biometric centroids only; no audio retention; no telemetry.
7. **Audit.** `audit` records person, action, risk, outcome and reason for every
   attempt, including denials. Retention is configurable (default 90 days).
8. **Secret hygiene.** Secrets live in `.env` (git-ignored) and are passed to
   stdio MCP servers only when listed in `mcp_servers.<name>.env`. `.env.example`
   ships with empty values; `steward init` generates the token.
9. **Loopback.** The daemon binds `127.0.0.1:8790` and refuses requests without
   the bearer token (constant-time compare).
10. **No synthetic input.** Steward launches apps and browsers; it does not type
    into whatever window is focused. If you add a computer-use MCP server, it
    has its own control gate (Windows-MCP 0.8.8+ holds back real input during a
    call).

---

## Data flows

| Data | Where it goes | Leaves the machine? |
|---|---|---|
| Voice clips (enrolment) | read → embedded → discarded | No |
| Voice embeddings | `var/steward.db` | No |
| Signals (device, OS user, usage) | `var/steward.db` | No |
| Identity verdict + names | Steward daemon → MCP → Hermes → **model provider** | **Yes, with a cloud model** |
| Device names, room names, entity ids | same path | **Yes, with a cloud model** |
| Home Assistant token | daemon → HA on your LAN | No |
| Action audit | `var/steward.db`, plugin JSONL | No |
| Tool calls/args | Hermes → model provider (as conversation) | **Yes, with a cloud model** |

If that last column is unacceptable for a client, run a local model (Ollama /
llama.cpp / vLLM) and keep everything on the LAN. This is the single most
important deployment decision to discuss during a sale.

---

## Hardening checklist for a client install

- [ ] `STEWARD_TOKEN` is unique per site and not reused from a demo
- [ ] `.env` and `steward.yaml` are not in a synced/shared folder
- [ ] Daemon runs as a non-admin user
- [ ] Hermes shell tools set to the `docker` backend if the agent will browse
- [ ] `policy.hard_deny` still contains the default entries (doctor checks)
- [ ] `allow_guests` is `false` unless the site really wants guest control
- [ ] Each person has signed the biometric consent form
- [ ] Audit retention matches the client's policy
- [ ] A backup of `steward.yaml` exists (no secrets in it)
- [ ] Windows: BitLocker on; macOS: FileVault on (the DB holds biometric data)

---

## Incident response

1. Stop the daemon (`steward run` in the foreground: Ctrl-C; service: stop it).
2. `steward who --explain` and read `audit` — every action has a row with the
   person, risk, outcome and reason.
3. If a token leaked: rotate `STEWARD_TOKEN` in `.env` and in every profile
   `.env`, restart the daemon, re-run `steward doctor`.
4. If biometric data must be removed: `db.delete_embedding(conn, person)`, or
   delete `var/steward.db` for a full wipe, then re-enrol.
5. Preserve `var/steward.db` and `~/.hermes/steward-plugin-audit.jsonl` before
   any cleanup — they are the evidence.

## Reporting a vulnerability

Open a private security advisory on the repository or email the maintainer
listed in `pyproject.toml`. Please include a minimal reproduction and the
affected version. Do not open a public issue for an unpatched vulnerability.
