# Test it on real hardware — for free

Unit tests use doubles. This page is the other kind of evidence: Steward talking
to a **real** Home Assistant, a **real** model server, a **real** MQTT broker, a
**real** Chrome, real Windows and macOS kernels, and a **real** database — on
hardware you do not own, for nothing, with no card on file.

Everything below runs from this repository. Five workflows, five questions.

| Layer | What "real" means in the lab | What it still does not prove |
|---|---|---|
| Device plane | upstream `ghcr.io/home-assistant/home-assistant` with the `demo:` integration, real REST + real service calls | a customer's own entity ids, cloud integrations |
| Radio path | real Eclipse Mosquitto, Home Assistant's real MQTT integration, a coordinator simulated on **zigbee2mqtt's exact topics** | pairing, radio firmware, range, interference, a specific bulb |
| Model plane | real Ollama server, real `/v1/models`, real completion | that a 1.5 B model is good enough to drive the agent — a hardware budget decision |
| Desktop plane | real Chrome under a real X server (Xvfb) **and** real Chrome on native Windows and macOS runners, two `--user-data-dir` profiles each | a human seeing the window, profiles that are signed in |
| Voice | the real ECAPA model embedding real speech in three voices, and a live 16 kHz capture through PulseAudio | a physical microphone in a room with a person in it |
| Whole stack | real daemon on a real port, real SQLite WAL, real MCP stdio handshake, real audit rows | — |
| Duration | a soak that watches resident memory, open descriptors, WAL size and p95 for hours | — |

---

## The five workflows

| Workflow | Runs on | Answers | Cost |
|---|---|---|---|
| [`integration.yml`](../.github/workflows/integration.yml) | `ubuntu-24.04`, 4 vCPU / 16 GB | does it work against a real hub, model, broker and browser? | ~10 min |
| [`platform.yml`](../.github/workflows/platform.yml) | `windows-latest`, `macos-latest` | do the Windows/macOS code paths work on those kernels? | ~6 min ×2 / ×10 |
| [`voice.yml`](../.github/workflows/voice.yml) | `ubuntu-24.04` | does the voice pipeline separate speakers, and does a live capture arrive intact? | ~12 min |
| [`soak.yml`](../.github/workflows/soak.yml) | `ubuntu-24.04` | does it still behave in hour three? | 90 min default, 335 max |
| [`docker.yml`](../.github/workflows/docker.yml) | `ubuntu-24.04` | does the image the docs tell people to pull install and run? | ~4 min, per push touching `src/` |

GitHub Free gives private repositories about **2,000 Linux-equivalent minutes a
month** ($12 of compute since 28 October 2026); Windows counts double, macOS ten
times. A week of all five (integration 10, platform 6×12, voice 12, soak 90,
docker 4 × every push) is roughly **180 minutes plus pushes**, about 900 a month — comfortable, which is why the
workflows are weekly and manual rather than per-push. Public repositories are
free and unlimited; that is the cheapest way to keep this green.

### A — the real stack

*Actions → Real-stack integration → Run workflow.* It starts Home Assistant,
Ollama and Mosquitto in containers, bootstraps the hub without a browser,
installs Chrome, runs the real-stack suite under Xvfb, then load-tests the
daemon with 24 concurrent clients. It also runs weekly so Home Assistant image
drift shows up as a red build instead of a client complaint.

What a green run actually printed on 2 December 2026 (run
[`46844593949`](https://github.com/rdxhemadri/Automation/actions/runs/46844593949),
`ubuntu-24.04`, 4 vCPU / 16 GB):

```
HA says: API running.
doctor: [PASS] home assistant   124 entities          (real demo house + 2 radio devices)
doctor: [PASS] browser binary   /usr/bin/google-chrome
tests:  14 passed in 4.12s      real hub, real model, real Chrome, real MQTT, real MCP
load:   2400 requests in 7.6s   (314 req/s)
        p50 65ms   p95 144ms   p99 191ms   max 285ms   0 failures
```

The three radio tests are in that count: the simulated coordinator announces a
lamp and a plug over MQTT discovery, the hub creates the entities, Steward reads
them in the same state dump as the demo house, toggles the lamp through the
broker and back, and the audit row names the entity.

The run before it, same workflow and same code path, measured 218 req/s with
p95 215 ms: a shared runner varies by ~15 %, which is why the gate is 400 ms and
not 250 ms. The four doctor `[FAIL] hermes …` lines in that log are expected —
the runner has no Hermes Agent installed, and the job only asserts the hub line.

### B — Windows and macOS, on their own kernels

`platform.yml` runs the same suite on `windows-latest` and `macos-latest`, then
`scripts/desktop_check.py` exercises what only exists there:

| Check | Why it needs the real OS |
|---|---|
| `quser` / `query user` parsing | the output format is Windows-only, and it is the identity signal a shared PC relies on |
| PowerShell `AppActivate` for focus | no synthetic keystrokes; it is a reference-assembly call into a Windows desktop |
| `open -a` on macOS | the macOS activation path, including the "no GUI session" failure |
| backslash profile roots | `var\browser-profiles\arjun\chrome`, created and used |
| a real daemon | uvicorn + SQLite WAL on that filesystem, `/healthz` 200, 401 without a token |
| two live Chrome profiles | the assertion the Linux lab has to skip for snap-packaged Chromium |

Chrome is preinstalled on both images, so the browser check is two real
processes writing two real profile trees — on Windows and macOS at once.

### C — the voice path, with real speech

`voice.yml` installs CPU-only torch (the default Linux wheel drags in ~3 GB of
CUDA a 4-vCPU runner never uses), then:

1. **`scripts/mic_check.py`** starts a *private* PulseAudio daemon (its own
   runtime directory, nothing from anyone's session), attaches a pipe source —
   the interface a USB microphone presents — feeds a 440 Hz tone in, records it
   back at 16 kHz mono s16le, and checks the duration, the RMS, the peak and the
   dominant frequency by DFT.
2. **`scripts/voice_liveness.py`** synthesises nine clips with espeak-ng in
   three voices, embeds them with `speechbrain/spkrec-ecapa-voxceleb`, and
   asserts what a speaker-identification system must do: 192 dimensions, finite
   values, comparable norms, and same-voice cosine *above* cross-voice cosine.
   The run of 2 December 2026 ranked all three speakers first with self-similarity
   0.93–0.95 against cross-voice around 0.60. It then
   enrols, ranks each person's clip against all three centroids, checks that two
   clips are refused by the enrolment rule, and that `cos == threshold` is a
   coin flip.
3. `steward doctor --voice` must print `[PASS] voice model ready`.

That is the whole pipeline minus the microphone and the room.

### D — the soak

`soak.yml` keeps one daemon under steady load and samples it every round. The
run of 2 December 2026 (run
[`46847651395`](https://github.com/rdxhemadri/Automation/actions/runs/46847651395),
25 minutes, 8 clients, a real hub and a real SQLite database):

```
round    req  req/s    p50    p95  err      rss   fds        db
    1   6364    141     50    115    0   68.3MB    15     4.6MB
    2   6202    138     54    108    0   72.7MB    15     5.1MB
    5   5386    119     56    143    0   73.6MB    15     6.6MB
   10   5588    124     54    138    0   71.8MB    15     8.9MB
   20   5728    127     51    140    0   71.7MB    15    13.6MB
   28   7493    166     44     87    0   72.6MB    16    18.4MB
   33   5281    117     51    169    0   70.3MB    15    21.2MB
   34   1710    132     51    128    0   70.3MB    15    21.3MB

requests    192101 over 34 rounds, 0 failed
worst p95   264ms (gate 500ms)
slowest     92 req/s (floor 40)
rss         72.8MB -> 70.3MB (-3.4%)
fds         15 -> 15
PASS: latency, memory and descriptors held for the whole soak
```

The database grew 4.6 → 21.3 MB across the run while throughput stayed in the
110–170 req/s band and p95 stayed under 170 ms in every round. The first soak
run did not look like this — it fell from 126 to 24 req/s with p95 at 804 ms,
because identity fusion parsed the whole 15-minute signal window on every
request. `identity.max_signals` (500) bounds it, and the row for that defect is
in the table below.

Three things only hours can find: memory that climbs, descriptors that never
close, and latency that drifts up as the database grows. The gate is
`p95 < 500 ms`, zero failures, resident memory growth under 20 % (plus 48 MB
slack), no more than 24 extra descriptors and at least 40 req/s; a JSON artifact
of every round is kept for 30 days. Default 90 minutes, `minutes: 335` for the
longest run a GitHub job allows.

### E — the container image

`docker.yml` is the only lab that runs on every push: the image is the install
path most people will take, so it gets tested like code. It builds the
multi-stage image, then uses it exactly as [`SETUP-DOCKER.md`](SETUP-DOCKER.md)
says to:

```
size:      173 MiB          (gate: 400)
user:      10001            (non-root, /data writable)
init:      steward init --yes inside the container
           -> /data/steward.yaml, /data/.env with a generated token,
              /data/hermes/profiles/{arjun,priya,guest}
doctor:    config, database, token, mcp, three profiles PASS
run:       daemon healthy on the published port
           /healthz 200 · /v1/identity 401 without token · 200 with it
ownership: a file created in the volume belongs to the calling uid
compose:   `docker compose up -d --wait` healthy, then down
```

On `main` and on tags the same job publishes `ghcr.io/rdxhemadri/steward-agent`. The
package inherits the repository's visibility, so pulling it needs
`docker login ghcr.io` with a `read:packages` token.

What it cannot prove is the same thing the platform lab cannot: a container has
no desktop session, so browser profiles and app launch are exercised on Windows
and macOS, not here.

---

## The radio path: what software can and cannot stand in for

A Zigbee/Z-Wave stick cannot be reached from any cloud. Runners are VMs with no
USB passthrough, and the hosts that do offer it (Oracle, AWS, GCP, Azure) all
want a card before they will give you one. So the honest split is:

**Tested, for real:** `deploy/lab/docker-compose.yml` starts Eclipse Mosquitto
and the upstream Home Assistant with its MQTT integration. `scripts/radio_bridge.py`
is a simulated coordinator that speaks zigbee2mqtt 2.x's contract exactly —
`zigbee2mqtt/<device>/state` retained, `zigbee2mqtt/<device>/set`, plain `ON` /
`OFF` and the JSON `{"state": "ON"}` form, `zigbee2mqtt/bridge/state` for
availability. The integration test drives the full round trip:

```
daemon -> hub REST -> broker -> coordinator -> broker -> hub -> daemon
```

and asserts the entity exists, the sensor value arrives, the light changes state,
the coordinator logged both commands, and the audit row names the entity. Z-Wave
is the same pattern with zwave-js's topic names; nothing in Steward is
MQTT-shape-specific, because Steward talks to the *hub*, not the radio.

**Not tested, and no cloud will test it:** pairing a device, coordinator
firmware, mesh range through walls, interference, and whether a particular bulb
answers. Those need the stick, and the stick belongs on the customer's site
anyway — that is where the bulbs are.

---

## Option B — a server you keep (needs a card)

Oracle Cloud Always Free is still the best persistent lab: root, systemd, Docker,
a public IP, no expiry. **It requires card verification at signup**, so it is not
an option for everyone — skip it if it is not for you; the five workflows above
already cover the code.

| Resource | Always Free allowance (November 2026) |
|---|---|
| Compute | 2 OCPU / 12 GB RAM, Arm Ampere A1 (`VM.Standard.A1.Flex`), 1,500 OCPU-h + 9,000 GB-h per month |
| Storage | 200 GB block + boot, 5 volume backups |
| Egress | 10 TB/month |

* **It was cut from 4 OCPU / 24 GB in June 2026.** Guides quoting the old
  numbers are stale; asking for more returns `LimitExceeded`.
* **Capacity is scarcity, not configuration.** A1 instances fail to launch in
  busy regions for hours or days. Pick a less popular home region at signup,
  because it is permanent.
* Instances idle for seven days can be reclaimed. A soak is also a keep-alive.

Create the instance with *Ubuntu 24.04*, shape `VM.Standard.A1.Flex` at 2 OCPU /
12 GB, and paste `deploy/lab/oracle-cloud-init.yaml` into **Show advanced options
→ Initialization script**. Open no ports: the lab is loopback-only and you reach
it over SSH.

```bash
git clone https://github.com/rdxhemadri/Automation.git && cd Automation
./scripts/lab_vm.sh                 # installs, runs the suite and the load test
./scripts/lab_vm.sh --keep          # same, but leave the lab containers up
./scripts/lab_vm.sh --soak          # add three hours of soak (RSS, fds, WAL, p95)
```

It installs Docker, Chromium and Xvfb, builds the venv, starts Home Assistant,
Ollama and Mosquitto, onboards the hub, runs `tests/integration` under `xvfb-run`
(radio path included), load-tests a real daemon at 32 clients / 6,000 requests,
and runs `doctor` against the real hub. Exit code 0 means all of it passed.

On arm64 there is no Google Chrome build, so the script installs Chromium, which
`adapters/browser.py` finds at `/usr/bin/chromium`, `/usr/bin/chromium-browser`
or `/snap/bin/chromium`. One caveat: Ubuntu's Chromium is a snap, and a snap
keeps a private `/tmp`, so the profile the test asks for is not where the browser
writes. The suite still proves two profiles and two live processes and skips its
on-disk check with that reason; `platform.yml` runs the on-disk check for real on
native Windows and macOS instead.

---

## Option C — free GPU, no card

The voice path is the one part that wants a GPU, and Colab and Kaggle both hand
one out without a card (Colab needs a Google account, Kaggle a phone number).
Neither can host Home Assistant for a client: Colab caps at 12 hours with no
inbound ports, Kaggle gives ~30 GPU-hours a week. They are for measuring the
voice model on **your own** recordings, which is the only number worth quoting a
client.

---

## Option D — no card at all

| Need | Free option | Limit |
|---|---|---|
| Windows and macOS kernels | GitHub Actions runners (above) | weekly minutes, as costed |
| A throwaway Docker host with a public URL | Play with Docker | 4-hour session, dies without warning |
| A dev container with Chrome | GitHub Codespaces | 120 core-hours/month free |
| A GPU for the voice model | Colab / Kaggle | session caps |
| Persistent server with a public IP | none without verification | Oracle/AWS/GCP/Azure all ask for a card |

---

## Reading the load test

`scripts/stress.py` drives a mix that mirrors real use: 35 % identity reads,
30 % signal ingest (writes), 20 % tool calls, 5 % refusals, 10 % audit/health.
The daemon is one process with a SQLite WAL database, so the interesting
failures are contention, not CPU.

| Symptom | Meaning |
|---|---|
| p95 rises while p50 stays flat | a queue: SQLite writer lock or the fusion query |
| `http_500` appears | an unhandled error — check `var/steward.db` WAL size and the daemon log |
| error rate > 0 at low concurrency | a bug, not load: run the unit suite |
| 1,000+ req/s on a 4-core runner | healthy; the limit is well above a household |

Thresholds in CI: `p95 < 400 ms`, zero errors, 24 concurrent clients. A single
household generates a few requests a minute; an office with ten people maybe a
hundred an hour. The margin is deliberate.

### The lab keeps paying for itself

Each of these was found by a run, not by reasoning:

| Found by | Defect |
|---|---|
| first load test | 2.75 % HTTP 500s (`sqlite3.InterfaceError`) and 22 req/s: one sqlite3 connection shared across threads. Serialising statements behind one lock took it to 257 req/s and p95 1,303 ms → 87 ms |
| integration run 1 | healthcheck waited for `200 /auth/providers`, which a hub answers with `400 onboarding_required` until the owner account exists |
| integration run 2 | bootstrap treated a hub that was still onboarding as broken |
| integration run 3 | the browser test drove Ubuntu's snap-packaged Chromium, which keeps a private `/tmp` |
| CI | `steward demo` output depended on the hour (quiet hours) |
| CI | the Docker image shipped without `steward.example.yaml`, which the package force-includes |
| first soak | a daemon started without `STEWARD_TOKEN` answered **HTTP 500** on every endpoint: a monitor reads that as a crash. Unconfigured is `503` |
| second soak | throughput fell 126 → 24 req/s and p95 rose 136 → 804 ms over 25 minutes: fusion parsed the entire signal window per request. Reading only the newest 500 signals held 110–170 req/s for the next 25 minutes with p95 under 170 ms |
| radio path | the bridge published nothing on a real broker: paho 2.x passes a `ReasonCode` that never equals the integer `0`, so a clean CONNACK looked like a refusal and every discovery message was skipped. The unit test passed `0`, so it agreed with the bug |
| radio path | discovery named the entity after the device *and* the entity, so `light.hall_lamp` arrived as `light.hall_lamp_hall_lamp` and three runs reported a missing device that the hub was serving |
| docker lab | the compose file needed an env file that a fresh clone does not have, and the healthcheck step sampled `starting` a second after the port opened |

---

## What no lab can replace

1. **A physical microphone in a real room.** The capture path and the model are
   proven; whether *their* microphone hears *them* is per-room, and the
   confidence threshold is per-room too.
2. **A radio and its devices.** Pairing, firmware, range and interference.
3. **Their browser profiles, signed in.** Isolation is proven; that Gmail is
   actually logged in as the right person is not.

`steward doctor` plus `python tools/smoke.py` on the target machine remain the
acceptance gate. The lab tells you the code works; only the site tells you the
installation does.
