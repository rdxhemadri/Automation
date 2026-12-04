# Documentation

Every guide is written to be followed top to bottom, with a check after each
step. If a check fails, stop — the next guide assumes the previous one passed.

## Start here

| You want to… | Read | Time |
|---|---|---|
| deploy it on my own hardware, as the client | [DEPLOYMENT.md](DEPLOYMENT.md) | 45 min |
| see it working with no hardware at all | [DEMO.md](DEMO.md#1-the-90-second-demo) | 2 min |
| install everything, in order | [QUICKSTART.md](QUICKSTART.md) | 30 min |
| install Hermes Agent | [SETUP-HERMES.md](SETUP-HERMES.md) | 10 min |
| pick and wire a model (local or cloud) | [SETUP-LLM.md](SETUP-LLM.md) | 5–20 min |
| connect lights, plugs, scenes | [SETUP-HOME-ASSISTANT.md](SETUP-HOME-ASSISTANT.md) | 20 min |
| describe my people and enrol them | [SETUP-STEWARD.md](SETUP-STEWARD.md) | 10 min |
| install it all in one command, as containers | [SETUP-DOCKER.md](SETUP-DOCKER.md) | 10 min |
| demo it to someone else | [DEMO.md](DEMO.md) | 10 min |
| keep it running after the demo | [OPERATIONS.md](OPERATIONS.md) | 15 min |
| go live safely: shadow, pilot, replay | [DEPLOYMENT.md](DEPLOYMENT.md) §11 | 2 weeks |
| wire it into Home Assistant Assist | [../examples/home-assistant/README.md](../examples/home-assistant/README.md) | 10 min |
| fix something that broke | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | — |
| understand the design before trusting it | [ARCHITECTURE.md](ARCHITECTURE.md), [SECURITY.md](SECURITY.md) | 20 min |
| sell or price it | [COMMERCIAL.md](COMMERCIAL.md) | 15 min |
| maintain or release it | [MAINTAINING.md](MAINTAINING.md) | 10 min |
| prove it on real hardware, for free | [LAB.md](LAB.md) | 20 min |

## Mental model in six lines

1. **Hermes** is the agent: model loop, memory, skills, tools, chat gateways.
2. **Steward** is the layer Hermes does not have: who is here, what they may do,
   and what happened.
3. **One Hermes profile per person** — separate `HERMES_HOME`, so memory,
   sessions and browser profile cannot leak between people.
4. **One Steward daemon per site**, on `127.0.0.1:8790`, the only process that
   holds the Home Assistant token and writes biometrics.
5. **Three MCP servers** (`steward-identity`, `steward-home`, `steward-desktop`)
   are how Hermes reaches Steward. Hermes starts them; they are stateless.
6. **The model is swappable.** Local or cloud, one command: `steward llm`.
7. **Evidence is signed.** With `identity.sources` configured, a signal that is
   not HMAC-signed by a listed sensor is refused and audited.

```
person speaks
   → Hermes profile for that person (SOUL.md says: check identity first)
   → steward-identity MCP   → daemon fuses signals → "confident: arjun"
   → steward-home/desktop   → policy → Home Assistant / their browser profile
   → audit row
```

## Design documents

| Doc | Contents |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | components, request sequence, data model, deployment topologies, failure modes |
| [IDENTITY.md](IDENTITY.md) | signal weights, fusion maths, worked example, enrolment protocol, GDPR/BIPA notes |
| [SECURITY.md](SECURITY.md) | threat model T1–T10, guardrails, data-flow table, what is *not* protected |
| [HERMES-INTEGRATION.md](HERMES-INTEGRATION.md) | exact `mcp_servers` YAML, profile layout, plugin, hooks, gateway routing |
| [RESEARCH.md](RESEARCH.md) | sourced research: Hermes, Home Assistant, computer-use, voice biometrics, what breaks |
| [ROADMAP.md](ROADMAP.md) | what is next, and what is deliberately out of scope |
| [COMMERCIAL.md](COMMERCIAL.md) | packages, pricing anchors, onboarding checklist, consent template |
| [MAINTAINING.md](MAINTAINING.md) | CI, releases, dependency updates, support policy |
| [LAB.md](LAB.md) | free cloud labs: real Home Assistant, real model, real browser, load test |

## Conventions used in the guides

* Commands are shown for all three platforms only where they differ. Windows
  examples use PowerShell and `\`; macOS/Linux use `bash` and `/`.
* `<angle brackets>` are values you replace. Everything else is literal.
* Every guide ends with **Checkpoint** — a command whose output you can compare
  against the expected result in the text.
* Nothing in these guides needs administrator rights on Windows except the
  optional Home Assistant OS virtual machine.
