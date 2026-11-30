"""Shared fixtures: a small two-person site and a throwaway database."""

from __future__ import annotations

import copy

import pytest

from steward import db
from steward.config import parse_config
from steward.identity.service import IdentityService

RAW = {
    "version": 1,
    "site": {"name": "Test House", "kind": "home", "timezone": "UTC"},
    "identity": {
        "half_life_seconds": 90,
        "max_age_seconds": 900,
        "confident_margin": 1.5,
        "confident_floor": 2.0,
        "candidate_floor": 1.0,
        "require_strong_signal": True,
    },
    "policy": {
        "hard_deny": ["home.lock.unlock", "finance.*", "credentials.*", "system.shell"],
        "allow_guests": False,
    },
    "home_assistant": {"url": "http://ha.test", "token": "t", "scenes": {"movie": "scene.movie"}},
    "people": [
        {
            "id": "arjun",
            "name": "Arjun",
            "role": "owner",
            "aliases": ["arjun", "aj"],
            "os_users": ["arjun"],
            "browser_profiles": {"chrome": "Profile 1"},
            "accounts": {"youtube": "arjun@example.com"},
            "devices": ["phone:arjun"],
            "apps": ["Spotify", "Code"],
            "permissions": {"deny": [], "extra_allow": []},
        },
        {
            "id": "priya",
            "name": "Priya",
            "role": "member",
            "os_users": ["priya"],
            "browser_profiles": {"chrome": "Profile 2"},
            "accounts": {"youtube": "priya@example.com"},
            "devices": ["phone:priya"],
            "apps": ["Figma"],
            "permissions": {"deny": ["accounts.send"], "extra_allow": []},
        },
        {
            "id": "guest",
            "name": "Guest",
            "role": "guest",
            "permissions": {"deny": ["desktop.switch_account"], "extra_allow": []},
        },
    ],
}


@pytest.fixture
def raw():
    return copy.deepcopy(RAW)


@pytest.fixture
def config(raw):
    return parse_config(raw)


@pytest.fixture
def conn(tmp_path):
    return db.init_db(tmp_path / "steward.db")


@pytest.fixture
def service(config, conn):
    return IdentityService(config, conn)


class FakeHA:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def states(self):
        return [
            {"entity_id": "light.kitchen", "state": "off", "attributes": {"friendly_name": "Kitchen"}},
            {"entity_id": "sensor.temp", "state": "21.5", "attributes": {"unit_of_measurement": "°C"}},
            {"entity_id": "media_player.tv", "state": "idle", "attributes": {}},
        ]

    def call_service(self, domain, service, *, entity_id=None, data=None):
        self.calls.append((domain, service, entity_id, data))
        return [{"entity_id": entity_id}]


@pytest.fixture
def fake_ha():
    return FakeHA()
