# Changelog

All notable changes to Steward. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/); versions are 0.x until the
plugin and MCP surfaces stop moving.

## [Unreleased] — documentation and honesty pass

The guides described the product to an expert who already knew what worked. They
now describe it to a first-time user and to a client deciding whether to buy it:
one plain-language overview, one platform matrix, one reality page, and shorter
per-layer guides that do not repeat each other.

### Added

* **`docs/PLATFORMS.md`** — what each component does and whether it runs on
  Windows, macOS, Linux, Docker, WSL2, a VM or a cloud host, plus topology
  choices and the reason a container cannot open a desktop browser.
* **`docs/STATUS.md`** — the authoritative reality list: working, partial and not
  built, with how each claim is verified and what only the customer's site can
  prove.
* **Generated infographics** in the README and the guides: a platform support
  matrix (`platforms.svg`), an install-path decision diagram
  (`install-paths.svg`), the first-run ribbon (`first-run.svg`) and the
  working/partial/not-built split (`reality.svg`). They come from
  `tools/make_figures.py`, so CI fails if they drift from the text they explain.
* The demo guide now shows the captured figure, with the plain transcript kept
  behind a `<details>` block rather than filling the page.

### Changed

* README rewritten around what the product is, what works on which system, an
  honest status table, and two clearly separated install paths.
* QUICKSTART, SETUP-DOCKER, SETUP-STEWARD and DEPLOYMENT cut down and made
  sequential, each ending in a checkpoint. Default PATH is Docker for headless
  installs and the venv for desktop control.
* `docs/README.md` is now a reading index with paths for a beginner, an operator
  and a client, instead of a list of 20 equal documents.
* Removed `docs/SETUP.md`, which duplicated the index with no extra content.

### Fixed

* **The `face` claim.** The docs, the example comments and a commercial table
  described an optional InsightFace matcher that does not exist in `src/`, and
  `pip install -e ".[face]"` installed dependencies nothing used. The `face`
  signal kind and weight stay (a custom sensor may post one); the unused extra
  is gone and the docs say there is no built-in recogniser.
* **Hermes platform requirements.** macOS is Apple Silicon only and Windows 11
  22H2+ is required, matching Hermes' own installation guide.
* **Home Assistant MCP history.** The built-in MCP server arrived in HA 2025.2,
  not 2026.10; 2026.10 added the one-click card. The guide no longer dates it
  incorrectly or implies header auth is the documented client path.
* **Stale status numbers.** The README claimed 233 tests; the suite now reports
  251. The Roadmap claimed 0.3.0; it is rewritten for 0.5.2.
* **`tools/onboard_check.py` could test the wrong binary.** It used the first
  `steward` on PATH, so a stale install in `~/.local/bin` made the documented
  first run fail. It now prefers the console script beside the running
  interpreter.

## [0.5.2] — 2026-12-04

The one command installed both halves, but a key with its own endpoint still
could not work: `steward init` threw the endpoint away for any cloud provider,
so an OpenAI-compatible gateway was ignored and the requests went to the vendor.
The install now carries the endpoint end to end.

### Fixed

* **A named base URL was discarded for a cloud provider.** `STEWARD_LLM_BASE_URL`
  (or `--base-url`) was only honoured for local models; with `OPENAI_API_KEY`
  set, `steward init` cleared it and wrote a model block with no `base_url`, so
  a key served by a gateway, proxy or self-hosted endpoint never reached the
  model. An endpoint the caller names is now kept for every provider, and a
  leftover *local default* is still dropped, so a cloud key cannot inherit
  `127.0.0.1`. `steward llm --provider …` keeps the configured endpoint too when
  the provider does not change.
* **The installer's model endpoint is no longer local-only.** It passed no
  endpoint at all, or the Ollama default, regardless of the key. It now forwards
  `STEWARD_LLM_BASE_URL` (and `OPENAI_BASE_URL`), and only falls back to
  `OLLAMA_HOST` when that is what is configured.
* **The local default pointed inside the container.** With no endpoint named and
  a local provider, `steward init` wrote `http://127.0.0.1:11434/v1`; inside a
  container that is the container. A loopback endpoint is now rewritten to
  `host.docker.internal` when init runs in a container, and both compose and the
  one-command script pass `--add-host host.docker.internal:host-gateway` so the
  name resolves on Linux as well as on Docker Desktop.
* **The agent's model key lived only in the container environment.** A profile's
  own `.env` (a separate `HERMES_HOME`) had the daemon token but not the LLM
  key, so an agent recreated without `-e` had no model key. `steward init` now
  copies the provider's key from the environment into `.env` and every profile.
* **The example hub URL followed an install that has no hub.** `.env` is written
  from the shipped example, which carries `HA_URL=http://homeassistant.local:8123`;
  with no token, every home tool call waited for that host to time out. The
  placeholder is cleared when no token is configured.
* **Re-running the one-command install could fail on the agent container.** It
  shares Steward's network namespace, so Docker will not remove Steward while
  the agent holds it; the script now removes the agent first.
* **`.env` was sourced as shell by the container entrypoint.** One malformed or
  template line would stop the daemon from starting on the next boot, and a
  value containing `$` was expanded. The file is now parsed as `KEY=VALUE`.
* The one-command install verifies more than the daemon: it fails unless the
  default profile has a model and three MCP servers, at least one person profile
  exists, and each profile's `.env` carries the daemon token.

## [0.5.1] — 2026-12-04

The one command installed both halves, but only one of them worked: the agent
started with three failed MCP servers and no tools. It now has the tools, the
model and a working local endpoint on the same volume.

### Fixed

* **The agent container had no Steward tools.** Every profile pointed Hermes at
  `python -m steward.mcp.identity`, and the `nousresearch/hermes-agent` image
  has no Steward package — so the servers failed to start and the household
  agent answered with no tools at all. The daemon now serves the same three
  servers over Streamable HTTP at `/mcp/identity/`, `/mcp/home/` and
  `/mcp/desktop/` (bearer-token checked, same token as `/v1/*`), and
  `STEWARD_MCP_TRANSPORT=http` — set by the image and by compose — makes
  `steward init` write those URLs into every profile instead of a command.
  Host installs keep stdio; nothing changes for them. `steward doctor` says
  `3 servers over http` or `3 stdio servers`.
* **`steward init` ignored `STEWARD_LLM_PROVIDER`/`MODEL` from a container.**
  It read only `.env`, which is the file the first start is about to write, so a
  compose file that named a provider silently got the Ollama default. The
  process environment is read too.
* **The local-model path pointed inside the agent container.** `steward init`
  wrote `http://127.0.0.1:11434/v1`, which in `steward-hermes` is the agent
  itself. The one-command install now defaults `STEWARD_LLM_BASE_URL` to the
  host (`host.docker.internal:11434/v1`); a cloud key ignores it.
* **`steward apply` reported no drift after a transport switch.** It compares
  server names, so a profile still holding the stdio form looked healthy. It now
  reports and repairs `mcp server(s) on the other transport`.

### Added

* The one-command install asks the MCP endpoint a real `initialize` request with
  the real token after the containers start, and fails loudly if it is not
  answered — the check that was missing while the agent had 0 tools.
* It also says so when no chat token is set: `gateway run` has no channel then,
  and the terminal command is the one that does.
* `STEWARD_MCP_TRANSPORT` is documented in `.env.example`, and the Docker path's
  two commands (install, then chat) are written out in README, QUICKSTART and
  SETUP-DOCKER.

### Tests

245 tests. New: the HTTP endpoint refuses a request without the token, all three
servers answer the MCP handshake on a real socket, `tools/list` returns
`who_is_here`, and the generated block switches transport without keeping two
ways to reach one server.

## [0.5.0] — 2026-12-04

One command now installs both halves: the control plane *and* the Hermes agent,
on one volume, with the profiles, skills, memory and plugin already in place.

### Added

* **`scripts/install_container.sh`** — the one command `SETUP-DOCKER.md` now
  gives a client: it pulls `ghcr.io/rdxhemadri/steward-agent`, creates the
  volume and the network, starts Steward, waits for its health check (the
  entrypoint runs `steward init --yes` on first start), then starts
  `nousresearch/hermes-agent` on the same volume. Nothing has to be cloned and
  there is no second step; `--no-hermes` keeps the control plane alone, and
  every flag also has an environment variable so a single line can carry the
  model key and the hub.
* **The Hermes container is part of the default install.** `docker compose up
  -d` starts `steward` and `steward-hermes`; the `hermes` profile gate is
  gone, and the agent shares Steward's network namespace so the profile's own
  `http://127.0.0.1:8790` MCP URL is correct inside it. `docker compose up -d
  steward` starts only the control plane.
* `steward init` also writes the default profile's `.env`, so `hermes chat`
  on the host and the `steward-hermes` container read the same daemon token
  the per-person profiles do instead of connecting with an empty one. The model
  key is passed to the agent's container through its environment, where the
  agent reads it itself.
* The `hermes` compose service and the one-command script pass the model keys
  (and an optional chat-platform token) to the agent container.
* Docker CI runs `scripts/install_container.sh` against the image it built,
  with the Hermes container off, so the documented one command is exercised
  on every change.

## [0.4.0] — 2026-12-04

One command, no empty profile. The container sets itself up, and every profile
it writes already knows the house, the tools and the rules.

### Added

* **Prebuilt Hermes context** — `steward init` now also writes
  `<profile>/memories/MEMORY.md` and `USER.md`: the site, the daemon URL, the
  tool list, the hard denies and the five links `steward doctor` checks, plus the
  person's role, apps and account labels. Written only when missing, so what the
  agent has learned is never erased by a re-run.
* **Prebuilt skills** — three curated skills ship in the wheel
  (`house-devices`, `personal-accounts`, `who-is-here`) and are installed into
  every profile's `skills/`, so a fresh install knows *how* to work here before
  its first turn instead of rediscovering it.
* **Zero-touch container** — the image runs `steward init --yes` itself on the
  first `steward run` when `/data/steward.yaml` is missing. Pull, run with a
  volume and a model key; there is no second command.
* `steward init --yes` detects the provider from whichever key is in the
  environment (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, …) instead of defaulting
  to Ollama, and accepts `STEWARD_HA_URL`/`STEWARD_HA_TOKEN` so a compose file
  needs no renaming.
* `docker-compose.yml` passes the common model keys and both hub spellings
  through from a repo-root `.env`.

### Fixed

* **The image a client can actually pull.** GHCR fixes a package's visibility
  when it is created, and `ghcr.io/rdxhemadri/steward` was created while the
  repository was private, so it stayed private even after the repository was
  made public. The image is now published as
  `ghcr.io/rdxhemadri/steward-agent`, which was first pushed from a public
  repository, and `scripts/check_registry.py` proves an anonymous pull works.
* The `Platforms` workflow cancelled a queued macOS job when a manual run and a
  push overlapped: they are separate concurrency groups now.
* A container with no config started with a daemon that could not chat; the
  first run wrote nothing, and the next start failed. It bootstraps instead.

### Changed

* Docker CI proves the one-command path: boot with only a model key, then assert
  the config, the token, the profile, its skills and its memory exist.

## [0.3.0] — 2026-12-03

Operator completeness. The twelve ranked next steps are shipped as commands:
every claim the docs make now has something that measures or enforces it.

### Added

* **`steward pilot`** — the five numbers in `docs/RESEARCH.md` §8 (false accepts,
time to identify, profile-switch errors, refusals vs. carried out, cost per day)
from the audit and ledger tables, as Markdown or JSON. Under 20 confident
decisions it prints "not enough data for a quote" instead of a rate.
* **Signal provenance** — per-source HMAC keys, a source allowlist, per-kind
maximum age, a future-clock guard and single-use nonces. A refused signal is
audited. `steward signal-key` generates the key and the YAML;
`steward signal` signs and sends one.
* **`steward replay`** — re-fuses a recorded window with overridden thresholds
against the evidence that existed at each decision, and prints the flips.
Never writes to the live config; there is no `--apply`.
* **Home Assistant Assist bridge** — `steward assist` speaks HA's conversation
contract, plus a reference conversation agent in
`examples/home-assistant/custom_components/`.
* **Adversarial corpus** — 16 hostile cases (injection text, forged
confirmation, aliased and malformed verbs, guest/member escalation, identity
gate) driven through the real executor, asserting a refusal **and** an audit row.
`steward redteam`, and in CI via `tests/test_adversarial.py`.
* **Microphone gateway** — `steward listen`: energy VAD, bounded in-memory queue,
base64 audio straight to the daemon, no clip ever written to disk. File mode
works without extra dependencies; live capture uses the new `[listen]` extra.
* **`steward shadow`** — the whole chain in observe-only mode, audited as
`shadow`, with a report of what would have run, what would have asked, and what
was refused.
* **`steward apply`** — desired-state drift between `steward.yaml` and the
profiles on disk (missing MCP servers, edited `SOUL.md`, stale token, missing
browser directories, orphan profiles, model drift), and repair of the fixable
part only.
* **Privacy lifecycle** — `steward privacy export|delete|policy`: a subject-access
JSON export that deliberately omits embedding vectors, deletion that keeps the
audit trail under a pseudonym, and a retention document generated from the live
configuration.
* **Local UI** — `steward ui` serves three screens on loopback: identity with the
evidence table, the audit log, and an "It's me" button that is now the only
human confirmation path in the product.
* **Cost and latency ledger** — `POST /v1/usage`, `steward cost`, per-day and
per-person totals, p50/p95 latency, a monthly projection, and a cap that
`steward cost --enforce` turns into a move to the local model.
* **`steward doctor --json`** and new doctor lines for provenance and budget.
* `scripts/check_registry.py` and `scripts/publish_public.sh`, plus a weekly
`release-audit` workflow that performs an anonymous `docker pull` the way a
client would.

### Changed

* **Compose builds locally by default** (`steward:local`). `docker compose up -d`
now works on a fresh clone with no registry credentials; the published image is
opt-in via `STEWARD_IMAGE=… --pull always`.
* **Action names are normalised and validated.** Capitalised, padded or
zero-width variants are refused as malformed before the deny list is consulted,
so `Home.Lock.Unlock` can never become an unclassified verb.
* **The identity gate refuses contradictions.** A caller-supplied `person_id`
that disagrees with a confident estimate can no longer authorise an
account switch for someone else.

### Fixed

Found by walking the guides as a first-time user would (a clean clone, an empty
`HOME`, no Hermes, no hub, no microphone):

* **`steward run` now loads `.env`.** It previously read only the process
environment, so the token `steward init` had just written was invisible: every
`/v1/*` request returned 503 and the UI could never connect. `run`, `ui`,
`assist` and `shadow` load the file; a real environment variable still wins.
* **`steward apply --plan` is a real flag.** README, the Makefile, the pilot
report and the generated retention policy all told the reader to run it, and
argparse rejected it.
* **`steward ui` no longer fights `steward run` for port 8790.** The documented
two-terminal flow detected nothing and failed to bind; it now finds the live
daemon, prints the URL and exits 0. It also crashed with `TypeError` on its own
progress line, which the new test covers.
* **`steward redteam` audits into a throwaway database.** Its synthetic
confirmations were counted as real traffic, so the first `steward pilot` on a
fresh install reported 15% false accepts and 100% profile-switch errors.
* **`install.sh` reads the terminal for `init`.** Under `curl … | bash` it saw
EOF and silently accepted every default.
* **Doctor separates "missing for `hermes chat`" from "optional integration"**,
instead of calling a missing Hermes an optional extra.
* Docs: no guide tells a stranger to `docker pull` the still-private image;
QUICKSTART builds locally like README and DEPLOYMENT already did; the UI says
which `.env` to read the token from; troubleshooting covers `python3-venv`.

### Tests

233 tests (104 new), covering provenance and replay, the pilot arithmetic, shadow
mode, reconcile, privacy, the ledger, the VAD, the Assist contract, the UI shell
and the adversarial corpus. `tests/test_docs.py` additionally treats the guides
as an executable contract (every documented command and flag parses, every
relative link resolves, versions agree), and `tools/onboard_check.py` walks the
documented first run in CI from a fresh clone.

## [Unreleased]

A container install that is the same on Windows, macOS, Linux and WSL2, and the
radio bug the new lab found.

### Added

* **A Docker install path** ([SETUP-DOCKER.md](docs/SETUP-DOCKER.md)). One image,
one `var/` volume holding the config, the SQLite database and the Hermes
profiles. `steward init` runs inside the container, the entrypoint loads
`/data/.env` so compose needs no env file, and it remaps the container user to
`STEWARD_UID`/`STEWARD_GID` so the host can read and delete everything it wrote.
Multi-stage build (wheels, no compiler at runtime), non-root, `HEALTHCHECK` on
`/healthz`, OCI labels, `.dockerignore` that keeps secrets and state out. The
optional `hermes` compose profile runs the harness against the same directory.
* **`docker.yml`**: builds the image, uses it as the docs say to (`init` inside
the container, daemon healthy, `401` without the token, volume files owned by the
caller, image under 400 MiB), and publishes to GHCR on `main` and tags.
* `Makefile`: `docker-build`, `docker-init`, `docker-up`, `docker-check`.

### Fixed

* **The radio bridge published nothing on a real broker.** `on_connect` tested
`reason_code != 0`, and paho 2.x passes a `ReasonCode` that never compares equal
to an int — so a clean CONNACK looked like a refusal, the bridge returned before
subscribing, and every discovery message was skipped. The stub passed `0`, so the
unit test agreed with the bug. A fake `ReasonCode` with an `is_failure` flag now
covers both branches.
* **The simulated radio devices had doubled entity ids.** A device name plus an
  entity name made Home Assistant serve `light.hall_lamp_hall_lamp`, so the lab
  reported a missing device while the hub had it all along. Discovery payloads
  now set `default_entity_id`, and the test prints what the hub actually has when
  a device does not appear.
* **Identity read the whole signal window on every request.** Fusion now takes
only the newest `identity.max_signals` rows (default 500) out of the 15-minute
window, which stops throughput decaying as the table fills.
* **Steady load degraded the daemon.** The soak run showed 126 → 24 req/s and
p95 136 → 804 ms over 25 minutes; the window scan above was the cause.

## [0.2.3] — 2026-11-30

A lab that tests the thing clients actually care about, and the concurrency bug
it found on its first run.

### Fixed

* **The daemon lost 2.75 % of requests under concurrent load.** One sqlite3
  connection was shared between FastAPI's threadpool and background threads;
  `check_same_thread=False` silences Python's check, not the C library's, so
  concurrent statements raised `InterfaceError: bad parameter or other API
  misuse` and answered HTTP 500. Statements now take a lock and fetch inside it
  (`db.Connection`), with `busy_timeout` for cross-process contention. Same load:
  22 → 257 req/s, p95 1,303 → 87 ms, 43 errors → 0. A regression test hammers one
  connection from eight threads.

### Added

* **`scripts/stress.py`** — stdlib load generator with a realistic request mix,
  p50/p95/p99, error accounting and `--max-p95` thresholds. It is what found the
  bug above.
* **A real-stack suite** (`tests/integration/`): a genuine Home Assistant image
  with the `demo:` house, real service calls that change real state, a refused
  unlock checked against the hub instead of the daemon, two real Chrome profiles
  under Xvfb, and an MCP `who_is_here` call through a real daemon. Skipped unless
  `STEWARD_INTEGRATION=1`; never part of the default run.
* **`deploy/lab/`** — a disposable lab: Home Assistant plus optional Ollama, one
  command. **`scripts/ha_bootstrap.py`** completes Home Assistant's onboarding
  and mints a token without a browser, which is what makes the hub testable in
  CI at all.
* **`.github/workflows/integration.yml`** — runs the whole real stack on a free
  GitHub runner, on demand and weekly, so upstream Home Assistant drift shows up
  as a red build instead of a client complaint.
* **`docs/LAB.md`** — the free cloud options that work (GitHub runners, Oracle
  Always Free, Colab for the voice path), what each proves, and what none of them
  can replace.
* `tools/mcp_client.py` — one small MCP client, used by the smoke test and the
  integration suite, so both speak the protocol the same way.

## [0.2.2] — 2026-11-30

Tools that shipped but could never run, and a README that showed its architecture
as ASCII art.

### Fixed

* **Two shipped tools were unreachable.** `desktop.open_service` and
  `desktop.focus_app` were missing from `RISK_TABLE`, so the policy engine treated
  them as unknown → HIGH risk → "needs human confirmation", which an MCP call can
  never supply. `focus_window` was dead as a result. Both are now LOW risk, with a
  test that fails if a dispatched action is left unclassified.
* **Quiet hours blocked read-only actions.** Asking "is the door locked?" at 2 a.m.
  was refused. Quiet hours now gate side effects only.
* **Audit retention was documented but never enforced.** `db.enforce_retention`
  runs on daemon startup: signals older than twice the fusion window and audit
  rows older than `server.audit_retention_days` (default 90) are deleted.
* **`steward demo` wrote into the site database.** It now uses a throwaway
  database unless one is named, so it leaves no audit rows behind, creates no
  browser profile directory, and prints the same numbers on every run.
* `steward/hermes/plugin/tools.py` used `urllib.parse.quote` without importing
  `urllib.parse`; it worked only because `urllib.request` imports it as a side
  effect.
* **`/v1/people` exposed every person's account labels to any caller with the
  token.** Labels are now returned only for the identified person; for everyone
  else the keys come back as `hidden`, which is all an agent needs to pick a
  profile. `person_profile` defaults to `self`.
* Removed `policy.confirmation_token`, which looked like a feature and was never
  redeemable. Confirmation is the `confirmed` flag from a human surface, as
  `SECURITY.md` already states.

### Added

* **`tools/make_figures.py`** — generates `architecture.svg`, `fusion.svg`,
  `risk-matrix.svg` and `demo.svg` from the code itself (real decay curve, real
  risk table, real `steward demo` output). CI fails if `docs/assets` is stale.
* **`tools/smoke.py`** — starts the real daemon on a free port, checks auth,
  signal ingest, a refusal, the audit trail, then speaks MCP over stdio to all
  three servers and asks for their tool lists. 13 checks, no hardware, no network.
* CI workflow (now pushed), figures check, and lint coverage for `tools/`.

### Changed

* README rewritten around the generated figures: badges, a real demo capture, the
  architecture, the risk matrix and the fusion maths instead of a text diagram.
* `docs/OPERATIONS.md` pointed at `policy.audit_retention_days`, which does not
  exist; the key is `server.audit_retention_days` and it is now enforced.
* `docs/ARCHITECTURE.md` replaces its ASCII sketch with the figure plus a numbered
  request sequence; `IDENTITY.md` and `SECURITY.md` embed their relevant figure.

## [0.2.1] — 2026-11-30

The repository is now something a stranger can clone, run and maintain.

### Fixed

* **`steward demo` crashed on a fresh clone.** It needed a `steward.yaml` that
  only `steward init` writes, so the first command the README promises ended in
  a traceback. Read-only commands (`demo`, `simulate`, `who`) now fall back to
  the shipped example site; `steward act` deliberately does not, so a real side
  effect can never run against demo people.
* **Configuration mistakes print a message, not a stack trace.** `steward <cmd>`
  catches `ConfigError` and exits 2 with the reason.
* **Missing `.env.example`.** `steward init` copied a file that did not exist,
  so every variable it documents was invented fresh each time. The file is now
  in the repository and in the wheel.
* **Local model blocks did not declare their wire format.** They now set
  `api_mode: chat_completions`, which is what Ollama, LM Studio, vLLM and
  llama.cpp actually serve; switching back to a cloud provider removes it.

### Added

* **CI** (`.github/workflows/ci.yml`): ruff, the test suite on Python
  3.10/3.12/3.13, an offline `steward demo` smoke test in an empty directory,
   `steward doctor` against the example site, a wheel content check and a
  Docker build.
* **`.gitignore`** — bytecode, virtualenvs, `steward.yaml`, `.env`, `var/` and
  per-person browser profiles are no longer candidates for a commit.
* **Dependabot** for pip and GitHub Actions.
* **`docs/MAINTAINING.md`** — branch protection, release steps, version bumps,
  support policy and the monthly checklist.

### Changed

* `install.sh`, `install.ps1`, `README.md` and `docs/QUICKSTART.md` clone the
  real repository instead of `github.com/<you>/steward`.
* `pyproject.toml` gained `[project.urls]`.
* The daemon uses a FastAPI lifespan handler instead of the deprecated
  `@app.on_event("startup")`.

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
