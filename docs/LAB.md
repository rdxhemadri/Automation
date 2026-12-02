# Test it on real hardware — for free

Unit tests use doubles. This page is about the other kind of evidence: Steward
talking to a **real** Home Assistant, a **real** model server, a **real** Chrome
process and a **real** database, on hardware you do not own, for nothing.

Everything below runs from this repository with no accounts and no paid tiers.

| Layer | What "real" means in the lab | What it still does not prove |
|---|---|---|
| Device plane | upstream `ghcr.io/home-assistant/home-assistant` with the `demo:` integration, real REST + real service calls | Zigbee/Z-Wave radios, cloud integrations, a customer's own entity ids |
| Model plane | real Ollama server, real `/v1/models`, real completion | that a 1.5 B model is good enough to drive the agent — that is a hardware budget decision |
| Desktop plane | real Google Chrome processes under a real X server (Xvfb), two `--user-data-dir` profiles | Windows/macOS code paths (`quser`, PowerShell focus); a human seeing the window |
| Whole stack | real daemon on a real port, real SQLite WAL, real MCP stdio handshake, real audit rows | microphone-liveness: no cloud service can fake a person speaking |

---

## Option A — GitHub Actions (free, minutes)

`.github/workflows/integration.yml` runs on GitHub's free `ubuntu-24.04` runner:
**4 vCPU, 16 GB RAM, 14 GB SSD**. The allowance is **$12 of compute a month on
GitHub Free** (since 28 October 2026 it is billed as money, not minutes: about
2,000 Linux minutes at $0.006/min, 3,000 on Pro) — a run here costs roughly 8–10
minutes, so ~200 runs a month. Standard runners on a **public** repository are
free and unlimited, which is the cheapest way to keep this green.

It starts Home Assistant and Ollama in containers, bootstraps the hub without a
browser, installs Chrome, runs the real-stack suite under Xvfb, then load-tests
the daemon with 24 concurrent clients.

**Run it:** *Actions → Real-stack integration → Run workflow.* It also runs
weekly so Home Assistant image drift shows up as a red build instead of a
client complaint.

What a green run actually printed on 2 December 2026 (run
[`46826869862`](https://github.com/rdxhemadri/Automation/actions/runs/46826869862),
commit `b444129`, `ubuntu-24.04`, 4 vCPU / 16 GB):

```
HA says: API running.
doctor: [PASS] home assistant   122 entities          (real demo house)
doctor: [PASS] browser binary   /usr/bin/google-chrome
tests:  10 passed in 4.04s      real hub, real model, real Chrome, real MCP
load:   2400 requests in 12.9s  (186 req/s)
        p50 110ms   p95 248ms   p99 344ms   max 542ms   0 failures
```

The run before it, same workflow and same code path, measured 218 req/s with
p95 215 ms: a shared runner varies by ~15 %, which is why the gate is 400 ms and
not 250 ms.

The four doctor `[FAIL] hermes …` lines in that log are expected: the runner has
no Hermes Agent installed, and the job only asserts the hub line. Everything else
is a real process on real hardware, not a double.

Two things had to be fixed to get there, both found by these runs rather than by
reasoning: a healthcheck that waited for `200 /auth/providers` on a hub that
answers `400 onboarding_required` until the owner account exists, and a browser
test that drove Ubuntu's snap-packaged Chromium, which keeps a private `/tmp`.

Truncation matters: a 45-minute job cannot tell you what happens after six hours.

---

## Option B — Oracle Cloud Always Free (a server you keep)

The only free offer that behaves like a real box: root, systemd, Docker, a public
IP, no expiry.

| Resource | Always Free allowance (November 2026) |
|---|---|
| Compute | 2 OCPU / 12 GB RAM, Arm Ampere A1 (`VM.Standard.A1.Flex`), 1,500 OCPU-h + 9,000 GB-h per month |
| Storage | 200 GB block + boot, 5 volume backups |
| Egress | 10 TB/month |

Two caveats that cost people a day:

* **It was cut from 4 OCPU / 24 GB in June 2026.** Guides quoting the old
  numbers are stale; asking for more returns `LimitExceeded`, not a capacity
  error.
* **Capacity is scarcity, not configuration.** A1 instances fail to launch in
  busy regions for hours or days. Retry; pick a less popular home region at
  signup, because it is permanent.
* Instances idle for seven days (95th-percentile CPU < 20 %, network < 20 %,
  and on A1 memory < 20 %) can be reclaimed. The load test below is also a
  keep-alive.

Create the instance with *Ubuntu 24.04*, shape `VM.Standard.A1.Flex` at 2 OCPU /
12 GB (the whole allowance), and paste `deploy/lab/oracle-cloud-init.yaml` into
**Show advanced options → Initialization script**. Open no ports: the whole lab
is loopback-only and you reach it over SSH.

Then one script does what the CI job does:

```bash
git clone https://github.com/rdxhemadri/Automation.git && cd Automation
./scripts/lab_vm.sh                 # installs, runs the suite and the load test
./scripts/lab_vm.sh --keep          # same, but leave the lab containers up
```

It installs Docker, Chromium and Xvfb, builds the venv, starts the real Home
Assistant and Ollama, onboards the hub, runs `tests/integration` under `xvfb-run`,
load-tests a real daemon at 32 clients / 6000 requests, and runs `doctor` against
the real hub. Exit code 0 means all of it passed.

On arm64 there is no Google Chrome build: the script installs Chromium, which
`adapters/browser.py` looks for at `/usr/bin/chromium`, `/usr/bin/chromium-browser`
and `/snap/bin/chromium`. That is the same browser engine the suite needs. One
caveat: Ubuntu's Chromium is a snap, and a snap keeps a private `/tmp`, so the
profile directory the test asks for is not where the browser writes. The suite
still proves two profiles and two live processes, and skips its on-disk check
with that reason; on amd64, Chrome is installed and the check runs for real.

To leave it running as a service, use the unit in `examples/systemd/steward.service`
and point `STEWARD_CONFIG` at a `steward.yaml` whose `home_assistant.url` is
`http://127.0.0.1:8123`.

---

## Option C — Colab or Kaggle (free GPU, for the voice path)

The voice model is the one part that needs a GPU to be pleasant and no cloud
free tier will hold a desktop session. What a free T4 notebook *is* good for:

* proving `pip install -e ".[voice]"` works and `speechbrain/spkrec-ecapa-voxceleb`
  downloads and embeds audio on CPU/GPU;
* measuring false-accept/false-reject on **your own** recordings, which is the
  only number worth quoting a client;
* running a 7–9 B model on a T4 to judge whether local quality is enough before
  buying a GPU.

```python
!pip -q install speechbrain torch torchaudio soundfile
from speechbrain.inference.speaker import EncoderClassifier
model = EncoderClassifier.from_hparams(
    source="speechbrain/spkrec-ecapa-voxceleb", savedir="/tmp/ecapa")
# upload 3–5 clips per person, then compare cosine similarity across them
```

Free tier reality check: Colab gives a T4 with a 12-hour cap and no inbound
ports; Kaggle gives ~30 GPU-hours a week. Neither can host Home Assistant for a
client — use Oracle for that.

---

## Option D — quick checks

| Need | Free option | Limit |
|---|---|---|
| A throwaway Docker host with a public URL | Play with Docker | 4-hour session, dies without warning |
| A dev container with Chrome | GitHub Codespaces | 120 core-hours/month free |
| A one-off HA instance | Home Assistant's own `demo:` in Docker locally | your machine |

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
| 2,000 req/s on a 4-core runner | healthy; the limit is well above a household |

Thresholds used in CI: `p95 < 400 ms`, zero errors, at 24 concurrent clients.
A single household generates a few requests a minute; an office with ten people
maybe a hundred an hour. The margin is deliberate.

### It found a real defect on the first run

The first load test failed: **2.75 % of requests returned HTTP 500**
(`sqlite3.InterfaceError: bad parameter or other API misuse`) and throughput was
**22 req/s** with p95 at 1.3 s. The daemon shared one sqlite3 connection between
FastAPI's threadpool and its background threads; `check_same_thread=False`
silences Python's check, not the C library's. Serialising statements behind one
lock (`db.Connection`) fixed both symptoms:

| | before | after |
|---|---|---|
| throughput (16 clients) | 22 req/s | **257 req/s** |
| p95 | 1,303 ms | **87 ms** |
| HTTP 500s | 43 of 1,600 | **0** |

That is the argument for this page: no unit test and no double would have found
it, because it only exists when two threads touch the database at once.

---

## What no free lab can replace

Three things still need the customer's own machine, and they are the three most
likely to break:

1. **A Windows or macOS desktop.** `quser` parsing, PowerShell window focus and
   Edge profile paths only exist there.
2. **Their browser profiles, signed in.** The isolation is proven; that Gmail is
   actually logged in as the right person is not.
3. **Their microphone, in their room.** Enrolment and the confidence threshold
   are per-room numbers.

`steward doctor` plus `python tools/smoke.py` on the target machine remain the
acceptance gate. The lab tells you the code works; only the site tells you the
installation does.
