# Security policy

Steward runs an LLM near a house, so the interesting failures are not crashes —
they are actions taken on the wrong person's behalf. The design notes and the
threat model (T1–T10) are in [docs/SECURITY.md](docs/SECURITY.md); this file is
the short version.

## What is enforced in code

`src/steward/policy/engine.py` cannot be relaxed by configuration:

* unlock, alarm-disarm, camera-disable, `finance.*`, `credentials.*` and
  `system.shell` are refused at any confidence, even with `confirmed=true`;
* an unidentified person gets read-only actions only;
* account switching and enrolment require a `confident` identity, not a
  plausible one;
* every attempt, allowed or refused, is written to the audit table.

MCP servers never set `confirmed=true`. Hermes' plugin hook is a seatbelt on top
of that, not a substitute — see
[docs/HERMES-INTEGRATION.md](docs/HERMES-INTEGRATION.md#4-native-plugin).

## Reporting a vulnerability

Open a [private security advisory](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities)
on this repository rather than a public issue. Please include:

* the version (`steward --version`), platform, and whether Hermes was running;
* the smallest sequence that demonstrates the problem;
* whether it needs a local user, the daemon token, or physical presence.

Expect an acknowledgement within a few days. There is no bounty.

## Credentials in scope

`STEWARD_TOKEN` (daemon), `HA_TOKEN` (full Home Assistant API access) and every
model provider key. None are ever logged, returned by an API, or written to the
database; all live in `.env` files that are git-ignored. If one leaks, rotate it
(the steps are in [docs/OPERATIONS.md](docs/OPERATIONS.md#5-routine-changes)) —
a leaked `HA_TOKEN` can unlock a house.
