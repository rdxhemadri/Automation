"""The executor is the single choke point — prove each rule holds there."""

from __future__ import annotations

import time

from steward import db
from steward.actions import ActionExecutor
from steward.identity.service import IdentityService
from steward.models import Signal, SignalKind


def make_executor(config, conn, fake_ha, tmp_path):
    service = IdentityService(config, conn)
    return ActionExecutor(config, service, conn, ha=fake_ha,
                          profiles_root=tmp_path / "profiles", dry_run=True), service


def test_a_supplied_clock_also_governs_identity(config, conn, fake_ha, tmp_path):
    """The demo pins its clock; the identity gate has to use the same one.

    A signal ingested at the pinned clock is fresh there and long expired at the
    real clock, so the two calls below disagree on purpose. If the gate reads the
    wall clock instead, the pinned-clock call is refused — which is exactly the
    bug this pins down.
    """
    executor, service = make_executor(config, conn, fake_ha, tmp_path)
    pinned = time.time() - 4_000
    service.ingest(Signal(kind=SignalKind.VOICE, person="arjun", score=0.95,
                          source="test", at=pinned))

    args = {"service": "youtube", "app": "chrome"}
    assert executor.execute("desktop.switch_account", args, person_id="arjun",
                            now=pinned).ok
    stale = executor.execute("desktop.switch_account", args, person_id="arjun")
    assert not stale.ok and "confident" in stale.reason


def test_home_read_returns_summary(config, conn, fake_ha, tmp_path):
    executor, _ = make_executor(config, conn, fake_ha, tmp_path)
    result = executor.execute("home.read", person_id="arjun")
    assert result.ok
    assert "light.kitchen" in result.data["summary"]


def test_home_control_calls_the_hub(config, conn, fake_ha, tmp_path):
    executor, _ = make_executor(config, conn, fake_ha, tmp_path)
    executor.execute("identity.confirm", person_id="arjun")
    result = executor.execute("home.control", {"entity_id": "light.kitchen", "state": "on"})
    assert result.ok
    assert fake_ha.calls == [("light", "turn_on", "light.kitchen", {})]


def test_home_scene_resolves_name(config, conn, fake_ha, tmp_path):
    executor, _ = make_executor(config, conn, fake_ha, tmp_path)
    executor.execute("identity.confirm", person_id="arjun")
    result = executor.execute("home.scene", {"scene": "movie"})
    assert result.ok
    assert fake_ha.calls[-1][2] == "scene.movie"


def test_unknown_scene_is_a_clear_error(config, conn, fake_ha, tmp_path):
    executor, _ = make_executor(config, conn, fake_ha, tmp_path)
    executor.execute("identity.confirm", person_id="arjun")
    result = executor.execute("home.scene", {"scene": "disco"})
    assert not result.ok
    assert "unknown scene" in result.reason


def test_account_switch_without_identity_is_gated(config, conn, fake_ha, tmp_path):
    executor, _ = make_executor(config, conn, fake_ha, tmp_path)
    result = executor.execute("desktop.switch_account",
                              {"service": "youtube", "app": "chrome"},
                              person_id="arjun")
    assert not result.ok
    assert result.requires_confirmation
    assert "not confident" in result.reason


def test_account_switch_after_confirmation_uses_person_profile(config, conn, fake_ha, tmp_path):
    executor, service = make_executor(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    result = executor.execute("desktop.switch_account",
                              {"service": "youtube", "app": "chrome"})
    assert result.ok, result.reason
    assert "arjun" in result.data["user_data_dir"]
    assert result.data["account"] == "arjun@example.com"


def test_unlisted_app_is_refused(config, conn, fake_ha, tmp_path):
    executor, service = make_executor(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    result = executor.execute("desktop.open_app", {"app": "vlc"})
    assert not result.ok
    assert "not in Arjun's app list" in result.reason


def test_listed_app_is_allowed(config, conn, fake_ha, tmp_path):
    executor, service = make_executor(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    result = executor.execute("desktop.open_app", {"app": "Spotify"})
    assert result.ok, result.reason


def test_high_risk_action_needs_confirmation(config, conn, fake_ha, tmp_path):
    executor, service = make_executor(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    refused = executor.execute("accounts.send", {"to": "x"})
    assert not refused.ok and refused.requires_confirmation
    assert "confirmation" in refused.reason
    # With a human confirmation the policy gate opens; this build ships no
    # messaging adapter, so the failure must be the missing integration only.
    allowed = executor.execute("accounts.send", {"to": "x"}, confirmed=True)
    assert not allowed.requires_confirmation
    assert "not implemented" in allowed.reason


def test_hard_denied_action_never_runs(config, conn, fake_ha, tmp_path):
    executor, service = make_executor(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    result = executor.execute("home.lock.unlock", {"entity_id": "lock.front"}, confirmed=True)
    assert not result.ok
    assert "hard-denied" in result.reason


def test_every_attempt_is_audited(config, conn, fake_ha, tmp_path):
    executor, service = make_executor(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    executor.execute("home.read")
    executor.execute("home.lock.unlock", confirmed=True)
    rows = db.recent_audit(conn, limit=20)
    assert any(r["outcome"] == "ok" for r in rows)
    assert any(r["outcome"] == "denied" for r in rows)


def test_usage_is_recorded_for_personalisation(config, conn, fake_ha, tmp_path):
    executor, service = make_executor(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    executor.execute("desktop.switch_account", {"service": "youtube", "app": "chrome"})
    rows = db.usage_counts(conn)
    assert any(r["person"] == "arjun" and r["app"] == "youtube" for r in rows)
