# Research: what already exists, how people use it, and what breaks

This is the groundwork behind Steward's design. Every claim has a source, and
the "what breaks" section is the reason several obvious designs were rejected.
Research current as of **November 2026**.

---

## 1. The harness: Hermes Agent

[Hermes Agent](https://github.com/NousResearch/hermes-agent) (Nous Research,
MIT) is an autonomous agent harness, not an IDE copilot. The parts that matter
for a commercial product:

| Capability | Detail | Source |
|---|---|---|
| Profiles | Each profile is its own `HERMES_HOME`: config, `.env`, `SOUL.md`, memories, sessions, skills, cron, gateway state. Creating one also creates a shell command (`coder chat`). | [Profiles](https://hermes-agent.nousresearch.com/docs/user-guide/profiles) |
| MCP | stdio and HTTP servers, OAuth, per-server `tools.include`/`exclude`, `env` filtering, lazy start, `identity_header` with `value_from: profile` | [MCP](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp) |
| Plugins | `~/.hermes/plugins/<name>/` with `plugin.yaml` + `register(ctx)`; `ctx.register_tool(name, toolset, schema, handler)` and `ctx.register_hook(event, fn)` | [Plugins](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins) |
| Hooks | Four systems: gateway (`HOOK.yaml` + `handler.py`), plugin hooks, shell hooks in `config.yaml`, outbound signed webhooks | [Hooks](https://hermes-agent.nousresearch.com/docs/user-guide/features/hooks) |
| Gateways | Telegram, Discord, Slack, WhatsApp, Signal, Teams, Email, CLI — one agent, one memory | [Docs](https://hermes-agent.nousresearch.com/docs) |
| Multi-profile gateways | One multiplexing gateway, `gateway.profile_routes` matched by user_id/thread/chat/guild specificity | [Many gateways](https://hermes-agent.nousresearch.com/docs/user-guide/multi-profile-gateways) |
| Execution backends | local, Docker, SSH, Modal, Daytona, Vercel Sandbox, Singularity | [Configuration](https://hermes-agent.nousresearch.com/docs/user-guide/configuration) |
| Scheduling | Built-in cron with delivery to any platform | [README](https://github.com/NousResearch/hermes-agent) |

**Why this is the right harness for the product.** Three properties are hard to
build and easy to buy into: (a) real isolation per profile, so "one person, one
agent" is not a prompt trick; (b) a plugin + hook API, so a vendor can ship
policy and tools without forking; (c) MCP as the integration bus, so the same
tool servers work in Hermes, Claude, Cursor or a customer's own client.

**What Hermes deliberately does not do:** it has no notion of *who* is at the
keyboard. Its `USER.md` memory is per profile, not per human at the machine, and
it has no biometric signals, no presence detection, no per-person policy
engine. That gap is the product.

Note the useful escape hatches: `hermes plugins install mcp-serve` runs Hermes
*as* an MCP server, and `identity_header` can stamp the active profile onto
outbound MCP requests — both are useful for embedding Hermes inside a larger
platform later.

---

## 2. The device plane: Home Assistant

Almost every serious "AI controls my house" deployment uses Home Assistant as
the device plane, for the boring reason that it already knows about thousands of
integrations, pairing flows and radios.

Three integration paths exist, and they point in different directions:

1. **Conversation agent** — add OpenAI/Anthropic/Google/Ollama/llama.cpp as the
   Assist conversation agent, then expose only the entities it may touch.
   Official docs: [AI in Home Assistant](https://www.home-assistant.io/blog/2025/09/11/ai-in-home-assistant),
   [llama.cpp integration](https://www.home-assistant.io/integrations/llama_cpp).
2. **Home Assistant as MCP client** — Assist borrows tools from external MCP
   servers (memory, search, project trackers). SSE only; stdio needs a proxy.
   [MCP client integration](https://www.home-assistant.io/integrations/mcp)
3. **Home Assistant as MCP server** — an outside agent (Claude, ChatGPT, a
   custom agent) reads states and calls services. `/api/mcp`, per-toolset URLs,
   OAuth 2.0 + PKCE, admin account by default.
   [MCP server integration](https://www.home-assistant.io/integrations/mcp_server),
   [developer LLM API](https://developers.home-assistant.io/docs/core/llm)

Real deployments in the wild:

* A writer ran a 9B model (Qwen 3.5) against an HA MCP server and got consistent
  results; the same setup with a 1.7B model **hallucinated entity names and even
  invented integrations**, and a 4B model frequently failed to call tools at all
  ([XDA](https://www.xda-developers.com/i-connected-my-local-llm-to-home-assistant-through-mcp)).
* The follow-up piece is the important one: the model switched off the wrong
  lamps because it interpreted intent loosely, and the author added guardrails
  ([XDA](https://www.xda-developers.com/local-llm-control-home-assistant-automations-wrong-turn-added-guardrails)).
* A Raspberry Pi 5 build watering a garden through ten relays makes the same
  argument: *"wherever it sits, the AI should never get the last word on a
  valve, a lock or a door"* ([The Tinker Zone](https://thetinkerzone.com/home-assistant-ai)).

**Design consequence:** Steward reads state before writing, uses exact entity
ids, maps natural language to a *typed* service call (`map_state_to_service`),
and refuses lock-unlock/alarm-disarm at the policy layer rather than relying on
a model to be careful.

---

## 3. The desktop plane: computer-use agents

Controlling arbitrary apps is the least solved part of the brief. The 2026
consensus is **structure first, pixels second**:

| Project | Approach | Notes |
|---|---|---|
| [Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | Windows UI Automation tree, vision optional | ~21 tools incl. snapshot/click/type/PowerShell/registry; 0.8.8 added a "control gate" that holds back the real mouse and keyboard during a call |
| [agent-desktop](https://github.com/vercel-labs/agent-desktop) | Accessibility tree → JSON with a `ref` per actionable element | Apache-2.0, CLI + C library, no model inside; the loop lives in your agent |
| [Cua Driver](https://github.com/trycua/cua) | Accessibility + screenshots, background input | ~26k stars, MIT, macOS/Windows/Linux, CLI + MCP + SDKs |
| [Agent-S](https://github.com/simular-ai/Agent-S) | Screenshot-driven computer-use agent | macOS/Windows/Linux, plain-English tasks |
| [Peekaboo](https://github.com/steipete/peekaboo) | Deep macOS accessibility toolset | 24 MCP tools, macOS 15+ |

Evidence for the hybrid choice: in the original WebVoyager benchmark the same
agent scored **40.1 % from the accessibility tree alone versus 59.1 % with
vision**, and a 2026 practitioner write-up describes routing per task —
accessibility tree for native apps, CDP for web/Electron, PTY for terminals,
pixels only where nothing else works
([Technically](https://technically.dev/posts/how-do-computer-use-agents-work)).

**Design consequence:** Steward does not reimplement pixel automation. It owns
identity, policy, audit and per-person profiles, and lets the customer plug
Windows-MCP or agent-desktop into Hermes for the long tail of GUI work. The
parts Steward implements itself are the ones with an API: browser profiles,
app launch, OS session, Home Assistant.

---

## 4. Identity: the actual hard problem

### 4.1 Voice

| Model | Facts | Licence |
|---|---|---|
| `speechbrain/spkrec-ecapa-voxceleb` | ECAPA-TDNN, 192-d embedding, **≈0.69 % EER** on VoxCeleb1-O, ~20 MB, CPU-friendly | Apache-2.0 code + weights |
| pyannote `speaker-diarization-3.1` / `community-1` | 18.8 % / 17.0 % DER on AMI; ~2.5 % real-time factor on a V100 (≈1.5 min per audio hour) | MIT code; **HF checkpoints are gated** (accept conditions + token) |
| WeSpeaker (ResNet34/293, CAM++) | Production-oriented r-vectors, ONNX/TensorRT export | Apache-2.0 |
| 3D-Speaker (CAM++, ERes2NetV2) | Strong multilingual SV + diarization recipes | Apache-2.0 |

Sources: [SpeechBrain model card](https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb),
[pyannote.audio](https://github.com/pyannote/pyannote-audio),
[pyannote 3.1 card](https://huggingface.co/pyannote/speaker-diarization-3.1),
[community-1 card](https://huggingface.co/pyannote/speaker-diarization-community-1),
[3D-Speaker](https://github.com/modelscope/3D-Speaker).

**Design consequence:** ECAPA is the default because it is small, permissively
licensed and good enough for *personalisation* in a quiet room. Diarization is
only needed when several people talk at once; that is a later, heavier add-on.
The gated pyannote weights are a commercial trap for a plug-and-play installer,
so they are not on the default path.

### 4.2 Behaviour

The literature is genuinely encouraging and genuinely over-claimed:

* Fridman et al. fused **11 sensors** (keystroke dynamics, mouse movement,
  stylometry) with a parallel binary decision architecture and reported **below
  1 % FAR/FRR after 30 s of activity**, on 67 users over a week
  ([ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0045790614002663)).
* M2auth (2024) fused touch gestures, keystrokes and accelerometer data at the
  decision level: **99.98 % authentication success, EER 0.84 %**, 52
  participants over two months
  ([Springer](https://link.springer.com/article/10.1007/s00521-024-10403-y)).
* BeeHIVE showed that *object interactions* in a smart home (how you use a
  coffee machine, a door) can authenticate with **<1 % of transactions needing
  external approval at 1 % FAR** ([arXiv](https://arxiv.org/html/2202.03845v2)).
* A 2024 scoping review of 122 studies is the necessary cold shower: overall
  study quality was **low** (average 5.5/14) and results rarely replicate
  outside their collection setup
  ([PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC10851515)).

**Design consequence:** behaviour is a **tie-breaker, never an authority**.
Steward caps behaviour-only evidence (`WEAK_EVIDENCE_CAP = 1.6`) so it can rank
candidates but can never produce `confident`, and account switching requires a
strong signal. This is also what stops a roommate's habits from opening your
mail.

### 4.3 The browser is the account

Every "switch to the right YouTube profile" scheme eventually hits the same
wall: Google, Netflix and Spotify have no supported API for "change the signed-in
user of this window". The mechanisms that do exist:

* `--user-data-dir=<path>` — a fully isolated browser state directory.
* `--profile-directory="Profile 2"` — selects a profile *inside* that directory.
* `--profile-email=<email>` — selects an existing profile by address.
* A new `chrome.exe` invocation **hands the request to an already-running
  process**, which keeps its original command line — so `--profile-directory`
  appears to do nothing, and two instances must not share one data directory
  ([Chromium user data dir docs](https://chromium.googlesource.com/chromium/src/+/HEAD/docs/user_data_dir.md),
  [switch list](https://www.itechguides.com/chrome-command-line-arguments-switches-or-flags-list)).

**Design consequence:** one dedicated `--user-data-dir` per person per browser,
created by Steward under `var/browser-profiles/`. The right account is already
signed in because it is a different profile, not because anything rewrote
cookies. No passwords, no token extraction, no cookie database access.

---

## 5. How the pieces are usually stitched together

Patterns that recur across real builds:

1. **Hub-centric device plane, agent outside it.** Home Assistant owns radios and
   devices; the agent speaks HTTP/MCP. Rebuilding device integration is the most
   common way hobby projects die.
2. **MCP as the universal tool bus.** One server per domain (home, desktop,
   accounts) rather than one mega-server; per-server tool filtering is used as a
   security control, not just tidiness.
3. **Presence before identity.** Room-level presence (phone on Wi-Fi, BLE
   beacon, motion sensor) narrows *who could be here*; voice/face then picks
   between the few candidates. Fusing an unbounded candidate set is much harder.
4. **Per-user isolation beats per-user prompting.** The systems that feel
   magical run a separate agent context per person rather than asking one
   context to role-play.
5. **Everything logged.** Every deployment that survived contact with a family
   or an office had an audit trail — people forgive a wrong guess they can
   inspect, not one they cannot.

Steward implements all five, and the last one is why `audit` is a first-class
table rather than log lines.

---

## 6. What breaks in practice

| Failure | Evidence | What Steward does |
|---|---|---|
| Small models hallucinate entity ids and integrations | XDA's 1.7B test invented entities | Read state first; exact ids; typed service mapping; clear "unknown entity" errors |
| The model picks the wrong device from vague language | XDA guardrails piece | One device per call; a `home.scene` abstraction for multi-device intent |
| Weak models fail to call tools | Gemma 3 4B repeatedly skipped MCP tools | Tool surface is small and verb-first; model choice documented as a support boundary |
| Voice prints drift by room/microphone | Diarization/SV benchmarks are close-talk; far-field degrades | Enrol in situ, per-room threshold, `steward doctor` separation check |
| Chrome ignores switches when already running | Chromium docs | Dedicated data dir per person; never reuse the customer's default profile |
| Gated model weights block a commercial installer | pyannote HF conditions | Default to Apache-2.0 ECAPA; gated models are opt-in |
| Shared OS logins make "who is logged in" wrong | Family/office reality | OS session is weighted 1.7, below voice/face, and never sufficient alone |
| Behavioural biometrics overfit their study | 2024 scoping review | Hard cap on behaviour-only evidence |
| Cloud LLM sees household names and device names | Any hosted provider | Data-flow table + local-model path in `docs/SECURITY.md` |
| Replay / TTS spoofing of a voice print | Speaker verification is not liveness | Voice is personalisation; critical actions are hard-denied regardless |
| Prompt injection from a web page reaches the shell | OWASP LLM01 | Plugin hook vetoes catastrophic commands; Steward's own tools cannot reach a shell |

---

## 7. Decisions taken because of this research

| Decision | Instead of | Why |
|---|---|---|
| Identity service outside the LLM | "Remember who I am" in a system prompt | Transcripts are not evidence; prompts drift and leak |
| One Hermes profile per person | One profile, many personas | Real isolation of memory, skills, sessions, credentials |
| Per-person browser profile | Cookie/session surgery | Supported browser behaviour; no credential handling |
| Policy engine with immutable denies | Instructing the model to be careful | Models are persuadable; code is not |
| MCP servers as the only tool surface | A bespoke tool framework | Works with Hermes and any other MCP client |
| ECAPA + local embeddings | Cloud voice API | Privacy, latency, no per-minute cost, resale-friendly licence |
| Behaviour capped as a tie-breaker | Behaviour as a classifier | Literature does not support the stronger claim in homes |
| Delegate GUI automation | Reimplement pixel agents | Windows-MCP/agent-desktop are better funded and maintained |

---

## 8. Open questions to measure before promising numbers

1. **False-accept rate in the actual room**, per microphone, with 3–6 people —
   the only number a client should be quoted.
2. **Time-to-identify** after a person starts speaking (target: <2 s after the
   first sentence).
3. **Profile-switch error rate** — how often the wrong browser profile opens,
   measured on the customer's own usage, not a benchmark.
4. **Cost per household per month** for the hosted-model path versus a local
   9B-class model.
5. **Prompt-injection resistance** of the whole chain (browser content → model →
   tool call), tested with an adversarial page, not assumed.

A pilot with two households and one small office, instrumented with these five
numbers, is worth more than any further feature.
