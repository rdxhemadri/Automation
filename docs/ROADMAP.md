# Roadmap

This repository is **v0.3.0: an installable, measurable product**, not a
finished one. The order below is chosen so each phase is sellable on its own.

## v0.3.0 — operator completeness (shipped 2026-12-03)

- [x] Anonymous first install: compose builds locally, registry pull optional
- [x] `steward pilot` — the five measured numbers, with sample-size honesty
- [x] Signed sensor signals: allowlist, HMAC, per-kind age, anti-replay
- [x] `steward replay` — re-decide a window offline, diff the flips
- [x] Home Assistant Assist bridge + reference conversation agent
- [x] Adversarial corpus through the real executor, in CI
- [x] Microphone gateway with a structural no-audio-retention guarantee
- [x] `steward shadow` — observe-only mode and a sign-off report
- [x] `steward apply` — drift report and targeted repair
- [x] `steward privacy export|delete|policy`
- [x] Local UI: identity + evidence, audit, "It's me"
- [x] Cost and latency ledger with a monthly cap and a local fallback

## v0.1 — foundation (this repo)

- [x] Identity fusion with decay, rival normalisation, weak-evidence cap
- [x] Voice enrolment (ECAPA-TDNN, optional extras)
- [x] Behaviour priors (usage/time-of-day) and cadence helpers
- [x] Policy engine: risk table, immutable denies, guests, quiet hours
- [x] Home Assistant read/control/scene adapter
- [x] Per-person Chrome/Edge profiles, app launcher, OS session detection
- [x] Three MCP servers, HTTP daemon, audit log
- [x] Hermes profiles/SOUL/MCP/plugin generation + `steward init` wizard
- [x] 86 tests, CI on Linux + Windows

## v0.2 — pilot-ready

- [ ] Presence adapter for BLE/Wi-Fi tokens (`POST /v1/signals` client for HA
      device_tracker and ESPresense/Bermuda)
- [ ] Face matcher using InsightFace (opt-in, licence-checked) with the same
      fusion weights
- [x] Voice gateway: a small always-on listener that segments speech, calls
      `POST /v1/signals/voice`, and never stores audio *(0.3.0: `steward listen`)*
- [x] Confirmation endpoint with short-lived tokens, plus a minimal local web UI
      ("It's me" button, audit view, enrol page) *(0.3.0: `steward ui`; the
      enrolment page is still to do)*
- [ ] `steward calibrate` that measures false accepts on a labelled set of clips
- [ ] Windows service installer (MSI or `sc.exe`) and a launchd plist generator

## v0.3 — office

- [ ] Microsoft Graph / Google Workspace read adapters (calendar → `calendar`
      signal; "whose meeting is next")
- [ ] Slack/Teams presence as a weak signal
- [ ] Per-department policy profiles and an approval flow (manager confirms)
- [ ] Postgres backend for `audit` when a site exceeds SQLite comfort
- [ ] SSO for the local UI

## v0.4 — desktop depth

- [ ] First-class integration with Windows-MCP and agent-desktop: register them,
      namespace their tools, wrap calls in Steward's audit
- [ ] Per-person virtual desktops / Windows sessions where available
- [ ] Application-level account switching where an app exposes profiles (Slack
      workspaces, VS Code profiles, browser PWAs)

## v0.5 — productisation

- [ ] Signed wheels + update channel; licence keys verified **offline**
- [ ] Installer bundles: Hermes + Steward + model runtime (Ollama) in one setup
- [ ] Telemetry that is opt-in, aggregated and contains no names or embeddings
- [ ] Localisation (the identity layer is language-agnostic; prompts are not)
- [ ] Certification pack: DPIA template, BIPA retention policy, pen-test report

## Explicit non-goals

* Multi-tenant hosting of other people's biometrics.
* Unlocking doors, disarming alarms, payments, sending messages as someone.
* Replacing Home Assistant's device integrations.
* Beat benchmark computer-use agents at pixel clicking.
