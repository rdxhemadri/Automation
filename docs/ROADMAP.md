# Roadmap

Current release: **0.5.2**. This is a 0.x product: installable and usable, but
configuration and MCP surfaces can still change between minor versions. The
authoritative list of what works today is [STATUS.md](STATUS.md).

## Shipped

**0.1 — foundation.** Identity fusion with decay, rival normalisation and the
weak-evidence cap; optional ECAPA voice embeddings; behaviour priors; the policy
engine with immutable denies; Home Assistant adapter; per-person Chrome/Edge
profiles; app launch; OS session; three MCP servers; local daemon and audit.

**0.2 — pilot-ready.** Per-person setup guides, the offline demo, `steward llm`,
concurrency fix, stress test, real-stack integration suite, generated figures,
local lab, and documentation tests.

**0.3 — operator completeness.** `pilot`, signed sensor signals, `replay`,
Home Assistant Assist bridge, adversarial corpus, `listen`, `shadow`, `apply`,
`privacy`, local UI, cost ledger, `doctor --json`.

**0.4 — zero-touch container.** Prebuilt Hermes profiles, skills and memory,
first-start self-configuration, provider detection, public image under a
pullable name.

**0.5 — both halves in one command.** One-command installer, the Hermes container
on the same volume, MCP over HTTP, model endpoint carried end to end, verified
agent wiring.

## Next, in order

### 1. Presence and face (the two missing identity inputs)

- A small presence adapter: Home Assistant `device_tracker`, ESPresense or
  Bermuda → `POST /v1/signals` with a signed `device` signal.
- A face matcher behind an optional extra, licence-checked, with the same fusion
  weights. Until then the `face` signal kind accepts a sensor's post, but nothing
  in this repository recognises a face.
- A `calibrate` command: false-accept measurement on a labelled set of clips.

### 2. Platform polish

- Windows installer (MSI or `sc.exe` service) instead of a Task Scheduler snippet.
- A launchd plist generator for macOS.
- An enrolment page in the local UI (today: CLI only).

### 3. Office features

- Microsoft Graph / Google Workspace read adapters (calendar, "whose meeting is
  next").
- Slack/Teams presence as a weak signal.
- Per-department policy profiles and a manager approval flow.
- Postgres backend for audit beyond SQLite comfort.
- SSO for the local UI.

### 4. Desktop depth

- First-class registration of Windows-MCP / agent-desktop tools, namespaced and
  wrapped in Steward's audit.
- Per-person virtual desktops where the OS supports them.
- Application-level profile switching where an app exposes profiles.

### 5. Productisation

- Signed wheels and an update channel; offline licence verification.
- A bundle that installs Hermes, Steward and Ollama in one setup.
- Opt-in, aggregated telemetry with no names or embeddings.
- Localisation.
- A certification pack: DPIA template, BIPA retention policy, pen-test report.

## Explicit non-goals

* Multi-tenant hosting of other people's biometrics.
* Unlocking doors, disarming alarms, payments, sending messages as someone.
* Replacing Home Assistant's device integrations.
* Beating benchmark computer-use agents at pixel clicking.
* Claiming voice or behaviour is authentication.
