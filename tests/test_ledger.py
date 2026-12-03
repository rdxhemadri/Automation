"""Cost and latency, with a cap that can actually be enforced."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from steward import ledger
from steward.server import create_app

AUTH = {"Authorization": "Bearer test-token"}


def test_local_models_cost_nothing_and_cloud_models_use_list_prices():
    assert ledger.cost_of("qwen3:8b", 1_000_000, 1_000_000) == 0.0
    assert ledger.cost_of("gpt-4o-mini", 1_000_000, 0) == 0.15
    assert ledger.cost_of("gpt-4o-mini", 0, 1_000_000) == 0.60


def test_a_client_price_overrides_the_table():
    assert ledger.cost_of("gpt-4o-mini", 1_000_000, 0,
                          prices={"gpt-4o-mini": (1.0, 2.0)}) == 1.0


def test_summary_reports_per_day_per_person_and_latency(conn, config):
    now = time.time()
    ledger.record(conn, person="arjun", model="gpt-4o-mini", prompt_tokens=1000,
                  completion_tokens=200, latency_ms=300, at=now - 60)
    ledger.record(conn, person="priya", model="qwen3:8b", prompt_tokens=500,
                  completion_tokens=100, latency_ms=900, at=now - 30)
    data = ledger.summary(conn, days=1, now=now)
    assert data["calls"] == 2
    assert data["per_person"]["arjun"]["calls"] == 1
    assert data["per_model"]["qwen3:8b"]["cost_usd"] == 0.0
    assert data["latency_ms"]["p50"] is not None
    text = ledger.render(data)
    assert "projection" in text


def test_budget_status_marks_an_over_budget_site(conn, config):
    config.budget = {"monthly_usd": 0.01}
    ledger.record(conn, person="arjun", model="gpt-4o-mini",
                  prompt_tokens=1_000_000, completion_tokens=0)
    state = ledger.status(config, conn)
    assert state["over"] is True
    assert state["spent_usd"] >= 0.15
    assert state["cap_usd"] == 0.01


def test_unconfigured_budget_is_never_over(conn, config):
    ledger.record(conn, person="arjun", model="gpt-4o-mini",
                  prompt_tokens=1_000_000, completion_tokens=0)
    state = ledger.status(config, conn)
    assert state["configured"] is False
    assert state["over"] is False


def test_usage_route_records_and_reports(config, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    client = TestClient(create_app(config, db_path=str(tmp_path / "ledger.db")))
    posted = client.post("/v1/usage", headers=AUTH, json={
        "person": "arjun", "model": "gpt-4o-mini",
        "prompt_tokens": 2000, "completion_tokens": 100, "latency_ms": 250,
    })
    assert posted.status_code == 200
    assert posted.json()["recorded"]["cost_usd"] > 0
    summary = client.get("/v1/usage?days=1", headers=AUTH).json()
    assert summary["summary"]["calls"] == 1
    assert summary["budget"]["spent_usd"] > 0


def test_negative_tokens_are_rejected(config, tmp_path, monkeypatch):
    monkeypatch.setenv("STEWARD_TOKEN", "test-token")
    client = TestClient(create_app(config, db_path=str(tmp_path / "bad.db")))
    response = client.post("/v1/usage", headers=AUTH,
                           json={"model": "x", "prompt_tokens": -1})
    assert response.status_code == 422
