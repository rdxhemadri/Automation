"""Adapters are the parts that touch a real machine; test the pure bits."""

from __future__ import annotations

from pathlib import Path

import pytest

from steward.adapters.browser import BrowserError, build_launch_command, profile_dir
from steward.adapters.home_assistant import map_state_to_service, summarize_states
from steward.identity.behaviour import (
    cadence_features,
    cadence_similarity,
    usage_scores,
)


def test_launch_command_is_isolated_per_person():
    command = build_launch_command("chrome.exe", "/tmp/profiles/arjun/chrome", url="https://youtube.com")
    assert command[0] == "chrome.exe"
    data_dir = next(arg for arg in command if arg.startswith("--user-data-dir="))
    assert data_dir.endswith(Path("profiles/arjun/chrome").as_posix()) or "arjun" in data_dir
    assert "--profile-directory" not in " ".join(command)
    assert command[-1] == "https://youtube.com"


def test_launch_command_can_select_profile_directory():
    command = build_launch_command("chrome", "/x", profile_directory="Profile 2")
    assert "--profile-directory=Profile 2" in command


def test_profile_dir_rejects_path_traversal():
    with pytest.raises(BrowserError):
        profile_dir("/tmp", "../../etc")
    assert profile_dir("/tmp", "arjun").as_posix() == "/tmp/arjun/chrome"


@pytest.mark.parametrize("entity,state,expected", [
    ("light.kitchen", "on", ("light", "turn_on", {})),
    ("light.kitchen", "off", ("light", "turn_off", {})),
    ("light.kitchen", "30", ("light", "turn_on", {"brightness_pct": 30})),
    ("switch.fan", "on", ("switch", "turn_on", {})),
    ("climate.study", "21.5", ("climate", "set_temperature", {"temperature": 21.5})),
    ("cover.blinds", "open", ("cover", "open_cover", {})),
    ("media_player.tv", "pause", ("media_player", "media_pause", {})),
    ("scene.movie", "on", ("scene", "turn_on", {})),
    ("lock.front", "locked", ("lock", "lock", {})),
])
def test_state_mapping(entity, state, expected):
    assert map_state_to_service(entity, state) == expected


def test_unlock_is_not_mappable():
    with pytest.raises(ValueError, match="unlocking"):
        map_state_to_service("lock.front", "unlocked")


def test_unknown_entity_is_refused():
    with pytest.raises(ValueError):
        map_state_to_service("camera.door", "on")


def test_summarize_states_hides_noise_and_keeps_ids():
    states = [
        {"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen"}},
        {"entity_id": "sensor.temp", "state": "21", "attributes": {"unit_of_measurement": "°C"}},
        {"entity_id": "update.core", "state": "available", "attributes": {}},
    ]
    summary = summarize_states(states)
    assert "light.kitchen = on (Kitchen)" in summary
    assert "sensor.temp = 21 °C" in summary
    assert "update.core" not in summary


def test_usage_prior_favours_the_usual_person():
    rows = [
        {"person": "arjun", "app": "Spotify", "hour": 9, "count": 40},
        {"person": "priya", "app": "Figma", "hour": 9, "count": 5},
    ]
    scores = usage_scores(rows, ["arjun", "priya"], app="Spotify", hour=9)
    assert scores["arjun"] > scores["priya"]
    assert abs(sum(scores.values()) - 1.0) < 1e-9


def test_usage_prior_is_time_sensitive():
    rows = [{"person": "arjun", "app": "Spotify", "hour": 9, "count": 40},
            {"person": "priya", "app": "Spotify", "hour": 22, "count": 40}]
    morning = usage_scores(rows, ["arjun", "priya"], app="Spotify", hour=9)
    night = usage_scores(rows, ["arjun", "priya"], app="Spotify", hour=22)
    assert morning["arjun"] > morning["priya"]
    assert night["priya"] > night["arjun"]


def test_short_typing_burst_is_not_a_rhythm():
    assert cadence_features([100, 120, 90]) == {}


def test_cadence_similarity_prefers_similar_rhythm():
    a = cadence_features([100, 110, 105, 95, 120, 130, 100, 90, 98])
    b = cadence_features([102, 108, 107, 96, 118, 128, 101, 92, 99])
    c = cadence_features([400, 500, 450, 480, 510, 600, 470, 520, 490])
    assert cadence_similarity(a, b) > cadence_similarity(a, c)
