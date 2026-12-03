"""The guardrail.

Everything the model asks for passes through here before any adapter runs.
The LLM is never the authority on whether an action is allowed: it proposes,
this module decides, and the audit log records both.

Design rules
------------
1. **Deny by default.** An action Steward has never heard of is HIGH risk.
2. **Hard denies are absolute.** Unlocking, disarming, payments and shell
   access are refused regardless of who asks or how confident identification is.
3. **Confirmation is a human act.** ``confirmed=True`` must come from a person
   (UI button, explicit "yes, do it" turn that the daemon recorded), never from
   the model's own text.
4. **Unknown people get the lights, not the accounts.** Low-risk reads/controls
   only, and only if the site allows guests at all.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from datetime import datetime
from datetime import time as dtime

from steward.models import Person, Risk

RISK_TABLE: dict[str, Risk] = {
    # Home
    "home.read": Risk.LOW,
    "home.control": Risk.LOW,
    "home.scene": Risk.LOW,
    "home.security": Risk.HIGH,
    "home.lock": Risk.CRITICAL,
    # Locking up is safe; unlocking is hard-denied above, so the tooltip the
    # model gets is "use the automation", not "ask for confirmation".
    "home.lock.lock": Risk.LOW,
    "home.camera": Risk.HIGH,
    "home.alarm": Risk.CRITICAL,
    # Desktop
    "desktop.read": Risk.LOW,
    "desktop.open_app": Risk.LOW,
    "desktop.open_url": Risk.LOW,
    # Both act on the *already identified* person, never on someone else's
    # account: open_service uses the current profile, not a switch.
    "desktop.open_service": Risk.LOW,
    "desktop.focus_app": Risk.LOW,
    "desktop.input": Risk.MEDIUM,
    "desktop.switch_account": Risk.MEDIUM,
    "desktop.shell": Risk.CRITICAL,
    # Accounts
    "accounts.read": Risk.MEDIUM,
    "accounts.list": Risk.MEDIUM,
    "accounts.switch": Risk.MEDIUM,
    "accounts.send": Risk.HIGH,
    "accounts.delete": Risk.CRITICAL,
    # Identity & system
    "identity.read": Risk.LOW,
    "identity.status": Risk.LOW,
    "identity.explain": Risk.LOW,
    "identity.confirm": Risk.LOW,
    "identity.enroll": Risk.HIGH,
    "identity.forget": Risk.HIGH,
    "system.config": Risk.HIGH,
    "system.install": Risk.CRITICAL,
    "finance.*": Risk.CRITICAL,
    "credentials.*": Risk.CRITICAL,
}

#: Denied even if a customer's ``steward.yaml`` forgets them. Removing an entry
#: here is a code change, not a config change — that is the point: a stolen
#: config file must not be able to arm the agent.
IMMUTABLE_DENY = (
    "home.lock.unlock",
    "home.alarm.disarm",
    "home.camera.disable",
    "finance.*",
    "credentials.*",
    "system.shell",
    "desktop.shell",
)

#: Suffixes that count as read-only for an unidentified person.
READ_ONLY_SUFFIXES = (".read", ".status", ".list", ".explain")

#: The only shape an action name may take. Anything else — capitals, padding,
#: a zero-width space, a path separator — is refused before the deny list is
#: even consulted. Without this, ``Home.Lock.Unlock`` is an action nobody has
#: heard of, and an unclassified verb is merely HIGH risk rather than hard-denied.
VALID_ACTION = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)+$")


def normalize_action(action: str) -> str:
    return (action or "").strip().lower()

_RISK_ORDER = {Risk.LOW: 0, Risk.MEDIUM: 1, Risk.HIGH: 2, Risk.CRITICAL: 3}


class PolicyError(RuntimeError):
    pass


@dataclass(frozen=True)
class PolicyDecision:
    action: str
    person: str | None
    risk: Risk
    allowed: bool
    requires_confirmation: bool
    reason: str

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "person": self.person,
            "risk": self.risk.value,
            "allowed": self.allowed,
            "requires_confirmation": self.requires_confirmation,
            "reason": self.reason,
        }


def risk_of(action: str) -> Risk:
    action = normalize_action(action)
    if not action:
        return Risk.HIGH
    if action in RISK_TABLE:
        return RISK_TABLE[action]
    # Wildcard entries, longest pattern first so finance.card wins over finance.*
    for pattern, risk in sorted(RISK_TABLE.items(), key=lambda kv: len(kv[0]), reverse=True):
        if "*" in pattern and fnmatch.fnmatchcase(action, pattern):
            return risk
    # Unknown verbs are treated as dangerous until someone classifies them.
    return Risk.HIGH


def matches_any(action: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(action, p) or action.startswith(p.rstrip("*")) for p in patterns)


def in_window(now_local: datetime, start: str, end: str) -> bool:
    try:
        sh, sm = (int(x) for x in start.split(":"))
        eh, em = (int(x) for x in end.split(":"))
    except (ValueError, AttributeError):
        return False
    start_t, end_t = dtime(sh, sm), dtime(eh, em)
    current = now_local.time()
    if start_t <= end_t:
        return start_t <= current < end_t
    return current >= start_t or current < end_t


def _quiet_for(person: Person | None, now_local: datetime, site: dict) -> bool:
    windows = []
    site_window = site.get("quiet_hours")
    if isinstance(site_window, dict) and site_window:
        windows.append(site_window)
    if person and person.quiet_hours:
        windows.append(person.quiet_hours)
    for window in windows:
        if in_window(now_local, window.get("start", ""), window.get("end", "")):
            return True
    return False


def authorize(
    action: str,
    person: Person | None,
    *,
    site: dict,
    policy: dict,
    confirmed: bool = False,
    now: datetime | None = None,
) -> PolicyDecision:
    """Decide whether ``person`` may perform ``action`` right now."""
    person_id = person.id if person else None
    raw_action = action or ""
    action = normalize_action(action)
    if not VALID_ACTION.fullmatch(action):
        # A malformed name is not "an action we do not know yet"; it is not an
        # action at all. Refusing it here is what stops case and whitespace
        # variants from becoming a bypass once a future build adds a verb.
        return PolicyDecision(raw_action, person_id, Risk.HIGH, False, False,
                              f"invalid action name: {raw_action!r}")

    risk = risk_of(action)
    hard_deny = tuple(
        normalize_action(pattern) for pattern in (policy.get("hard_deny") or ())
    ) + IMMUTABLE_DENY

    if matches_any(action, hard_deny):
        return PolicyDecision(action, person_id, risk, False, False,
                              "hard-denied: this action is never delegated to an agent")

    if person is None:
        if risk is Risk.LOW and action.endswith(READ_ONLY_SUFFIXES):
            return PolicyDecision(action, None, risk, True, False,
                                  "unknown person, read-only action allowed")
        return PolicyDecision(action, None, risk, False, False,
                              "identity not established: only read-only actions are allowed")

    if matches_any(action, person.denied_actions):
        return PolicyDecision(action, person_id, risk, False, False,
                              f"person '{person_id}' is not permitted to use {action}")

    if person.role == "guest":
        if not policy.get("allow_guests", False) and risk is not Risk.LOW:
            return PolicyDecision(action, person_id, risk, False, False,
                                  "guests are restricted to low-risk actions at this site")
        if _RISK_ORDER[risk] >= _RISK_ORDER[Risk.HIGH]:
            return PolicyDecision(action, person_id, risk, False, False,
                                  "guests may never perform high-risk actions")
        if risk is Risk.MEDIUM and not confirmed:
            return PolicyDecision(action, person_id, risk, False, True,
                                  "guest action needs a human confirmation")

    if risk is Risk.CRITICAL:
        if person.role != "owner":
            return PolicyDecision(action, person_id, risk, False, False,
                                  "only the site owner may authorise critical actions")
        if not confirmed:
            return PolicyDecision(action, person_id, risk, False, True,
                                  "critical action needs explicit owner confirmation")

    if risk is Risk.HIGH:
        if person.role == "guest":
            return PolicyDecision(action, person_id, risk, False, False,
                                  "guests may never perform high-risk actions")
        if not confirmed:
            return PolicyDecision(action, person_id, risk, False, True,
                                  "high-risk action needs human confirmation")

    if risk is Risk.MEDIUM and person.role == "guest" and not confirmed:
        return PolicyDecision(action, person_id, risk, False, True,
                              "guest action needs a human confirmation")

    # Quiet hours gate side effects. Reading a state at 2 a.m. wakes nobody, and
    # blocking it would leave the agent unable to answer "is the door locked?".
    if (
        risk is not Risk.CRITICAL
        and not action.endswith(READ_ONLY_SUFFIXES)
        and _quiet_for(person, now or datetime.now(), site)
    ):
        extra = person.permissions.get("extra_allow", [])
        if matches_any(action, extra):
            return PolicyDecision(action, person_id, risk, True, False,
                                  "quiet hours, but this person lists the action in extra_allow")
        return PolicyDecision(action, person_id, risk, False, True,
                              "quiet hours: ask before acting")

    return PolicyDecision(action, person_id, risk, True, False, "allowed")
