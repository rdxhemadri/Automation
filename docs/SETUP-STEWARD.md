# Set up Steward (host install)

This is the Python install, the one that supports desktop control. It assumes
Hermes already answers a plain chat ([SETUP-HERMES.md](SETUP-HERMES.md)) and a
model is configured ([SETUP-LLM.md](SETUP-LLM.md)). Home Assistant is optional.

<div align="center">
  <img src="assets/install-paths.svg" alt="Host install is the path that gives browser, app and microphone control" width="100%">
</div>

If you only need the headless half, the container install is shorter:
[SETUP-DOCKER.md](SETUP-DOCKER.md).

---

## 1. Install

```bash
git clone https://github.com/rdxhemadri/Automation.git
cd Automation

python -m venv .venv
.venv\Scripts\activate                # Windows (PowerShell: .venv\Scripts\Activate.ps1)
# source .venv/bin/activate           # macOS / Linux

pip install -e .                      # core: identity, policy, tools
pip install -e ".[voice]"             # + speaker identification (~2 GB of torch)
pip install -e ".[listen]"            # + live microphone capture
```

`[voice]` and `[listen]` are optional. Without them, identity still works from
device presence, the OS session and behaviour; it caps at `candidate` and asks
before switching an account.

**Checkpoint:**

```bash
steward --version
steward --help
```

## 2. Describe your site and people

`steward init` creates `steward.yaml` from the shipped example if it is missing.
This is the only file a customer edits:

```yaml
version: 1
site:
  name: "Rao Residence"
  kind: home                  # home | office
  timezone: "Asia/Kolkata"
  areas: [living_room, study, kitchen, bedroom]

identity:
  half_life_seconds: 90       # evidence fades; two half-lives = 25% weight
  require_strong_signal: true # habits alone can never reach "confident"

policy:
  quiet_hours: { start: "23:00", end: "06:30" }
  hard_deny:                  # cannot be relaxed by a prompt; code adds more
    - home.lock.unlock
    - home.alarm.disarm
    - home.camera.disable
    - finance.*
    - credentials.*
    - system.shell
  allow_guests: false

home_assistant:
  enabled: true
  scenes:
    movie: scene.movie

people:
  - id: arjun                 # lowercase, stable, used in paths and profiles
    name: Arjun
    role: owner               # exactly one owner required
    os_users: [arjun]         # Windows: the part after DOMAIN\ in `whoami`
    browser_profiles:
      chrome: "Profile 1"     # label only; Steward uses its own data dir
    accounts:
      youtube: arjun@example.com
      spotify: arjun
    devices: [phone:arjun-iphone]   # tokens your presence sensor posts
    apps: [Code, Spotify, Notion]
```

Rules that save time later:

* `id` becomes the Hermes profile name. Do not rename it after enrolment —
  memories and the voice print stay with the old profile.
* Exactly one `role: owner`. Only an owner can confirm critical actions.
* `os_users` are login names, not display names. Windows `whoami` prints
  `domain\name`; use `name`.
* `browser_profiles` values are labels for humans. Steward creates
  `var/browser-profiles/<id>/<app>` and passes it as `--user-data-dir`, so your
  main Chrome profile is never touched.
* `devices` are opaque strings. Whatever your phone, watch or BLE sensor posts to
  `POST /v1/signals` as `source` can be matched here. There is no built-in
  presence adapter; a Home Assistant automation or a small script is the sensor.
* The shipped example uses `arjun`, `priya` and `guest` so the demo matches the
  docs. Rename them for a real install.

## 3. Guided setup

```bash
steward init
```

It asks only what it cannot derive: the model (provider, model id, and a key or a
local endpoint), then optionally the Home Assistant URL and token. It writes,
idempotently:

| Artefact | Path |
|---|---|
| secrets and model choice | `.env` (`STEWARD_TOKEN` generated with `secrets.token_urlsafe(32)`) |
| one profile per person | `~/.hermes/profiles/<id>/` — `config.yaml`, `SOUL.md`, `.env`, memories, skills |
| MCP registrations | in every profile **and** the default `~/.hermes/config.yaml` |
| native plugin | `~/.hermes/plugins/steward/` |
| profile alias | created with `hermes profile create` when Hermes is on `PATH` |

Useful flags: `--llm`, `--model`, `--base-url`, `--ha-url`, `--ha-token`, `--yes`,
`--skip-hermes`.

Re-run it any time — it merges. It will not overwrite an existing model unless
you pass `--llm`/`--model`, and it never deletes keys it does not own. Do not
commit `.env`; it is git-ignored.

## 4. Enrol voices (optional)

Record in the room where the microphone actually is. Far-field and close-talk
embeddings differ enough to matter.

```bash
steward enroll arjun --voice ./samples/arjun-1.wav ./samples/arjun-2.wav ./samples/arjun-3.wav
```

Use 3–8 clips, 3–10 seconds each, normal speech, no music or other voices. The
first run downloads about 20 MB of model weights. Only the embedding is stored
(192 floats); raw audio is discarded.

No microphone? Skip this. Identity then comes from device presence, the OS
session and behaviour — enough for "open my YouTube" to *ask* rather than guess.
Voice is personalisation, not authentication; read
[IDENTITY.md](IDENTITY.md#the-claim-stated-honestly) before promising accuracy.

## 5. Run and verify

Terminal 1:

```bash
steward run
```

Terminal 2:

```bash
steward doctor            # add --voice to load the speaker model too
steward demo              # identity + policy + tools, no hardware
steward who --explain     # live estimate with every contribution
```

`doctor` prints one line per link:

* **Blocking:** `config loads`, `owner exists`, `hard denies present`,
  `database writable`.
* **Soft:** Home Assistant, browser, voice, daemon, provenance, budget. A soft
  failure disables one feature.

Then talk to it:

```bash
hermes chat
> who's here?
> open my youtube
> dim the kitchen light to 20%
```

Per person:

```bash
arjun chat
```

On Windows the alias may be `arjun.cmd` or `arjun.exe`. Open a new terminal after
`steward init` so the alias is on `PATH`.

## 6. Day-two operations

| Task | Command |
|---|---|
| add a person | edit `people:` in `steward.yaml`, `steward init`, restart the daemon |
| change model | `steward llm --provider ollama --model steward-qwen3` |
| rotate the daemon token | delete `STEWARD_TOKEN` from `.env`, `steward init`, restart |
| rotate the HA token | new token in HA, update `.env`, restart the daemon |
| see what the agent did | `sqlite3 var/steward.db "select at,person,action,outcome from audit order by id desc limit 20"` |
| update Steward | `git pull && pip install -e . && steward apply --apply && steward doctor` |
| back up | `steward.yaml`, `.env`, `var/steward.db`, `~/.hermes/` |

Running as a service, backups and upgrade details: [OPERATIONS.md](OPERATIONS.md).

## 7. Uninstall

```bash
# stop the daemon first
pip uninstall steward-agent
rm -rf var/ .venv
rm steward.yaml .env
rm -rf ~/.hermes/profiles/<person> ~/.hermes/plugins/steward
```

The daemon's `~/.hermes/config.yaml` entry and the `mcp_servers` blocks live in
the Hermes home. Delete that directory only if you also want to remove Hermes.

## 8. What is not included

Read [STATUS.md](STATUS.md) before promising features. In particular: no face
recogniser, no presence adapter, no Windows MSI, no macOS notarised app, and a
live Hermes install is your acceptance test, not something this repository can
verify for you.
