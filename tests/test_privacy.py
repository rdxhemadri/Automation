"""Export, delete and the retention document a client's counsel will read."""

from __future__ import annotations

import json

from steward import db, privacy


def seed(conn):
    db.save_embedding(conn, "arjun", "voice", [0.1] * 192, samples=4)
    db.record_signal(conn, {"kind": "voice", "person": "arjun", "score": 0.9,
                            "source": "mic"})
    db.record_decision(conn, {"person": "arjun", "decision": "confident",
                              "confidence": 0.9})
    db.bump_usage(conn, "arjun", "youtube")
    db.audit(conn, person="arjun", action="home.read", risk="low", outcome="ok")


def test_export_includes_history_but_never_the_embedding(config, conn):
    seed(conn)
    payload = privacy.export(config, conn, "arjun")
    assert payload["person"]["id"] == "arjun"
    assert len(payload["data"]["signals"]) == 1
    assert payload["biometrics"]["kinds"] == ["voice"]
    assert payload["biometrics"]["vectors_included"] is False
    text = json.dumps(payload)
    assert "vector" not in text.lower() or "vectors_included" in text
    assert "0.1, 0.1" not in text


def test_export_writes_a_file(config, conn, tmp_path):
    seed(conn)
    target = privacy.write_export(config, conn, "arjun", tmp_path / "export.json")
    assert target.exists()
    assert json.loads(target.read_text())["person"]["id"] == "arjun"


def test_delete_removes_biometrics_and_history_and_pseudonymises_audit(config, conn):
    seed(conn)
    result = privacy.delete(config, conn, "arjun")
    assert result["deleted"]["enrollments"] == 1
    assert result["deleted"]["signals"] == 1
    assert db.load_embedding(conn, "arjun", "voice") is None
    assert db.recent_signals(conn, 3600) == []
    rows = db.recent_audit(conn, limit=10)
    assert rows and rows[0]["person"].startswith("deleted:")
    assert "arjun" not in (rows[0]["person"] or "")


def test_unknown_person_is_a_clear_error(config, conn):
    try:
        privacy.export(config, conn, "stranger")
    except privacy.PrivacyError as exc:
        assert "unknown person" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected PrivacyError")


def test_policy_document_quotes_this_install(config):
    config.privacy = {"controller": "Rao Residence", "contact": "privacy@example.com"}
    text = privacy.policy_document(config)
    assert "Rao Residence" in text
    assert "privacy@example.com" in text
    assert "90 days" in text  # default audit retention
    assert "never stored by steward" in text.lower()


def test_delete_can_remove_profile_directories(config, conn, tmp_path, monkeypatch):
    seed(conn)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.chdir(tmp_path)
    profile = tmp_path / "hermes" / "profiles" / "arjun"
    profile.mkdir(parents=True)
    browser = tmp_path / "var" / "browser-profiles" / "arjun" / "chrome"
    browser.mkdir(parents=True)
    result = privacy.delete(config, conn, "arjun", files=True)
    assert not profile.exists()
    assert not browser.exists()
    assert result["files_removed"]
