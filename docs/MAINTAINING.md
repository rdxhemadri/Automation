# Maintaining Steward

For whoever keeps this repository healthy after it ships. It is about the repo
and the release process, not about running a site — that is
[OPERATIONS.md](OPERATIONS.md).

---

## 1. What CI guarantees

`.github/workflows/ci.yml` runs on every push to `main` and every pull request:

| Job | What it proves |
|---|---|
| `ruff check src tests tools scripts` | style and obvious bugs |
| `pytest -q` on Python 3.10, 3.12, 3.13 | the core works on the whole supported range, not just the machine it was written on |
| `steward demo` in an empty directory | the first command a stranger runs still works with no config, no hardware and no network |
| `first run` job: clone into `$RUNNER_TEMP`, `pip install -e .`, then `tools/onboard_check.py` | the documented install path works on the pushed commit, not just in a developer's tree: `init`, `doctor`, daemon auth, `/ui`, `redteam`, `pilot`, `apply --plan`, `shadow` |
| `tests/test_docs.py` (inside `pytest`) | every documented `steward` command and flag parses, every relative link resolves, and the version in `pyproject.toml`, `Dockerfile` and `__init__` agree |
| `steward doctor --config steward.example.yaml` | the shipped example site is valid and the hard denies are intact |
| wheel content check | the Hermes plugin, the MCP servers, the shipped skills and the example site are actually in the package |
| `docker build` | the daemon image still builds |

The `voice` and `listen` extras are **not** installed in the per-push job (~2 GB
of torch); the weekly `voice.yml` job installs CPU torch and the real model. That is why
`identity/voice.py` and any model loading stay import-guarded inside functions:
an import at module level would break the base install. Keep it that way.

Run the same thing locally before pushing:

```bash
make test && make lint
```

### The workflows that use real hardware

Five of them, each answering a question doubles cannot. None is part of the
required status checks, because each needs minutes and gigabytes, and a red run
there usually means upstream moved (a new Home Assistant release, a changed demo
entity, a browser that moved), not that a pull request broke something.

| Workflow | Question | Cadence |
|---|---|---|
| `integration.yml` | real hub, real model, real broker, real Chrome? | on demand + weekly |
| `platform.yml` | Windows and macOS kernels, real Chrome, `quser`, PowerShell focus? | on demand + weekly |
| `voice.yml` | live 16 kHz capture and real speaker separation? | on demand + weekly |
| `soak.yml` | still healthy in hour three: RSS, descriptors, WAL, p95? | on demand + weekly |
| `docker.yml` | does the image the docs tell people to pull actually install and run — including the one-command first start with only a model key? | every push touching `src/`, `Dockerfile`, compose; publishes to GHCR on `main` and tags |

See [LAB.md](LAB.md) for what each one does and what it still cannot prove.
`integration.yml` is the answer to "the unit tests use doubles, so how do you
know?" — it starts Home Assistant, Ollama and Mosquitto in containers,
bootstraps the hub without a browser, runs `tests/integration` under Xvfb with a
real Chrome, and load-tests the daemon. It:

* it takes ~10 minutes,
* it downloads gigabytes,
* and a red build there usually means upstream moved (a new Home Assistant
  release, a changed demo entity), not that a pull request broke something.

When it goes red, check whether the failure is pinned to a Home Assistant image
tag before blaming the code.

## 2. Protect the branch

On `Settings → Branches → main`:

* require a pull request before merging,
* require the `test` status checks to pass,
* do not allow force pushes.

Small repositories drift into "it worked on my machine" without this. The one
file that must never take a shortcut is `src/steward/policy/engine.py`: a merge
that widens `IMMUTABLE_DENY` needs a reviewer who did not write it.

## 3. Versioning

Semantic versioning, `0.x` until the plugin and MCP surfaces stop moving. A
change that alters `steward.yaml`, `mcp_servers` or the audit schema is a minor
bump even if it feels small, because a customer's site has to be re-checked.

A release touches four places:

1. `pyproject.toml` → `version`
2. `src/steward/__init__.py` → `__version__` (the daemon reports it in `/healthz`)
3. `CHANGELOG.md` → a new section, "Fixed" first, then "Added", then "Changed"
4. a git tag, `git tag -a v0.2.1 -m "0.2.1"` and `git push origin v0.2.1`

The changelog is written for the person upgrading, not for the commit log: name
the symptom they would have seen ("`steward demo` crashed on a fresh clone"),
then the fix.

## 4. Publishing the package (optional)

Steward can be installed from a clone, which is the supported path. If you also
publish to PyPI, use [Trusted Publishing](https://docs.pypi.org/trusted-publishers/)
rather than an API token — GitHub proves its identity with a short-lived OIDC
token and no secret is stored in the repository:

```yaml
jobs:
  publish:
    if: startsWith(github.ref, 'refs/tags/')
    runs-on: ubuntu-latest
    environment:
      name: pypi
      url: https://pypi.org/p/steward-agent
    permissions:
      id-token: write      # mandatory for trusted publishing
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - run: python -m pip install build && python -m build
      - uses: pypa/gh-action-pypi-publish@release/v1
```

Register the publisher once on PyPI (`Manage → Publishing`), naming this
repository and the workflow file. Never create a `PYPI_TOKEN` secret.

## 5. Dependency updates

Dependabot (`.github/dependabot.yml`) opens weekly PRs for `pyproject.toml` and
monthly ones for actions. Reviewing them is cheap because CI runs the full suite
on three Python versions.

* **`ruff`, `pytest`** — merge whenever CI is green.
* **`fastapi`, `uvicorn`, `mcp`, `httpx`, `PyYAML`** — merge, then run
  `steward demo` and `steward doctor` by hand once. These sit on the daemon's
  request path.
* **`mcp`** deserves attention: a protocol change can alter tool discovery, so
  check `hermes plugins list` and that the three servers still start over stdio
  (`python -m steward.mcp.home` and then Ctrl-D).
* **torch / speechbrain** — stay in the optional `voice` extra. Never promote
  them to core dependencies; the base install must stay under a minute. There is
  no face-recognition dependency: the `face` signal kind exists, but no matcher
  ships.

## 6. Hermes compatibility

Steward attaches to Hermes through three documented surfaces — profiles,
`mcp_servers`, and a plugin manifest — and pins nothing, because Hermes is
installed by the customer. That is a real support cost, so:

* When a Hermes release changes `mcp_servers`, `model:` keys or the plugin
  manifest, bump the Steward minor version and note the required Hermes version
  in `docs/HERMES-INTEGRATION.md`.
* `steward init` merges rather than overwrites, and `steward doctor` reads the
  real `~/.hermes/config.yaml` — so a broken assumption shows up as a failing
  check instead of a silent misconfiguration. Keep those two behaviours.
* If a safety-relevant hook changes in Hermes, remember the design rule: the
  plugin hook is a seatbelt, `steward.policy` is the guardrail. Never move a
  deny rule into a hook.

## 7. Support triage

Ask for the output of these two commands before anything else — they answer most
reports on their own:

```bash
steward doctor
steward who --explain
```

Then classify:

| Report | Look at |
|---|---|
| "the agent does not know who I am" | `steward who --explain`, enrolment, `identity.require_strong_signal` |
| "it identified the wrong person" | signal weights in `steward.yaml`, threshold, `docs/IDENTITY.md` |
| "tools are missing in the chat" | `steward doctor` → `mcp wired`; interpreter path in the profile's `config.yaml` |
| "the model is dumb / forgets" | context length on both ends, `docs/SETUP-LLM.md#7` |
| "it refused something it should do" | the audit row: `outcome` says `denied`, `needs_identity` or `error` |

Every refusal is an audit row with a reason. Ask for the row, not a screenshot.

## 8. Data and privacy

* `var/steward.db` holds signals, decisions, enrolments and the audit trail.
  `steward.yaml` names people and accounts. `.env` holds the token and any API
  key. All three are git-ignored; check that before any commit that touches
  configuration.
* Biometrics are embeddings, not audio, and they never leave the machine. If a
  change would send them anywhere, that is a product decision, not a refactor.
* Audit retention is `server.audit_retention_days` in `steward.yaml`. Doctrine
  for customers: keep 90 days, back up the database before an upgrade.

## 9. Monthly checklist

- [ ] CI green on `main`; Dependabot PRs reviewed or closed.
- [ ] `steward demo` and `steward doctor` still clean on a fresh clone (the CI
      smoke job does the first half for you).
- [ ] Changelog `[Unreleased]` section empty or promoted.
- [ ] `docs/` links resolve — spot-check the index in `docs/README.md`.
- [ ] Install scripts still clone the right URL (`install.sh`, `install.ps1`).
- [ ] A real Hermes + Home Assistant install has been run since the last
      release. If not, say so in the release notes: the honest status section in
      the README is more valuable than an implied guarantee.

## 10. Figures

The diagrams in the README and in `IDENTITY.md`, `ARCHITECTURE.md` and
`SECURITY.md` are generated, not drawn:

```bash
python tools/make_figures.py
```

| Figure | Source of truth |
|---|---|
| `docs/assets/architecture.svg` | the shipped components, in request order |
| `docs/assets/fusion.svg` | `identity/fusion.py`, imported and plotted |
| `docs/assets/risk-matrix.svg` | `RISK_TABLE` in `policy/engine.py`, counted |
| `docs/assets/demo.svg` | the real stdout of `steward demo` |

Change a weight, a threshold or a risk class and the figures change with it. CI
re-runs the generator and fails if `docs/assets` is stale, so the README cannot
quietly become a lie. Plain SVG keeps them crisp at any zoom and reviewable in a
diff; no image tooling is needed on a contributor's machine.

## 11. Where things live

| Change | File |
|---|---|
| a new tool or action | `src/steward/actions.py` + `policy/engine.py` + `mcp/` |
| a new identity signal | `models.py`, `identity/fusion.py`, `docs/IDENTITY.md` |
| config surface a customer edits | `src/steward/config.py`, `steward.example.yaml` |
| what `steward init` writes | `src/steward/hermes/profiles.py` |
| a customer-facing guide | `docs/SETUP-*.md`, linked from `docs/README.md` |
| a README diagram | `tools/make_figures.py` → `docs/assets/` (never hand-edit the SVG) |
