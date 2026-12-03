"""A privacy lifecycle a lawyer can read.

Enrolling a voice makes the site a processor of biometric data. GDPR Art. 9,
BIPA and CCPA all attach to that, and until now the product's answer was a
consent template in ``docs/COMMERCIAL.md`` and a SQL snippet for deletion.

Three verbs close the gap:

* ``steward privacy export <person>`` — everything the database holds, as JSON.
  Embedding *vectors* are summarised (dimension, samples, timestamp), never
  exported: an export that contains a voice print is a leak with a filename.
* ``steward privacy delete <person>`` — removes enrolments, usage priors,
  signals, decisions and ledger rows, and replaces the person id in the audit
  trail with a stable pseudonym. Audit rows survive because they are the
  client's evidence that the system behaved; deleting them would destroy the
  record a regulator may ask for.
* ``steward privacy policy`` — a retention document generated from *this*
  installation's configuration, not a generic template, so the numbers in it
  are the numbers the daemon enforces.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from steward import db


class PrivacyError(ValueError):
    pass


def _person(config, person_id: str):
    person = config.people.get(person_id)
    if person is None:
        raise PrivacyError(
            f"unknown person {person_id!r}; known: {', '.join(sorted(config.people))}"
        )
    return person


def export(config, conn, person_id: str, *, now: float | None = None) -> dict[str, Any]:
    """One person's data, for a subject-access request."""
    now = time.time() if now is None else now
    person = _person(config, person_id)
    data = db.person_data(conn, person_id)
    retention_days = float((config.raw.get("server") or {}).get("audit_retention_days", 90) or 90)
    return {
        "generated_at": now,
        "generated_at_iso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        "site": config.site.get("name"),
        "person": {
            "id": person.id,
            "name": person.name,
            "role": person.role,
            "os_users": list(person.os_users),
            "browser_profiles": dict(person.browser_profiles),
            "accounts": dict(person.accounts),
            "devices": list(person.devices),
            "apps": list(person.apps),
            "quiet_hours": dict(person.quiet_hours),
            "permissions": {k: list(v) for k, v in person.permissions.items()},
        },
        "data": data,
        "biometrics": {
            "kinds": [row["kind"] for row in data["enrollments"]],
            "samples": sum(int(row["samples"]) for row in data["enrollments"]),
            "vectors_included": False,
            "note": "Embedding vectors are deliberately not exported.",
        },
        "retention": {
            "signals_seconds": float(config.identity.max_age_seconds) * 2,
            "decisions_days": retention_days,
            "audit_days": retention_days,
        },
    }


def write_export(config, conn, person_id: str, path: str | Path | None = None) -> Path:
    payload = export(config, conn, person_id)
    target = Path(path) if path else Path(f"steward-export-{person_id}-{time.strftime('%Y%m%d')}.json")
    target.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return target


def delete(config, conn, person_id: str, *, files: bool = False,
           profiles_root: str | Path | None = None,
           home: str | Path | None = None) -> dict[str, Any]:
    """Erase the data. The person entry itself is the operator's to remove."""
    person = _person(config, person_id)
    counts = db.delete_person_data(conn, person_id)
    removed: list[str] = []
    if files:
        import shutil

        root = Path(profiles_root or (config.raw.get("browser") or {}).get("profiles_root")
                    or Path.cwd() / "var" / "browser-profiles")
        browser = root / person.id
        if browser.exists():
            shutil.rmtree(browser, ignore_errors=True)
            removed.append(str(browser))
        import os

        # HERMES_HOME is how every other command finds the agent's profiles;
        # deletion must follow the same path, or it deletes the wrong thing.
        hermes = Path(
            home or os.environ.get("HERMES_HOME") or Path.home() / ".hermes"
        ).expanduser()
        profile = hermes / "profiles" / person.profile
        if profile.exists():
            shutil.rmtree(profile, ignore_errors=True)
            removed.append(str(profile))
    return {
        "person": person_id,
        "deleted": counts,
        "files_removed": removed,
        "note": (
            "Audit rows are kept under a pseudonym; signals, decisions, usage, "
            "ledger rows and embeddings are gone. Remove the person from "
            "steward.yaml, then run `steward apply --plan` to see the orphans."
        ),
    }


def policy_document(config, *, now: float | None = None) -> str:
    """Retention policy generated from the live configuration."""
    now = time.time() if now is None else now
    privacy = dict(getattr(config, "privacy", {}) or {})
    retention_days = float((config.raw.get("server") or {}).get("audit_retention_days", 90) or 90)
    signal_seconds = float(config.identity.max_age_seconds) * 2
    controller = str(privacy.get("controller") or config.site.get("name") or "the site owner")
    contact = str(privacy.get("contact") or "the site owner")
    basis = str(privacy.get("lawful_basis") or "explicit consent (GDPR Art. 9(2)(a))")
    request_days = int(privacy.get("request_days") or 30)
    return "\n".join(
        [
            "# Data protection and retention policy",
            "",
            f"Controller: **{controller}**  ",
            f"Contact for requests: **{contact}**  ",
            f"Generated: {time.strftime('%Y-%m-%d', time.localtime(now))}",
            "",
            "## What is processed",
            "",
            "| Data | Purpose | Where it lives | Retention |",
            "|---|---|---|---|",
            ("| Voice embedding (192 floats), optional | Identify who is speaking | "
            "SQLite, this machine only | Until deletion is requested |"),
            "| Raw audio | Scored once, then discarded | Never stored by Steward | — |",
            ("| Presence signals (device, session, app use) | Decide who is present | "
            f"SQLite | {int(signal_seconds)} seconds |"),
            ("| Identity decisions | Explain a decision after the fact | "
            f"SQLite | {int(retention_days)} days |"),
            ("| Action audit log | Prove what was allowed or refused | "
            f"SQLite | {int(retention_days)} days |"),
            ("| Model usage ledger | Cost accounting | "
            f"SQLite | {int(retention_days)} days |"),
            "",
            "## Lawful basis",
            "",
            (f"{basis}. Consent is recorded on the form in `docs/COMMERCIAL.md` before "
            "any voice enrolment, and may be withdrawn at any time."),
            "",
            "## Rights and how they are honoured",
            "",
            (f"- **Access / portability**: `steward privacy export <person>` produces a "
            f"JSON file within {request_days} days of a request."),
            ("- **Erasure**: `steward privacy delete <person> --files` removes embeddings, "
            "signals, decisions, usage and ledger rows, and pseudonymises the audit trail."),
            ("- **Objection**: remove the person from `steward.yaml` and run "
            "`steward apply --plan`; no further identification occurs."),
            ("- **No sale, no transfer**: data never leaves this machine unless the site "
            "chooses a cloud model, which is named in the model configuration."),
            "",
            "## Technical measures",
            "",
            "- The daemon binds to loopback and requires a bearer token.",
            "- Signed sensor signals (`identity.require_signature`) prevent forged presence.",
            "- Hard-denied actions are compiled into the code, not the configuration.",
            "- Voice vectors are stored without raw audio; exports never include vectors.",
            ("- Disk encryption (BitLocker/FileVault/LUKS) is the operator's "
            "responsibility and is required for a compliant deployment."),
            "",
            "## Review",
            "",
            ("Review this document whenever a person is added or removed, when "
            "`audit_retention_days` changes, or at least once a year."),
            "",
        ]
    )
