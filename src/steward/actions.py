"""The only place Steward causes a side effect.

Every entry point — MCP tool, HTTP route, CLI — funnels into
``ActionExecutor.execute``. That gives exactly one choke point for
authorisation, identity gating and auditing, which is what makes the guardrail
claims in the docs true rather than aspirational.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from steward import db
from steward.adapters import apps as app_adapter
from steward.adapters import browser
from steward.adapters.home_assistant import (
    HomeAssistant,
    map_state_to_service,
    summarize_states,
)
from steward.config import Config
from steward.identity.service import IdentityService
from steward.models import Decision, Person
from steward.policy.engine import authorize


class ActionError(RuntimeError):
    pass


@dataclass
class ActionResult:
    ok: bool
    action: str
    person: str | None
    risk: str
    reason: str
    data: dict = field(default_factory=dict)
    requires_confirmation: bool = False

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "action": self.action,
            "person": self.person,
            "risk": self.risk,
            "reason": self.reason,
            "data": self.data,
            "requires_confirmation": self.requires_confirmation,
        }


#: Actions that may only run on a *confident* identification, never a guess.
IDENTITY_GATED = frozenset(
    {"desktop.switch_account", "accounts.read", "accounts.switch", "identity.enroll"}
)


class ActionExecutor:
    def __init__(
        self,
        config: Config,
        service: IdentityService,
        conn,
        *,
        ha: HomeAssistant | None = None,
        profiles_root: str | Path | None = None,
        dry_run: bool = False,
        observe_only: bool = False,
    ) -> None:
        self.config = config
        self.service = service
        self.conn = conn
        self._ha = ha
        self.profiles_root = Path(
            profiles_root
            or config.raw.get("browser", {}).get("profiles_root")
            or Path.cwd() / "var" / "browser-profiles"
        )
        self.dry_run = dry_run
        # Shadow mode: authorise, record, execute nothing. Distinct from
        # dry_run, which still launches (a real browser window) without
        # navigating. A shadow install must have no side effect at all.
        self.observe_only = observe_only

    # -- Home Assistant ----------------------------------------------------
    @property
    def ha(self) -> HomeAssistant:
        if self._ha is None:
            cfg = self.config.raw.get("home_assistant") or {}
            self._ha = HomeAssistant(
                cfg.get("url") or os.environ.get("HA_URL", ""),
                cfg.get("token") or os.environ.get("HA_TOKEN", ""),
            )
        return self._ha

    def _scenes(self) -> dict[str, str]:
        cfg = self.config.raw.get("home_assistant") or {}
        return {str(k).lower(): str(v) for k, v in (cfg.get("scenes") or {}).items()}

    # -- execute -----------------------------------------------------------
    def execute(
        self,
        action: str,
        args: dict[str, Any] | None = None,
        *,
        person_id: str | None = None,
        confirmed: bool = False,
        now: float | None = None,
    ) -> ActionResult:
        args = dict(args or {})
        # Normalise once, here. Everything downstream — the deny list, the risk
        # table, ``_dispatch`` — then sees the same string the policy approved.
        action = (action or "").strip().lower()
        # A caller that supplies a clock gets it for identity too, not just for
        # quiet hours: otherwise a replay or a demo with a pinned clock would
        # ingest signals at that clock and then judge them against the real one,
        # which makes them either stale or future-dated depending on the hour.
        estimate = (self.service.refit(now=now) if now is not None
                    else self.service.current())
        person = self.config.people.get(person_id) if person_id else self.config.people.get(estimate.person or "")

        policy_raw = dict(self.config.raw.get("policy") or {})
        decision = authorize(
            action,
            person,
            site={**self.config.site, **({"quiet_hours": policy_raw.get("quiet_hours")} if policy_raw.get("quiet_hours") else {})},
            policy=policy_raw,
            confirmed=confirmed,
            # A caller that supplies a clock must actually get it used: quiet
            # hours are wall-clock dependent, and the demo pins its clock so its
            # output does not change depending on when it runs.
            now=datetime.fromtimestamp(now) if now is not None else None,
        )

        if not decision.allowed:
            self._audit(person, action, decision.risk.value, "denied", decision.reason, args)
            return ActionResult(False, action, person.id if person else None, decision.risk.value,
                                decision.reason, {}, decision.requires_confirmation)

        # Identity gate: some actions need certainty, not a plausible guess.
        # A caller-supplied ``person_id`` that contradicts a confident estimate
        # is refused too — otherwise the confident verdict for one person could
        # authorise an account switch for another.
        contradicts = bool(
            person_id and estimate.person and person is not None
            and estimate.person != person.id
        )
        identity_gate_failed = action in IDENTITY_GATED and (
            person is None or estimate.decision is not Decision.CONFIDENT or contradicts
        )
        if identity_gate_failed:
            reason = (
                f"identity is confident about {estimate.person}, not {person.id}; "
                "ask the right person to confirm"
                if contradicts else
                "identity is not confident enough for this action; ask the person to "
                "confirm or speak a sentence so voice can verify"
            )
            self._audit(person, action, decision.risk.value, "needs_identity", reason, args)
            return ActionResult(False, action, person.id if person else None,
                                decision.risk.value, reason, {}, True)

        if self.observe_only:
            # Authorised, identity-gated and about to act: record what would
            # have happened and stop. This is what `steward shadow` reports on.
            reason = "shadow mode: would have run (nothing was executed)"
            self._audit(person, action, decision.risk.value, "shadow", reason, args)
            return ActionResult(True, action, person.id if person else None,
                                decision.risk.value, reason,
                                {"shadow": True, "would_execute": action})

        try:
            data = self._dispatch(action, args, person)
        except Exception as exc:  # noqa: BLE001 — surfaced to the model as text
            reason = f"{type(exc).__name__}: {exc}"
            self._audit(person, action, decision.risk.value, "error", reason, args)
            return ActionResult(False, action, person.id if person else None,
                                decision.risk.value, reason, {})

        if action.startswith(("desktop.", "accounts.")) and person is not None:
            # For a switch we care about the service (youtube), not the browser.
            app_key = args.get("service") or args.get("app") or ""
            if app_key:
                db.bump_usage(self.conn, person.id, str(app_key))

        self._audit(person, action, decision.risk.value, "ok", decision.reason, args)
        return ActionResult(True, action, person.id if person else None,
                            decision.risk.value, "ok", data)

    # -- dispatch ----------------------------------------------------------
    def _dispatch(self, action: str, args: dict[str, Any], person: Person | None) -> dict:
        who = person.id if person else "unknown"

        if action == "identity.status":
            return self.service.snapshot().to_dict()

        if action == "identity.explain":
            return self.service.explain()

        if action == "identity.confirm":
            target = str(args.get("person_id") or who)
            return self.service.confirm(target).to_dict()

        if action == "identity.enroll":
            if person is None:
                raise ActionError("enrolling requires a known person")
            paths = args.get("wav_paths") or []
            if not isinstance(paths, list) or not paths:
                raise ActionError("wav_paths must be a non-empty list of audio files")
            return self.service.enroll_voice(person.id, paths)

        if action == "home.read":
            return {"summary": summarize_states(self.ha.states())}

        if action == "home.control":
            entity_id = str(args.get("entity_id") or "")
            if "." not in entity_id:
                raise ActionError("entity_id must look like 'light.kitchen'")
            domain, service, data = map_state_to_service(entity_id, args.get("state", "on"))
            if domain == "lock" and service != "lock":
                raise ActionError("lock actions other than locking are refused")
            result = self.ha.call_service(domain, service, entity_id=entity_id, data=data)
            return {"entity_id": entity_id, "service": f"{domain}.{service}", "result": result}

        if action == "home.scene":
            wanted = str(args.get("scene") or args.get("name") or "").lower()
            scenes = self._scenes()
            entity_id = scenes.get(wanted) or (wanted if wanted.startswith("scene.") else "")
            if not entity_id:
                raise ActionError(
                    f"unknown scene {wanted!r}; configured: {sorted(scenes) or 'none'}"
                )
            self.ha.call_service("scene", "turn_on", entity_id=entity_id)
            return {"scene": wanted, "entity_id": entity_id}

        if action == "desktop.open_url":
            url = str(args.get("url") or "").strip()
            if not url:
                raise ActionError("url is required")
            result = browser.launch(
                who,
                root=self.profiles_root,
                app=str(args.get("app") or "chrome"),
                url=url,
                dry_run=self.dry_run,
            )
            return result.to_dict()

        if action == "desktop.open_service":
            service = str(args.get("service") or "").strip()
            result = browser.open_service(
                who,
                service,
                root=self.profiles_root,
                app=str(args.get("app") or "chrome"),
                dry_run=self.dry_run,
            )
            return result.to_dict()

        if action == "desktop.switch_account":
            service = str(args.get("service") or "").strip()
            if person is None:
                raise ActionError("cannot switch accounts without a known person")
            result = browser.open_service(
                person.id,
                service,
                root=self.profiles_root,
                app=str(args.get("app") or "chrome"),
                profile_directory=person.browser_profiles.get(str(args.get("app") or "chrome")),
                dry_run=self.dry_run,
            )
            data = result.to_dict()
            data["account"] = person.accounts.get(service)
            return data

        if action == "desktop.open_app":
            if person is not None:
                allowed = {a.lower() for a in person.apps}
                requested = str(args.get("app") or "")
                if allowed and requested.lower() not in allowed and not args.get("force"):
                    raise ActionError(
                        f"'{requested}' is not in {person.name}'s app list "
                        f"({', '.join(sorted(allowed))})"
                    )
            return app_adapter.launch_app(str(args.get("app") or ""), dry_run=self.dry_run)

        if action == "desktop.focus_app":
            return app_adapter.focus_app(str(args.get("app") or ""))

        if action == "accounts.list":
            if person is None:
                raise ActionError("no identified person")
            return {"person": person.id, "accounts": person.accounts}

        if action in ("home.lock.lock",):
            raise ActionError("locking is performed by Home Assistant automations, not the agent")

        raise ActionError(
            f"action {action!r} is not implemented by this build. "
            f"Known actions: identity.status, identity.explain, identity.confirm, "
            f"identity.enroll, home.read, home.control, home.scene, desktop.open_url, "
            f"desktop.open_service, desktop.switch_account, desktop.open_app, "
            f"desktop.focus_app, accounts.list."
        )

    def _audit(self, person: Person | None, action: str, risk: str, outcome: str,
               reason: str, args: dict) -> None:
        detail = {"reason": reason, "args": {k: v for k, v in args.items() if k != "token"}}
        db.audit(self.conn, person=person.id if person else None, action=action,
                 risk=risk, outcome=outcome, detail=detail)
