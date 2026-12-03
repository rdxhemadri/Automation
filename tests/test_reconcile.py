"""Drift is reported in words, and only the fixable part is repaired."""

from __future__ import annotations

from steward import reconcile


def test_plan_finds_missing_profiles_and_wiring(config, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.chdir(tmp_path)
    drifts = reconcile.plan(config, env={"STEWARD_TOKEN": "t"})
    kinds = {drift.kind for drift in drifts}
    assert {"default-profile", "profile", "plugin", "browser"} <= kinds
    assert any(drift.subject == "arjun" for drift in drifts)
    assert all(isinstance(drift.detail, str) for drift in drifts)


def test_apply_repairs_fixable_drift_and_plan_becomes_clean(config, tmp_path,
                                                            monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.chdir(tmp_path)
    env = {"STEWARD_TOKEN": "t"}
    drifts = reconcile.plan(config, env=env)
    assert drifts
    fixed = reconcile.apply(config, drifts, env=env)
    assert fixed
    assert reconcile.plan(config, env=env) == []
    profile = tmp_path / "hermes" / "profiles" / "arjun"
    assert (profile / "config.yaml").exists()
    assert (profile / "SOUL.md").exists()
    assert (tmp_path / "var" / "browser-profiles" / "arjun" / "chrome").is_dir()


def test_a_hand_edited_soul_file_is_reported(config, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.chdir(tmp_path)
    env = {"STEWARD_TOKEN": "t"}
    reconcile.apply(config, reconcile.plan(config, env=env), env=env)
    soul = tmp_path / "hermes" / "profiles" / "arjun" / "SOUL.md"
    soul.write_text("# edited by hand\n", encoding="utf-8")
    drifts = reconcile.plan(config, env=env)
    assert any(drift.kind == "soul" and "edited outside" in drift.detail for drift in drifts)


def test_an_orphan_profile_is_reported_but_never_deleted(config, tmp_path,
                                                         monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.chdir(tmp_path)
    env = {"STEWARD_TOKEN": "t"}
    reconcile.apply(config, reconcile.plan(config, env=env), env=env)
    orphan = tmp_path / "hermes" / "profiles" / "oldflatmate"
    orphan.mkdir(parents=True)
    drifts = reconcile.plan(config, env=env)
    orphan_drift = [d for d in drifts if d.kind == "orphan"]
    assert orphan_drift and orphan_drift[0].fixable is False
    reconcile.apply(config, drifts, env=env)
    assert orphan.exists()


def test_render_says_when_there_is_nothing_to_do():
    assert "No drift" in reconcile.render([])
