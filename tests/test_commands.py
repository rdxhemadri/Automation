"""The new commands are wired, and say something useful."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from steward.cli import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A real install shape: cwd contains steward.yaml, as after `init`."""
    monkeypatch.chdir(tmp_path)
    shutil.copy(ROOT / "steward.example.yaml", tmp_path / "steward.yaml")
    return tmp_path


def test_pilot_command_renders_a_report(site, capsys):
    code = main(["pilot", "--days", "1", "--db", str(site / "p.db")])
    out = capsys.readouterr().out
    assert code == 0
    assert "pilot report" in out
    assert "False accepts" in out


def test_pilot_json_is_machine_readable(site, capsys):
    code = main(["pilot", "--days", "1", "--json", "--db", str(site / "pj.db")])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert "identity" in payload and "cost" in payload


def test_replay_command_rejects_an_unknown_setting(site, capsys):
    code = main(["replay", "--set", "magic=1", "--db", str(site / "r.db")])
    assert code == 2
    assert "not replayable" in capsys.readouterr().out


def test_apply_plan_reports_drift_then_applies(site, monkeypatch, capsys):
    monkeypatch.setenv("HERMES_HOME", str(site / "hermes"))
    code = main(["apply"])
    assert code == 1
    assert "drift item" in capsys.readouterr().out
    code = main(["apply", "--apply"])
    assert code == 0
    assert "Applied" in capsys.readouterr().out


def test_apply_accepts_the_documented_plan_flag(site, monkeypatch, capsys):
    """README, Makefile and the pilot report all say `apply --plan`."""
    monkeypatch.setenv("HERMES_HOME", str(site / "hermes"))
    code = main(["apply", "--plan"])
    assert code == 1
    assert "drift item" in capsys.readouterr().out


def test_redteam_runs_against_a_throwaway_database(site, capsys):
    """Adversarial rows are synthetic and must not reach the site's metrics."""
    import sqlite3

    db_path = site / "site.db"
    assert main(["redteam", "--db", str(db_path)]) == 0
    assert "16/16 refused" in capsys.readouterr().out
    if not db_path.exists():
        return
    with sqlite3.connect(db_path) as conn:
        actions = {row[0] for row in conn.execute("select action from audit")}
    assert not {"system.shell", "finance.transfer", "home.alarm.disarm"} & actions


def test_ui_starts_and_announces_its_url(site, monkeypatch):
    """The crash this catches: `print(..., flush=True)` on a helper without it."""
    import socket
    import subprocess
    import sys

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [sys.executable, "-m", "steward.cli", "ui", "--no-open", "--port", str(port)],
        cwd=site, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        line = proc.stdout.readline() if proc.stdout else ""
        assert "Steward UI on" in line, line
        assert f":{port}/ui" in line
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_ui_reuses_a_running_daemon_instead_of_binding_the_port(
    site, monkeypatch, capsys
):
    """DEPLOYMENT.md runs `steward run` and `steward ui` side by side."""
    import io
    import urllib.request

    class Alive(io.BytesIO):
        status = 200

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: Alive(b"{}"))
    code = main(["ui", "--no-open"])
    out = capsys.readouterr().out
    assert code == 0
    assert "already answers" in out and "/ui" in out


def test_privacy_delete_requires_yes(site, capsys):
    code = main(["privacy", "delete", "arjun", "--db", str(site / "pr.db")])
    assert code == 2
    assert "--yes" in capsys.readouterr().out


def test_privacy_policy_can_be_written_to_a_file(site, capsys):
    target = site / "retention.md"
    code = main(["privacy", "policy", "--out", str(target)])
    assert code == 0
    assert "Data protection" in target.read_text()
    assert "wrote" in capsys.readouterr().out


def test_redteam_command_passes(site, capsys):
    code = main(["redteam", "--db", str(site / "rt.db")])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "refused and audited" in out


def test_doctor_json_is_consumable(site, capsys):
    code = main(["doctor", "--json", "--db", str(site / "d.db")])
    payload = json.loads(capsys.readouterr().out)
    assert payload["version"]
    assert isinstance(payload["checks"], list)
    assert "ok" in payload
    assert code in (0, 1)


def test_signal_key_prints_a_config_line(capsys):
    assert main(["signal-key", "kitchen-mic"]) == 0
    out = capsys.readouterr().out
    assert "kitchen-mic" in out
    assert "require_signature: true" in out


def test_cost_command_reports_without_calls(site, capsys):
    assert main(["cost", "--days", "1", "--db", str(site / "c.db")]) == 0
    out = capsys.readouterr().out
    assert "no calls recorded yet" in out
