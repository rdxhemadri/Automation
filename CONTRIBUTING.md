# Contributing

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest -q
```

Voice work needs the heavy extras: `pip install -e ".[dev,voice]"` (~2 GB with
torch). CI does not install them; keep voice code import-guarded so the base
suite stays fast.

## Ground rules

1. **Safety rules live in `steward/policy/engine.py`, not in prompts.** If you
   add an action, add its risk, its identity-gating decision, and a test.
2. **Everything goes through `ActionExecutor.execute`.** A new adapter method is
   fine; a new path to a side effect is not.
3. **No secrets in config or logs.** Use `.env`; `steward.yaml` is shareable.
4. **No new mandatory dependency for the core.** Fusion, policy, config and db
   must stay stdlib-only so the suite runs anywhere.
5. **Tests are the contract.** A behaviour change without a test is a regression
   waiting to happen; `pytest` must pass on Windows and Linux.

## Adding a signal

1. Add a member to `SignalKind` in `models.py`.
2. Add a default weight in `identity/fusion.py` (`DEFAULT_WEIGHTS`) and document
   it in `docs/IDENTITY.md`.
3. Emit `Signal(kind=..., person=..., score=0..1)` from an adapter or the
   daemon; `POST /v1/signals` works without schema changes.
4. If it can justify an account switch on its own, add it to `STRONG_KINDS` —
   and be ready to defend that in review.
5. Test: a new signal alone must not be able to reach `confident` unless it is
   genuinely strong.

## Adding an action

1. `RISK_TABLE` entry (`home.*`, `desktop.*`, `accounts.*`, …).
2. `_dispatch` branch in `actions.py`; raise `ActionError` with a message the
   model can act on.
3. Add to `IDENTITY_GATED` if it touches an account or personal data.
4. Test both the allowed and the refused path, and that an audit row appears.

## Adding an MCP tool

Tools are thin: validate arguments, call `act(...)`, return a dict. No device
logic, no policy decisions, never `confirmed=True`.

## Code style

* Ruff for lint (`make lint`), no formatter enforced.
* Type hints on public functions; `from __future__ import annotations`.
* Docstrings explain *why* a rule exists, not what the line does.
* Prefer a clear error string over a silent fallback — the model reads errors.

## Commit messages

Imperative, one sentence, explain the why:

```
Prevent unknown identities from controlling devices

Only read-only actions are allowed before identity is established, so a
guest cannot turn off the alarm by asking nicely.
```

## Reporting security issues

See `docs/SECURITY.md`; do not open a public issue for an unpatched
vulnerability.
