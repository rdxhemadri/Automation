# What runs where

Steward has three kinds of software, and they do not all fit on the same machine:

1. **The control plane** — the Steward daemon, identity, policy, audit and MCP
   servers. Needs Python (or the container image) and nothing else.
2. **The agent** — Hermes, the model, memory and chat gateways. Needs a model;
   can run on a desk, a server or in a container.
3. **The desktop half** — browser profiles, app launch and microphone capture.
   Needs a real, logged-in desktop session with a screen and a microphone.

<div align="center">
  <img src="assets/platforms.svg" alt="Platform matrix: control plane and Home Assistant work on every platform; browser, app and microphone control need Windows, macOS or a Linux desktop; Docker, WSL2 and cloud cannot open a desktop" width="100%">
  <br>
  <sub>Green works, amber needs a caveat, red cannot work there.</sub>
</div>

Most installation problems come from putting the third kind where it cannot
work. Decide which machine has the screen first.

## 1. Component matrix

| Component | What it does | Windows | macOS | Linux | Docker | WSL2 | VM / cloud |
|---|---|---|---|---|---|---|---|
| Steward daemon | identity, policy, audit, `/v1` API | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| MCP servers (stdio) | tools for the agent, spawned by Hermes | ✅ | ✅ | ✅ | ❌ no Steward package in the Hermes image | ✅ | ✅ |
| MCP servers (HTTP) | same tools over `/mcp/<name>/` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Hermes agent | model loop, memory, skills, gateways | ✅ | ✅ | ✅ | ✅ gateway only | ✅ | ✅ |
| Home Assistant | devices, scenes, sensors | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Browser profile launch | opens a person's signed-in Chrome/Edge | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| App launch / focus | starts and focuses a desktop app | ✅ | ✅ | ✅ | ❌ | ❌ | ❌ |
| Microphone capture | `steward listen` segments speech | ✅ | ✅ | ✅ | ⚠️ USB passthrough only | ⚠️ | ❌ |
| Voice enrolment | matches a WAV file against a person | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Local model (Ollama etc.) | reasoning on your hardware | ✅ | ✅ | ✅ | ✅ on host, reached as `host.docker.internal` | ✅ | ✅ if the VM has enough RAM/VRAM |
| Chat gateway | Telegram/Discord/Slack access | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| System service | start at boot / restart on crash | Task Scheduler | launchd | systemd | `restart: unless-stopped` | systemd | systemd |

Legend: ✅ supported · ⚠️ possible with caveats · ❌ cannot work.

## 2. What each piece is, in one line

* **Daemon** (`steward run`) — one process per site, on `127.0.0.1:8790`. Holds
  the Home Assistant token, writes the database, executes actions. Everything
  else is a client.
* **Identity service** — inside the daemon. Takes signals and produces a person,
  a decision (`confident` / `candidate` / `ambiguous` / `unknown`), a confidence
  and the evidence that produced it.
* **Policy engine** — inside the daemon. Classifies every action and refuses the
  dangerous ones. `IMMUTABLE_DENY` is code, not configuration.
* **MCP servers** — three small adapters the agent calls. They forward to the
  daemon; they never touch a device themselves. stdio on a host, HTTP in a
  container or across machines.
* **Hermes profiles** — one `HERMES_HOME` per person: config, memory, sessions,
  skills, credentials. This is what makes "Arjun's agent" real isolation rather
  than a role-play prompt.
* **Browser profiles** — one `--user-data-dir` per person and browser. The right
  account is right because it is a different profile, not because anything
  rewrote cookies.
* **Plugin** — a small native Hermes plugin whose hooks veto catastrophic shell
  commands and append audit lines. A seatbelt; the policy engine is the guardrail.

## 3. Windows

**Best for:** the family PC, where someone actually sits.

* Install Python 3.12, Hermes (Desktop installer or PowerShell), and Steward in a
  venv. See [QUICKSTART.md](QUICKSTART.md).
* Desktop control works: Chrome/Edge profiles, app launch, focus. Windows 11
  22H2 or later.
* `steward listen` works, but Windows may ask for microphone permission the first
  time. Allow it for the terminal or the Hermes app.
* Keep it running with a Task Scheduler task at logon
  ([OPERATIONS.md](OPERATIONS.md#1-run-as-a-service)). There is no MSI installer.
* Docker Desktop works for the control plane, but a container still cannot open
  your browser. Use the venv path if desktop control is the point.

## 4. macOS

**Best for:** a desk Mac that is always on and has a microphone.

* Requires macOS 13 Ventura or later on Apple Silicon. Hermes itself does not
  support Intel Macs.
* Desktop control works through `open -a` and the console login.
* Grant **Microphone** permission to the terminal (or Hermes app) once, or
  `steward listen` records silence.
* Keep it running with a launchd plist
  ([OPERATIONS.md](OPERATIONS.md#1-run-as-a-service)).
* Docker Desktop works for the control plane only.

## 5. Linux

**Best for:** the always-on mini-PC, home server, or Raspberry Pi 5.

* The control plane, Home Assistant and the gateways run happily headless under
  systemd. A systemd unit ships in `examples/systemd/`.
* Desktop control works only if the machine has a graphical session and a
  display. A headless box will honestly report that it cannot open a browser.
* `steward listen` works with ALSA/PulseAudio; this is the best-tested
  microphone path.
* Docker Engine works; set `STEWARD_UID=$(id -u)` and `STEWARD_GID=$(id -g)` so
  the files in `var/` belong to you.

## 6. Docker

**Best for:** a disposable, updatable control plane, or a machine that should not
have Python installed.

* One image contains the daemon, the CLI and the MCP servers. The Hermes image is
  separate and shares the same volume.
* The whole installation is one volume: `steward.yaml`, `.env`, the SQLite
  database and the Hermes profiles. Back it up and you have backed up Steward.
* **No desktop session and no microphone.** Opening your signed-in Chrome still
  requires Hermes on the machine whose screen people use.
* Works the same on Docker Desktop (Windows/macOS), Linux and WSL2. Full guide:
  [SETUP-DOCKER.md](SETUP-DOCKER.md).

## 7. WSL2

WSL2 is a hosting choice, not a desktop.

* Run the daemon (and Home Assistant/Ollama if you like) inside the distro.
* Run Hermes natively on Windows if you want it to open Chrome.
* Keep the checkout inside the Linux filesystem (`~/steward`), never under
  `/mnt/c`: SQLite over 9p is slow and file ownership gets strange.
* Docker Desktop with WSL2 integration is the simplest route: it publishes
  `127.0.0.1:8790` on Windows as well.

## 8. Virtual machine and cloud

**Best for:** the headless half — identity, hub, audit, gateways.

* Works well: daemon under systemd, Home Assistant, Assist bridge,
  Telegram/Discord/Slack gateways, backup to object storage.
* Never works: opening your signed-in browser, launching desktop apps, a USB
  Zigbee/Z-Wave stick, a microphone.
* Keep every port closed. Reach the loopback API through an SSH tunnel:
  `ssh -L 8790:127.0.0.1:8790 you@vm`.
* Free tiers: GitHub Actions is free but ephemeral; Oracle Always Free, AWS, GCP
  and Azure require card verification. See [LAB.md](LAB.md) for using them to
  test rather than to host.

## 9. Choosing a topology

| Situation | Put here | Result |
|---|---|---|
| One family PC | everything on that PC | full product, including desktop |
| Always-on mini-PC + a laptop | daemon + hub + gateways on the mini-PC; Hermes on the laptop | home works 24/7; desktop control where the screen is |
| Docker on a NAS | daemon + hub in containers; Hermes on a desktop | clean updates; no desktop from the container |
| Small office | one daemon per site; one profile per employee; gateway routing | roughly up to 50 people; no multi-tenant hosting |
| Cloud VM | daemon + hub + gateways | headless only; never expose port 8790 |

One daemon serves one site. That is a security boundary, not a scaling accident.
