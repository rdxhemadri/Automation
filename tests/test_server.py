"""The daemon is the only process holding secrets; check its surface."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from steward.server import create_app

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(config, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", TOKEN)
    app = create_app(config, db_path=str(tmp_path / "api.db"))
    return TestClient(app)


def test_healthz_is_open(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_a_daemon_without_a_token_says_so_instead_of_crashing(config, tmp_path, monkeypatch):
    """503, not 500: unconfigured is not the same failure as broken."""
    monkeypatch.delenv("STEWARD_TOKEN", raising=False)
    monkeypatch.setattr("steward.server.TOKEN", "")
    app = create_app(config, db_path=str(tmp_path / "no-token.db"))
    response = TestClient(app).get("/v1/identity")
    assert response.status_code == 503
    assert "STEWARD_TOKEN" in response.json()["detail"]


def test_identity_requires_a_token(client):
    assert client.get("/v1/identity").status_code == 401
    assert client.get("/v1/identity", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/v1/identity", headers=AUTH).status_code == 200


def test_signal_ingest_changes_the_estimate(client):
    response = client.post("/v1/signals", headers=AUTH,
                           json={"kind": "voice", "person": "arjun", "score": 0.95})
    assert response.status_code == 200
    payload = response.json()["estimate"]
    assert payload["person"] == "arjun"
    assert payload["decision"] == "confident"


def test_unknown_signal_kind_is_rejected(client):
    response = client.post("/v1/signals", headers=AUTH,
                           json={"kind": "aura", "person": "arjun", "score": 0.9})
    assert response.status_code == 400


def test_out_of_range_score_is_rejected(client):
    response = client.post("/v1/signals", headers=AUTH,
                           json={"kind": "voice", "person": "arjun", "score": 3})
    assert response.status_code == 422


def test_confirm_makes_identity_confident(client):
    assert client.post("/v1/identity/confirm", headers=AUTH,
                       json={"person_id": "priya"}).status_code == 200
    identity = client.get("/v1/identity", headers=AUTH).json()
    assert identity["estimate"]["person"] == "priya"
    assert identity["context"]["hermes_profile"] == "priya"


def test_unknown_person_confirm_is_404(client):
    assert client.post("/v1/identity/confirm", headers=AUTH,
                       json={"person_id": "stranger"}).status_code == 404


def test_people_listing_hides_nothing_sensitive(client):
    payload = client.get("/v1/people", headers=AUTH).json()
    ids = {p["id"] for p in payload["people"]}
    assert {"arjun", "priya", "guest"} <= ids
    assert all("devices" not in p for p in payload["people"])
    # Account labels are PII; the list is a directory, not a contacts export.
    assert all("accounts" not in p for p in payload["people"])


def test_account_labels_are_only_visible_to_the_identified_person(client):
    client.post("/v1/identity/confirm", headers=AUTH, json={"person_id": "arjun"})

    mine = client.get("/v1/people?person=self", headers=AUTH).json()["person"]
    assert mine["id"] == "arjun"
    assert mine["accounts"]["youtube"] == "arjun@example.com"

    other = client.get("/v1/people?person=priya", headers=AUTH).json()["person"]
    assert other["accounts"]["youtube"] == "hidden"
    assert set(other["accounts"]) == {"youtube"}


def test_nobody_identified_means_no_account_labels(client):
    payload = client.get("/v1/people?person=arjun", headers=AUTH).json()["person"]
    assert payload["accounts"]["youtube"] == "hidden"


def test_action_route_reports_policy_refusal(client):
    response = client.post("/v1/actions", headers=AUTH,
                           json={"action": "home.lock.unlock", "confirmed": True})
    body = response.json()
    assert body["ok"] is False
    assert "hard-denied" in body["reason"]


def test_identity_status_action_works(client):
    client.post("/v1/identity/confirm", headers=AUTH, json={"person_id": "arjun"})
    body = client.post("/v1/actions", headers=AUTH,
                       json={"action": "identity.status", "person_id": "arjun"}).json()
    assert body["ok"] is True
    assert body["data"]["person"] == "arjun"


def test_voice_clip_must_be_valid_base64(client):
    response = client.post("/v1/signals/voice", headers=AUTH,
                           json={"wav_b64": "not base64!!"})
    assert response.status_code == 400
    assert "base64" in response.json()["detail"]


def test_an_oversized_voice_clip_is_refused_before_decoding(client):
    import base64

    too_big = base64.b64encode(b"\x00" * (26 * 1024 * 1024)).decode()
    response = client.post("/v1/signals/voice", headers=AUTH,
                           json={"wav_b64": too_big})
    assert response.status_code == 413


def test_voice_without_audio_or_a_path_is_a_clear_error(client):
    response = client.post("/v1/signals/voice", headers=AUTH, json={})
    assert response.status_code == 400
    assert "audio file not found" in response.json()["detail"]


def test_audit_is_recorded(client):
    client.post("/v1/actions", headers=AUTH, json={"action": "home.lock.unlock", "confirmed": True})
    rows = client.get("/v1/audit", headers=AUTH).json()["audit"]
    assert rows and rows[0]["action"] == "home.lock.unlock"
