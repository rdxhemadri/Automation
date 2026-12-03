"""Three screens, no CLI, and still behind the token."""

from __future__ import annotations

from fastapi.testclient import TestClient

from steward.server import create_app

AUTH = {"Authorization": "Bearer test-token"}


def client(config, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    return TestClient(create_app(config, db_path=str(tmp_path / "ui.db")))


def test_the_page_is_served_without_leaking_data(config, tmp_path, monkeypatch):
    page = client(config, tmp_path, monkeypatch).get("/ui")
    assert page.status_code == 200
    assert "It's me" in page.text
    assert "steward_token" in page.text
    # No people, tokens or accounts are embedded in the shell.
    assert "arjun@example.com" not in page.text
    assert "Priya" not in page.text


def test_the_page_has_a_locked_down_content_security_policy(config, tmp_path, monkeypatch):
    page = client(config, tmp_path, monkeypatch).get("/ui")
    assert "default-src 'none'" in page.headers["content-security-policy"]
    assert page.headers["cache-control"] == "no-store"


def test_the_ui_uses_only_the_authenticated_api(config, tmp_path, monkeypatch):
    http = client(config, tmp_path, monkeypatch)
    assert http.get("/v1/identity").status_code == 401
    confirmed = http.post("/v1/identity/confirm", headers=AUTH, json={"person_id": "arjun"})
    assert confirmed.status_code == 200
    assert http.get("/v1/identity", headers=AUTH).json()["estimate"]["person"] == "arjun"
