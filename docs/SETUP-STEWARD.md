# Set up Steward

Assumes Hermes answers a plain chat ([SETUP-HERMES.md](SETUP-HERMES.md)) and a
model is configured ([SETUP-LLM.md](SETUP-LLM.md)). Home Assistant is optional.

---

## 1. Install

```bash
git clone https://github.com/<you>/steward.git
cd steward

python -m venv .venv
.venv\Scripts\activate                # Windows (PowerShell: .venv\Scripts\Activate.ps1)
# source .venv/bin/activate           # macOS / Linux

pip install -e .                      # text/behaviour install
pip install -e ".[voice]"             # + speaker identification (~2 GB of torch)
```

Prefer containers? [SETUP-DOCKER.md](SETUP-DOCKER.md) does this whole page with
one image and one `var/` directory, on Windows, macOS, Linux and WSL2.

`[voice]` is optional and heavy. Without it, identity still works from device
presence, OS session and behaviour — it simply caps at `candidate` and asks
before switching an account.

Check the package is importable:

```bash
steward --version
steward --help
```

---

## 2. Describe your site and people

`steward init` will create `steward.yaml` from `steward.example.yaml` if it is
missing. The file is the only thing a customer edits:

```yaml
version: 1
site:
  name: "Rao Residence"
  kind: home                  # home | office
  timezone: "Asia/Kolkata"
  areas: [living_room, study, kitchen, bedroom]

identity:
  half_life_seconds: 90       # evidence fades; 2 half-lives = 25 % weight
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

* `id` is used as the Hermes profile name. Do not rename it after enrolment —
  the memories and voice print stay with the old profile.
* Exactly one `role: owner`. Only an owner can confirm critical actions.
* `os_users` are login names, not display names. Windows: `whoami` prints
  `domain\name`; use `name`.
* `browser_profiles` values are labels for the humans. Steward creates
  `var/browser-profiles/<id>/<app>` and passes it as `--user-data-dir`, so your
  main Chrome profile is never touched.
* `devices` are opaque strings. Whatever your phone/watch/BLE sensor sends to
  `POST /v1/signals` as `source` can be matched here.

---

## 3. Guided setup

```bash
steward init
```

It asks only what it cannot derive:

1. **Model** — provider, model id, and either a key or a local endpoint.
2. **Home Assistant** — URL and long-lived token (Enter to skip).

Then it writes, idempotently:

| Artefact | Path |
|---|---|
| secrets + model choice | `.env` (`STEWARD_TOKEN` generated with `secrets.token_urlsafe(32)`) |
| one profile per person | `~/.hermes/profiles/<id>/config.yaml`, `SOUL.md`, `.env` |
| MCP registrations | in every profile **and** `~/.hermes/config.yaml` |
| native plugin | `~/.hermes/plugins/steward/` |
| profile alias | created by `hermes profile create` when Hermes is on `PATH` |

Flags: `--llm`, `--model`, `--base-url`, `--ha-url`, `--ha-token`, `--yes`,
`--skip-hermes`.

Re-run it any time — it merges. It will not overwrite an existing model unless
you pass `--llm`/`--model` explicitly, and it never deletes keys it does not own.

**Do not commit `.env`.** It is git-ignored; `steward init` reminds you if it is
not.

---

## 4. Enrol voices (optional)

Record in the room where the microphone actually is — far-field and close-talk
embeddings differ enough to matter.

```bash
steward enroll arjun --voice ./samples/arjun-1.wav ./samples/arjun-2.wav ./samples/arjun-3.wav
```

3–8 clips, 3–10 seconds each, normal speech, no background music. The first run
downloads about 20 MB of model weights.

Only the embedding is stored (192 floats in `var/steward.db`); raw audio is not
kept. Deleting that row, or the database, deletes the biometric.

No microphone? Skip this. Identity then comes from device presence, OS session
and behaviour, which is enough for "open my YouTube" to *ask* rather than guess.

---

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

`doctor` prints one line per link. Blocking: `config loads`, `database
writable`, `hard denies present`. Soft: Home Assistant, browser, voice, daemon.
A soft failure degrades one feature; a blocking failure means do not ship.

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

---

## 6. Day-two operations

| Task | Command |
|---|---|
| add a person | edit `people:` in `steward.yaml`, `steward init`, restart daemon |
| change model | `steward llm --provider ollama --model steward-qwen3` |
| rotate the daemon token | delete `STEWARD_TOKEN` from `.env`, `steward init` |
| rotate the HA token | new token in HA, update `.env`, restart daemon |
| see what the agent did | `sqlite3 var/steward.db "select at,person,action,outcome from audit order by id desc limit 20"` |
| update Steward | `git pull && pip install -e . && steward doctor` |
| back up | `steward.yaml`, `.env`, `var/steward.db`, `~/.hermes/` |

Running it as a service, backups and upgrades in detail:
[OPERATIONS.md](OPERATIONS.md).

---

## 7. Uninstall

```bash
# stop the daemon first
pip uninstall steward-agent
rm -rf var/ .venv
rm steward.yaml .env
rm -rf ~/.hermes/profiles/<person> ~/.hermes/plugins/steward
```

The daemon's `~/.hermes/config.yaml` entry and the `mcp_servers` blocks are
inside the Hermes home — delete that directory only if you want to remove Hermes
too.
