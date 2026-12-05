# Documentation

<div align="center">
  <img src="assets/reality.svg" alt="Working, partial and not-built summary of the product" width="100%">
</div>

Every guide is written to be followed top to bottom, with a check after each
step. If a check fails, stop and fix it — the next guide assumes the previous one
passed. Commands are literal; `<angle brackets>` are values you replace.

## Read these four first

| Doc | What it answers | Time |
|---|---|---|
| [PLATFORMS.md](PLATFORMS.md) | what runs on Windows, macOS, Linux, Docker, a VM or the cloud | 5 min |
| [STATUS.md](STATUS.md) | what works, what is partial, what is not built, and how each claim is verified | 10 min |
| [QUICKSTART.md](QUICKSTART.md) | the whole install, in order, with checkpoints | 30 min |
| [ARCHITECTURE.md](ARCHITECTURE.md) | components, data flow, and why the boundaries exist | 10 min |

## Choose your path

| You are… | Start with |
|---|---|
| brand new and want to see it work | [QUICKSTART.md](QUICKSTART.md) §0 (offline demo), then [DEMO.md](DEMO.md) |
| installing on Windows or macOS for desktop control | [SETUP-HERMES.md](SETUP-HERMES.md) → [SETUP-LLM.md](SETUP-LLM.md) → [SETUP-HOME-ASSISTANT.md](SETUP-HOME-ASSISTANT.md) (optional) → [SETUP-STEWARD.md](SETUP-STEWARD.md) |
| installing with Docker | [SETUP-DOCKER.md](SETUP-DOCKER.md) |
| deploying for a client | [DEPLOYMENT.md](DEPLOYMENT.md) |
| keeping it running | [OPERATIONS.md](OPERATIONS.md) |
| fixing something | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| reviewing the security claims | [SECURITY.md](SECURITY.md) |
| understanding identity accuracy | [IDENTITY.md](IDENTITY.md) |
| wiring Hermes by hand | [HERMES-INTEGRATION.md](HERMES-INTEGRATION.md) |
| testing without hardware | [LAB.md](LAB.md) |
| selling, pricing or reselling | [COMMERCIAL.md](COMMERCIAL.md) |
| maintaining the repository | [MAINTAINING.md](MAINTAINING.md) |
| knowing what comes next | [ROADMAP.md](ROADMAP.md) |
| reading the research behind the design | [RESEARCH.md](RESEARCH.md) |

## The mental model in six lines

1. **Hermes** is the agent: model loop, memory, skills, tools, chat gateways.
2. **Steward** is the layer Hermes lacks: who is here, what they may do, what
   happened.
3. **One Hermes profile per person** — a separate `HERMES_HOME`, so memory,
   sessions and credentials do not leak between people.
4. **One daemon per site**, on `127.0.0.1:8790`; it is the only process holding
   the Home Assistant token and writing biometrics.
5. **Three MCP servers** (`identity`, `home`, `desktop`) are how the agent reaches
   Steward. They are stateless; the daemon does the work.
6. **The model is swappable** — local or cloud, one command: `steward llm`.

```
person speaks / phone appears / OS login
   → Steward fuses the evidence → "confident: arjun"
   → Hermes profile for Arjun → model calls a tool
   → steward-home / steward-desktop → policy → device / browser / app
   → audit row, including refusals
```

## Conventions

* Commands are shown for all platforms only where they differ. Windows examples
  use PowerShell and `\`; macOS/Linux use `bash` and `/`.
* Every guide ends with **Checkpoint** — a command whose output you can compare
  against the expected result in the text.
* Nothing here needs administrator rights on Windows except the optional Home
  Assistant OS virtual machine and the Task Scheduler service.
* Secrets live in `.env` (git-ignored). `steward.yaml` holds everything else and
  is safe to share.

## Design documents

| Doc | Contents |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | components, request sequence, data model, deployment topologies, failure modes |
| [IDENTITY.md](IDENTITY.md) | signal weights, fusion maths, worked example, enrolment protocol, privacy notes |
| [SECURITY.md](SECURITY.md) | threat model, guardrails, data-flow table, what is not protected |
| [HERMES-INTEGRATION.md](HERMES-INTEGRATION.md) | exact `mcp_servers` YAML, profile layout, plugin, hooks, gateway routing |
| [RESEARCH.md](RESEARCH.md) | sourced research: Hermes, Home Assistant, computer use, voice biometrics, what breaks |
| [ROADMAP.md](ROADMAP.md) | what is next, and what is deliberately out of scope |
| [COMMERCIAL.md](COMMERCIAL.md) | packages, pricing anchors, onboarding checklist, consent template |
| [MAINTAINING.md](MAINTAINING.md) | CI, releases, dependency updates, support policy |
| [LAB.md](LAB.md) | free cloud labs: real Home Assistant, real model, real browser, load test |
