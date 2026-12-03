# Setup

The install is split by layer so each step has its own checkpoint. Start with the
quickstart; come back here when one layer misbehaves.

| # | Step | Guide | Done when |
|---|---|---|---|
| 1 | Hermes Agent installed and chatting | [SETUP-HERMES.md](SETUP-HERMES.md) | `hermes chat` answers |
| 2 | A model — local or cloud | [SETUP-LLM.md](SETUP-LLM.md) | `hermes chat` still answers, banner shows the right model |
| 3 | Home Assistant and a token (optional) | [SETUP-HOME-ASSISTANT.md](SETUP-HOME-ASSISTANT.md) | `curl /api/states` returns JSON |
| 4 | Steward, people, profiles | [SETUP-STEWARD.md](SETUP-STEWARD.md) | `steward doctor` has no blocking FAIL |
| 4′ | …or the same thing in one container | [SETUP-DOCKER.md](SETUP-DOCKER.md) | `docker compose ps` says `(healthy)` |
| 5 | Demo it | [DEMO.md](DEMO.md) | "open my YouTube" opens the right account |

* All five on one page: [QUICKSTART.md](QUICKSTART.md)
* Step 4 inside a container instead: [SETUP-DOCKER.md](SETUP-DOCKER.md)
* Keep it running afterwards: [OPERATIONS.md](OPERATIONS.md)
* Something is red: [TROUBLESHOOTING.md](TROUBLESHOOTING.md)
