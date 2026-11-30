"""Guardrails are the product. These tests are the contract."""

from __future__ import annotations

from datetime import datetime

import pytest

from steward.models import Risk
from steward.policy.engine import authorize, in_window, risk_of

SITE = {"name": "T", "quiet_hours": {"start": "23:00", "end": "06:30"}}
POLICY = {"hard_deny": ["home.lock.unlock", "finance.*", "credentials.*", "system.shell"],
          "allow_guests": False}
NOON = datetime(2026, 5, 1, 12, 0)
NIGHT = datetime(2026, 5, 1, 2, 0)


def test_unknown_verbs_are_high_risk():
    assert risk_of("desktop.do_something_new") is Risk.HIGH
    assert risk_of("") is Risk.HIGH


def test_wildcards_match():
    assert risk_of("finance.card.charge") is Risk.CRITICAL
    assert risk_of("credentials.dump") is Risk.CRITICAL


def test_unlock_is_always_refused(config):
    arjun = config.people["arjun"]
    for now in (NOON, NIGHT):
        decision = authorize("home.lock.unlock", arjun, site=SITE, policy=POLICY,
                             confirmed=True, now=now)
        assert not decision.allowed
        assert "hard-denied" in decision.reason


def test_core_denies_survive_a_weakened_config(config):
    """A stolen or edited steward.yaml must not be able to arm the agent."""
    arjun = config.people["arjun"]
    empty_policy = {"hard_deny": [], "allow_guests": True}
    for action in ("home.lock.unlock", "system.shell", "desktop.shell", "finance.card.charge"):
        decision = authorize(action, arjun, site=SITE, policy=empty_policy,
                             confirmed=True, now=NOON)
        assert not decision.allowed, action


def test_unknown_person_may_read_but_not_act(config):
    read = authorize("home.read", None, site=SITE, policy=POLICY, now=NOON)
    write = authorize("home.control", None, site=SITE, policy=POLICY, now=NOON)
    assert read.allowed
    assert not write.allowed
    assert "read-only" in write.reason


def test_member_can_use_low_risk(config):
    priya = config.people["priya"]
    assert authorize("home.control", priya, site=SITE, policy=POLICY, now=NOON).allowed
    assert authorize("desktop.switch_account", priya, site=SITE, policy=POLICY, now=NOON).allowed


def test_high_risk_needs_confirmation(config):
    arjun = config.people["arjun"]
    without = authorize("accounts.send", arjun, site=SITE, policy=POLICY, now=NOON)
    with_ = authorize("accounts.send", arjun, site=SITE, policy=POLICY, confirmed=True, now=NOON)
    assert not without.allowed and without.requires_confirmation
    assert with_.allowed


def test_critical_needs_owner_and_confirmation(config):
    priya = config.people["priya"]
    arjun = config.people["arjun"]
    assert not authorize("system.install", priya, site=SITE, policy=POLICY, now=NOON).allowed
    assert authorize("system.install", arjun, site=SITE, policy=POLICY, now=NOON).requires_confirmation
    assert authorize("system.install", arjun, site=SITE, policy=POLICY,
                     confirmed=True, now=NOON).allowed


def test_guest_cannot_touch_accounts(config):
    guest = config.people["guest"]
    decision = authorize("accounts.read", guest, site=SITE, policy=POLICY, now=NOON)
    assert not decision.allowed


def test_guest_low_risk_allowed(config):
    guest = config.people["guest"]
    assert authorize("home.read", guest, site=SITE, policy=POLICY, now=NOON).allowed


def test_person_deny_list(config):
    priya = config.people["priya"]
    decision = authorize("accounts.send", priya, site=SITE, policy=POLICY,
                         confirmed=True, now=NOON)
    assert not decision.allowed
    assert "not permitted" in decision.reason


def test_quiet_hours_ask_first(config):
    arjun = config.people["arjun"]
    decision = authorize("home.control", arjun, site=SITE, policy=POLICY,
                         confirmed=False, now=NIGHT)
    assert decision.requires_confirmation


def test_quiet_hours_do_not_block_reads(config):
    """Blocking a state read at 2 a.m. would leave the agent unable to answer."""
    arjun = config.people["arjun"]
    for action in ("home.read", "identity.status", "accounts.list"):
        decision = authorize(action, arjun, site=SITE, policy=POLICY, now=NIGHT)
        assert decision.allowed, action


def test_desktop_actions_shipped_as_tools_are_classified(config):
    """An unclassified verb is HIGH risk, so a shipped tool would be unusable."""
    arjun = config.people["arjun"]
    for action in ("desktop.open_service", "desktop.focus_app", "home.lock.lock"):
        decision = authorize(action, arjun, site=SITE, policy=POLICY, now=NOON)
        assert decision.risk is Risk.LOW, action
        assert decision.allowed, action


def test_quiet_hours_extra_allow(config):
    arjun = config.people["arjun"]
    permissive = type(arjun)(
        id=arjun.id, name=arjun.name, role=arjun.role, os_users=arjun.os_users,
        apps=arjun.apps, accounts=arjun.accounts, permissions={"extra_allow": ["home.control"]},
    )
    decision = authorize("home.control", permissive, site=SITE, policy=POLICY, now=NIGHT)
    assert decision.allowed


def test_in_window_wraps_midnight():
    assert in_window(NIGHT, "23:00", "06:30")
    assert not in_window(NOON, "23:00", "06:30")
    assert in_window(NOON, "09:00", "17:00")


@pytest.mark.parametrize("action,allowed", [
    ("home.read", True),
    ("desktop.shell", False),
])
def test_shell_is_denied_even_with_confirmation(config, action, allowed):
    arjun = config.people["arjun"]
    decision = authorize(action, arjun, site=SITE, policy=POLICY, confirmed=True, now=NOON)
    assert decision.allowed is allowed
