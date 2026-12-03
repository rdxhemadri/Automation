"""A signal is only evidence if the sensor can prove it sent it."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from steward import provenance
from steward.config import ConfigError, parse_config
from steward.models import SignalKind
from steward.server import create_app

KEY = "mic-key-that-is-long-enough"
AUTH = {"Authorization": "Bearer test-token"}


def signed_config(raw):
    raw["identity"].update({
        "require_signature": True,
        "sources": {"kitchen-mic": KEY},
        "max_age_by_kind": {"voice": 120},
    })
    return parse_config(raw)


def test_signature_round_trip():
    now = time.time()
    signature = provenance.sign(KEY, kind="voice", person="arjun", score=0.94,
                                at=now, source="kitchen-mic", nonce="n1")
    assert provenance.verify(KEY, signature, kind="voice", person="arjun",
                             score=0.94, at=now, source="kitchen-mic", nonce="n1")
    assert not provenance.verify(KEY, signature, kind="voice", person="priya",
                                 score=0.94, at=now, source="kitchen-mic", nonce="n1")


def test_short_keys_are_refused_at_config_time(raw):
    raw["identity"]["sources"] = {"mic": "short"}
    with pytest.raises(ConfigError, match="at least 16"):
        parse_config(raw)


def test_signature_without_sources_is_a_config_error(raw):
    raw["identity"]["require_signature"] = True
    with pytest.raises(ConfigError, match="sources is empty"):
        parse_config(raw)


def test_unknown_source_is_refused(raw):
    config = signed_config(raw)
    with pytest.raises(provenance.ProvenanceError, match="unknown signal source"):
        provenance.check(config.identity, kind=SignalKind.VOICE, person="arjun",
                         score=0.9, at=time.time(), source="laptop")


def test_stale_signal_is_refused(raw):
    config = signed_config(raw)
    old = time.time() - 600
    payload = provenance.signed_payload(KEY, kind="voice", person="arjun",
                                        score=0.9, source="kitchen-mic", at=old)
    with pytest.raises(provenance.ProvenanceError, match="old"):
        provenance.check(config.identity, kind=SignalKind.VOICE, person="arjun",
                         score=0.9, at=old, source="kitchen-mic",
                         nonce=payload["nonce"], signature=payload["signature"])


def test_server_accepts_a_signed_signal(raw, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    config = signed_config(raw)
    client = TestClient(create_app(config, db_path=str(tmp_path / "signed.db")))
    payload = provenance.signed_payload(KEY, kind="voice", person="arjun",
                                        score=0.95, source="kitchen-mic")
    response = client.post("/v1/signals", headers=AUTH, json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["estimate"]["person"] == "arjun"


def test_server_refuses_a_forged_signature_and_audits_it(raw, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    config = signed_config(raw)
    client = TestClient(create_app(config, db_path=str(tmp_path / "forged.db")))
    payload = provenance.signed_payload("a-different-key-of-length", kind="voice",
                                        person="arjun", score=0.99,
                                        source="kitchen-mic")
    response = client.post("/v1/signals", headers=AUTH, json=payload)
    assert response.status_code == 403
    assert "signature" in response.json()["detail"]
    rows = client.get("/v1/audit", headers=AUTH).json()["audit"]
    assert any(row["action"] == "signal.ingest" and row["outcome"] == "denied" for row in rows)


def test_server_refuses_a_replayed_nonce(raw, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    config = signed_config(raw)
    client = TestClient(create_app(config, db_path=str(tmp_path / "replay.db")))
    payload = provenance.signed_payload(KEY, kind="voice", person="arjun",
                                        score=0.95, source="kitchen-mic")
    assert client.post("/v1/signals", headers=AUTH, json=payload).status_code == 200
    again = client.post("/v1/signals", headers=AUTH, json=payload)
    assert again.status_code == 403
    assert "replayed" in again.json()["detail"]


def test_unsigned_signal_is_refused_when_a_key_is_required(raw, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    config = signed_config(raw)
    client = TestClient(create_app(config, db_path=str(tmp_path / "unsigned.db")))
    response = client.post("/v1/signals", headers=AUTH, json={
        "kind": "voice", "person": "arjun", "score": 0.95, "source": "kitchen-mic",
    })
    assert response.status_code == 403
    assert "unsigned" in response.json()["detail"]


def test_healthz_reports_that_signatures_are_required(raw, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    config = signed_config(raw)
    client = TestClient(create_app(config, db_path=str(tmp_path / "health.db")))
    assert client.get("/healthz").json()["signature_required"] is True
