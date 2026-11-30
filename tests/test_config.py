"""Configuration must fail loudly rather than half-work."""

from __future__ import annotations

from pathlib import Path

import pytest

from steward.config import ConfigError, parse_config, read_yaml

EXAMPLE = Path(__file__).resolve().parents[1] / "steward.example.yaml"


def test_shipped_example_is_valid():
    config = parse_config(read_yaml(EXAMPLE), EXAMPLE)
    assert config.site["name"]
    assert "arjun" in config.people
    assert any(p.is_owner for p in config.people.values())
    assert config.people["arjun"].profile == "arjun"


def test_lookups():
    config = parse_config(read_yaml(EXAMPLE), EXAMPLE)
    assert config.person_for_os_user("DOMAIN\\arjun").id == "arjun"
    assert config.person_for_os_user("priya@laptop").id == "priya"
    assert config.person_for_os_user("nobody") is None
    assert config.person_for_device("phone:priya-iphone").id == "priya"
    assert config.person_for_browser_profile("chrome", "profile 1").id == "arjun"


def test_duplicate_people_rejected(raw):
    raw["people"].append(dict(raw["people"][0]))
    with pytest.raises(ConfigError, match="duplicate"):
        parse_config(raw)


def test_owner_required(raw):
    raw["people"] = [p for p in raw["people"] if p["role"] != "owner"]
    with pytest.raises(ConfigError, match="owner"):
        parse_config(raw)


def test_unknown_role_rejected(raw):
    raw["people"][0]["role"] = "admin"
    with pytest.raises(ConfigError, match="role"):
        parse_config(raw)


def test_missing_people_rejected(raw):
    raw["people"] = []
    with pytest.raises(ConfigError, match="people"):
        parse_config(raw)


def test_half_life_must_be_positive(raw):
    raw["identity"]["half_life_seconds"] = 0
    with pytest.raises(ConfigError, match="half_life"):
        parse_config(raw)


def test_aliases_accept_a_string(raw):
    raw["people"][0]["aliases"] = "aj"
    config = parse_config(raw)
    assert config.people["arjun"].aliases == ("aj",)
