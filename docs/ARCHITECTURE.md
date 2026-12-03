# Architecture

## Components

| Process | Responsibility | Talks to |
|---|---|---|
| **Steward daemon** (`steward run`, 127.0.0.1:8790) | identity fusion, policy, action execution, audit, SQLite | Home Assistant, browsers, OS, MCP servers |
| **Identity service** (in-process module) | ingest signals, refit, enrol, snapshot | daemon only |
| **MCP servers** (`steward.mcp.*`, stdio) | expose tools to the agent | daemon over loopback HTTP |
| **Hermes agent** (one profile per person) | model loop, memory, skills, messaging gateways | MCP servers, model provider |
| **Native plugin** (`~/.hermes/plugins/steward`) | three tools + tool-call hooks | daemon |

The daemon is the **only** process that holds a Home Assistant token, writes
biometric embeddings, or performs a side effect. Everything else is a thin
client. That is why the guardrail claims are checkable: there is one choke
point (`ActionExecutor.execute`) and it is ~200 lines.

<img src="assets/architecture.svg" alt="Steward components: signals, identity service, policy engine, MCP servers, one Hermes profile per person" width="880">

### One request, end to end

1. A sensor, microphone, OS login or usage row becomes a `Signal` and is written
   to SQLite (`signals`).
2. `IdentityService.refit()` fuses the recent signals plus behaviour priors into
   one `Estimate`: person, decision, confidence, margin, and the contributions
   that produced it. The decision is written to `decisions`.
3. Hermes calls a tool on one of the three MCP servers; the server forwards the
   call to the daemon with the bearer token. It owns no device logic.
4. `ActionExecutor.execute()` runs `policy.authorize()` first — hard denies, the
   person's deny list, role, quiet hours, confirmation — then the identity gate
   for account actions, and only then the adapter.
5. The result, the reason and the risk are appended to `audit`. A refusal is a
   row, not an exception.

```
┌──────────────┐   signals    ┌───────────────────────────────────────┐
│ mic / cam    │─────────────▶│                                       │
│ presence     │              │  IdentityService                      │
│ OS session   │─────────────▶│   ingest → SQLite → fuse → Estimate    │
│ usage history│─────────────▶│                                       │
└──────────────┘              └──────────────────┬────────────────────┘
                                                 │ person + confidence
                              ┌──────────────────▼────────────────────┐
                              │  ActionExecutor                       │
                              │   authorize() ──▶ deny / confirm / go  │
                              │   _dispatch() ──▶ adapters             │
                              │   audit()                             │
                              └───┬──────────────┬──────────────┬─────┘
                                  ▼              ▼              ▼
                            HomeAssistant   Browser/Apps    SQLite audit
                                  ▲
                                  │ REST
┌──────────────┐   MCP stdio  ┌────┴─────────┐   HTTP   ┌──────────────┐
│ Hermes agent │─────────────▶│ MCP servers  │─────────▶│   daemon     │
│ (profile/person)            └──────────────┘          └──────────────┘
└──────────────┘
```

## Request sequence: "open my YouTube"

```mermaid
sequenceDiagram
    participant U as Person
    participant H as Hermes (their profile)
    participant M as steward-desktop MCP
    participant D as Steward daemon
    participant P as Policy
    participant B as Chrome

    U->>H: "open my YouTube"
    H->>H: SOUL.md says: check identity first
    H->>M: who_is_here()
    M->>D: GET /v1/identity
    D-->>M: {person: arjun, decision: confident, confidence: .99}
    H->>M: open_service_as("arjun", "youtube")
    M->>D: POST /v1/actions
    D->>P: authorize("desktop.switch_account", arjun)
    P-->>D: allowed (medium risk, identity gate satisfied)
    D->>B: launch --user-data-dir=…/arjun/chrome --profile-directory="Profile 1"
    B-->>D: pid
    D-->>M: {ok: true, account: "arjun@example.com"}
    M-->>H: tool result
    H-->>U: "Opened your profile."
```

If the decision had been `candidate`, the daemon returns
`requires_confirmation: true` and the agent asks the person to confirm — it
never guesses on an account.

## Data model (SQLite, WAL)

| Table | Rows | Purpose |
|---|---|---|
| `signals` | short-lived (pruned) | evidence for the current decision |
| `decisions` | audit trail | every change of mind, with the full payload |
| `enrollments` | one per person per modality | 192-float voice centroid (blob) |
| `usage` | (person, app, hour) counts | behaviour priors |
| `audit` | every action attempt | who asked, what, risk, outcome |

Everything is local. There is no telemetry, no phone-home, no licence check in
this build (see `docs/COMMERCIAL.md` for how to add licensing without breaking
that promise).

## Boundaries and why

| Boundary | Reason |
|---|---|
| Identity **outside** the LLM | The model must not be able to talk itself into an identity |
| Policy **outside** the model | Prompts are persuadable; a stolen config must not arm the agent (`IMMUTABLE_DENY`) |
| MCP servers **stateless** | Restartable, composable, reusable from Claude/Cursor |
| One profile **per person** | Hermes isolates memory/sessions/credentials per `HERMES_HOME` |
| Per-person `--user-data-dir` | Supported browser isolation instead of cookie surgery |
| Browser/app adapters **process-spawning only** | No synthetic keystrokes into whatever window is focused |

## Deployment topologies

1. **Single family PC** (default). Daemon and Hermes on the same machine,
   Home Assistant elsewhere on the LAN. `steward run` + `hermes chat`.
2. **Always-on mini-PC / Raspberry Pi 5.** Daemon as a systemd/launchd service;
   desktop tools simply report "no browser on this host" while home tools work.
   Use a *separate* Hermes profile host for desktop control.
3. **Small office.** One daemon per site (never multi-tenant), Hermes profiles
   per employee, HA or a vendor hub as the device plane, gateway routing via
   Telegram/Slack `profile_routes`.

Scaling limit: one daemon per site and SQLite means roughly 50 people and a few
thousand actions/day. Beyond that, split `audit` to Postgres — the code has no
other coupling to SQLite.

## Failure modes

| Component down | Effect | Mitigation |
|---|---|---|
| Daemon | MCP tools return a clear "cannot reach Steward" error | supervised service, `steward doctor` |
| Home Assistant | Home tools fail; identity and desktop still work | errors surfaced, never silently "success" |
| Model provider | Hermes falls back per its own config | `fallback_providers` in Hermes |
| Voice deps missing | Voice signals absent, identity caps at `candidate` | `steward doctor --voice` |
| Clock skew | Signals dropped if >5 s in the future | NTP; guard in `fusion._latest_by_kind` |

## Extension points

* **New signal**: emit a `Signal` with a new `SignalKind`, add a weight, send it
  to `POST /v1/signals`. No schema change needed for the fusion path.
* **New action**: add a risk entry, an `IDENTITY_GATED` decision if it touches
  an account, and a `_dispatch` branch. All three are in one file each.
* **New device plane**: implement the three methods `HomeAssistant` uses
  (`states`, `call_service`, `summarize_states`) or front it with an MCP server
  and teach the agent about it.
* **New desktop backend**: register Windows-MCP/agent-desktop in Hermes
  `mcp_servers` and keep Steward as identity + policy + audit.
