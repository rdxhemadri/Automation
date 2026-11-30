# Changelog

All notable changes to Steward. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/); versions are 0.x until the
plugin and MCP surfaces stop moving.

## [0.2.0] — 2026-11-29

Setup is now a product surface, not an afterthought.

### Added

* **Per-layer setup guides**: `docs/QUICKSTART.md`, `docs/SETUP-HERMES.md`,
  `docs/SETUP-LLM.md`, `docs/SETUP-HOME-ASSISTANT.md`, `docs/SETUP-STEWARD.md`,
  with a checkpoint after every step.
* **`docs/DEMO.md`** — a 90-second no-hardware demo, a 10-minute full local demo
  with transcript, and a 5-minute buyer walkthrough.
* **`docs/OPERATIONS.md`** — run as a service on Windows/macOS/Linux/Docker,
  health checks, backup/restore, upgrades, token rotation, audit queries.
* **`docs/TROUBLESHOOTING.md`** — organised by layer, because failures stack in
  that order.
* **`docs/README.md`** and a rewritten root `README.md` with a 90-second demo,
  requirements, an install table and an honest status section.
* **`steward demo`** — simulates identity, exercises four tool calls against a
  fake hub, and shows the policy layer refusing an unlock. No hardware, no
  network, no side effects.
* **`steward llm`** — switch provider/model across every profile in one command.
* **`examples/`** — copy-paste Ollama and OpenRouter model blocks, an HA compose
  file, the HA `demo:` snippet, and a systemd unit.
* New tests for the local model block, profile `.env` key copying and explicit
  model switching.

### Fixed

* **Local models were unusable from `steward init`.** It wrote
  `model.provider: ollama` (correct, an alias for `custom`) but no `base_url`,
  so Hermes had nowhere to send requests. It now writes `base_url` and
  `context_length` for Ollama, LM Studio and vLLM.
* **Model id key.** `steward init` wrote `model.model`; Hermes documents
  `model.default` (with `model` as a legacy alias). It now writes `default` and
  removes the legacy key when switching, so the two cannot disagree.
* **Profiles created without an API key.** A profile is a separate
  `HERMES_HOME`, so a key in `~/.hermes/.env` is invisible to it; `steward init`
  now copies the chosen provider key into each profile's `.env`.
* **`steward doctor` did not check the model** even though the guide says to.
  It now reads the resolved `model:` block, probes a local endpoint's
  `/v1/models`, checks the cloud key's presence, verifies the three MCP servers
  are registered and pings the daemon.
* `.env.example` documents the model-choice variables and both local endpoints.

## [0.1.0] — 2026-11-29

Initial implementation.

* Identity service: log-odds fusion with recency decay and rival normalisation,
  behaviour priors, optional ECAPA-TDNN voice embeddings, SQLite store.
* Policy engine: risk table, immutable denies, guests, quiet hours, human
  confirmation, identity gating.
* Adapters: Home Assistant REST, per-person Chrome/Edge data dirs, OS session,
  app launcher.
* Three stdio MCP servers (`steward-identity`, `steward-home`,
  `steward-desktop`) and a native Hermes plugin with tool-call hooks.
* One Hermes profile per person, with generated `SOUL.md` and merged
  `mcp_servers`.
* Local daemon on `127.0.0.1:8790` with bearer auth and an audit trail.
* Research, architecture, identity, security and commercial documents.
