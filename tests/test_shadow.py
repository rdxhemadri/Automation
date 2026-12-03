"""Shadow mode must authorise, record, and touch nothing."""

from __future__ import annotations

import time

from steward import db, shadow
from steward.actions import ActionExecutor
from steward.identity.service import IdentityService


def make(config, conn, fake_ha, tmp_path):
    service = IdentityService(config, conn)
    executor = ActionExecutor(config, service, conn, ha=fake_ha,
                              profiles_root=tmp_path / "profiles",
                              dry_run=True, observe_only=True)
    return executor, service


def test_an_allowed_action_is_recorded_and_not_executed(config, conn, fake_ha, tmp_path):
    executor, service = make(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    result = executor.execute("home.control",
                              {"entity_id": "light.kitchen", "state": "on"})
    assert result.ok
    assert "shadow" in result.reason
    assert result.data["shadow"] is True
    assert fake_ha.calls == []


def test_a_refusal_is_still_a_refusal_in_shadow_mode(config, conn, fake_ha, tmp_path):
    executor, service = make(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    result = executor.execute("home.lock.unlock", {}, confirmed=True)
    assert not result.ok
    assert "hard-denied" in result.reason


def test_report_separates_would_run_would_ask_and_refused(config, conn, fake_ha, tmp_path):
    executor, service = make(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    start = time.time()
    executor.execute("home.control", {"entity_id": "light.kitchen", "state": "on"})
    executor.execute("accounts.send", {"to": "x"})
    executor.execute("home.lock.unlock", {}, confirmed=True)
    data = shadow.report(conn, since=start - 1)
    assert data["would_run"] == 1
    assert data["would_ask"] == 1
    assert data["refused"] == 1
    assert data["by_action"]["home.lock.unlock"]["refused"] == 1
    text = shadow.render(data)
    assert "would have done" in text.lower()
    assert "Sign-off" in text


def test_shadow_rows_are_audited_as_shadow(config, conn, fake_ha, tmp_path):
    executor, service = make(config, conn, fake_ha, tmp_path)
    service.confirm("arjun")
    executor.execute("home.read")
    rows = db.recent_audit(conn, limit=10)
    assert any(row["outcome"] == "shadow" for row in rows)
