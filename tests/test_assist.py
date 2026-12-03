"""Assist is a translation layer: same policy, same refusals, spoken."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from steward.actions import ActionExecutor
from steward.assist import answer, create_app
from steward.identity.service import IdentityService

AUTH = {"Authorization": "Bearer test-token"}


@pytest.fixture
def rig(config, conn, fake_ha, tmp_path):
    service = IdentityService(config, conn)
    executor = ActionExecutor(config, service, conn, ha=fake_ha,
                              profiles_root=tmp_path / "profiles", dry_run=True)
    service.confirm("arjun")
    return config, service, executor, fake_ha


def test_who_is_home_names_the_person(rig):
    config, service, executor, _ha = rig
    speech, data = answer("who is home?", config=config, service=service, executor=executor)
    assert "Arjun" in speech
    assert data["intent"] == "identity"
    assert data["decision"] == "confident"


def test_unlock_is_refused_in_plain_language(rig):
    config, service, executor, _ha = rig
    speech, data = answer("unlock the front door", config=config, service=service,
                          executor=executor)
    assert "cannot unlock" in speech
    assert data["intent"] == "denied"


def test_turn_on_resolves_an_entity_and_calls_the_hub(rig):
    config, service, executor, fake_ha = rig
    _speech, data = answer("turn on the kitchen light", config=config, service=service,
                          executor=executor)
    assert data["intent"] == "device"
    assert data["entity_id"] == "light.kitchen"
    assert fake_ha.calls and fake_ha.calls[0][0] == "light"


def test_an_unknown_device_is_named_not_guessed(rig):
    config, service, executor, fake_ha = rig
    speech, _data = answer("turn on the hot tub", config=config, service=service,
                          executor=executor)
    assert "could not find" in speech
    assert fake_ha.calls == []


def test_a_scene_runs_by_name(rig):
    config, service, executor, fake_ha = rig
    _speech, data = answer("run movie", config=config, service=service, executor=executor)
    assert data["intent"] == "scene"
    assert fake_ha.calls[-1][2] == "scene.movie"


def test_the_http_contract_matches_assist(config, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    client = TestClient(create_app(config, db_path=str(tmp_path / "assist.db")))
    response = client.post("/api/conversation/process", headers=AUTH,
                           json={"text": "what can you do", "conversation_id": "c1"})
    body = response.json()
    assert response.status_code == 200
    assert body["response"]["speech"]["plain"]["speech"]
    assert body["response"]["response_type"] == "action_done"
    assert body["conversation_id"] == "c1"
    assert body["response"]["data"]["latency_ms"] >= 0


def test_the_bridge_requires_the_token(config, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    client = TestClient(create_app(config, db_path=str(tmp_path / "auth.db")))
    assert client.post("/api/conversation/process", json={"text": "hi"}).status_code == 401
