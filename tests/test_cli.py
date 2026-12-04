"""First-run commands must work before any file has been written."""

from __future__ import annotations

import os
import time

import pytest

from steward.cli import main


def _isolate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("STEWARD_DB", str(tmp_path / "var" / "steward.db"))
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.delenv("STEWARD_CONFIG", raising=False)


def test_demo_runs_in_an_empty_directory(tmp_path, monkeypatch, capsys):
    """The README promises `steward demo` on a fresh clone, before `init`."""
    _isolate(tmp_path, monkeypatch)

    assert main(["demo"]) == 0

    out = capsys.readouterr().out
    assert "identity" in out
    assert "refused" in out


def test_simulate_runs_in_an_empty_directory(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)

    assert main(["simulate", "arjun"]) == 0


def test_demo_is_repeatable_and_leaves_no_database(tmp_path, monkeypatch, capsys):
    """A second run must print the same decision, and the site DB stays clean."""
    _isolate(tmp_path, monkeypatch)
    monkeypatch.delenv("STEWARD_DB", raising=False)

    assert main(["demo"]) == 0
    first = capsys.readouterr().out
    assert main(["demo"]) == 0
    second = capsys.readouterr().out

    assert first == second
    assert not (tmp_path / "var" / "steward.db").exists()


@pytest.mark.skipif(
    not hasattr(time, "tzset"),
    reason="Windows has no time.tzset: TZ cannot be changed inside the process",
)
def test_demo_prints_the_same_transcript_at_any_hour(tmp_path, monkeypatch, capsys):
    """Quiet hours follow the wall clock; the demo must not.

    The README figure is generated from this output, and a check that compares
    a regenerated figure against the committed one went red purely because the
    job ran at 06:29 instead of midday.
    """
    _isolate(tmp_path, monkeypatch)
    monkeypatch.delenv("STEWARD_DB", raising=False)

    transcripts = []
    for zone in ("UTC", "Pacific/Kiritimati"):
        monkeypatch.setenv("TZ", zone)
        time.tzset()
        assert main(["demo"]) == 0
        transcripts.append(capsys.readouterr().out)
    monkeypatch.delenv("TZ", raising=False)
    time.tzset()

    assert transcripts[0] == transcripts[1]
    assert "quiet hours" not in transcripts[0]


def test_act_never_falls_back_to_the_example_site(tmp_path, monkeypatch, capsys):
    """A real side effect must never run against demo people."""
    _isolate(tmp_path, monkeypatch)

    assert main(["act", "home.read", "--dry-run"]) == 2
    assert "steward.yaml" in capsys.readouterr().out


def test_missing_config_is_reported_without_a_traceback(tmp_path, monkeypatch, capsys):
    """A typo in --config must not fall back to the example site."""
    _isolate(tmp_path, monkeypatch)

    assert main(["who", "--config", str(tmp_path / "nope.yaml")]) == 2
    assert "not found" in capsys.readouterr().out


def test_example_config_is_shipped():
    """Both a checkout and a wheel must be able to find it."""
    from steward.cli import _bundled_example

    example = _bundled_example()
    assert example is not None and example.exists()
    assert os.path.basename(example) == "steward.example.yaml"


_PROVIDER_KEYS = (
    "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY",
    "OPENROUTER_API_KEY", "NOUS_API_KEY", "LM_API_KEY", "DEEPSEEK_API_KEY",
    "GROQ_API_KEY", "MISTRAL_API_KEY", "XAI_API_KEY", "STEWARD_LLM_PROVIDER",
)


def _no_keys(monkeypatch):
    """A developer's own keys must not decide what these tests assert."""
    for key in _PROVIDER_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_init_yes_detects_the_provider_from_the_environment(tmp_path, monkeypatch):
    """One container, one key, no flags: this is the documented first run."""
    import yaml

    _isolate(tmp_path, monkeypatch)
    _no_keys(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")

    assert main(["init", "--yes"]) == 0

    env = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "STEWARD_LLM_PROVIDER=openai" in env
    assert "STEWARD_URL=http://127.0.0.1:8790" in env
    profile = tmp_path / "hermes" / "profiles" / "arjun" / "config.yaml"
    assert yaml.safe_load(profile.read_text(encoding="utf-8"))["model"]["provider"] == "openai"


def test_init_yes_accepts_the_container_ha_names(tmp_path, monkeypatch):
    """`STEWARD_HA_URL` is what a compose file sets; the file says `HA_URL`."""
    _isolate(tmp_path, monkeypatch)
    _no_keys(monkeypatch)
    monkeypatch.setenv("STEWARD_HA_URL", "http://homeassistant.local:8123")
    monkeypatch.setenv("STEWARD_HA_TOKEN", "token-not-real")

    assert main(["init", "--yes"]) == 0

    env = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "HA_URL=http://homeassistant.local:8123" in env
    assert "HA_TOKEN=token-not-real" in env


def test_init_yes_keeps_a_named_base_url_for_a_cloud_key(tmp_path, monkeypatch):
    """A key served by a gateway needs its URL, or the request goes elsewhere."""
    import yaml

    _isolate(tmp_path, monkeypatch)
    _no_keys(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    monkeypatch.setenv("STEWARD_LLM_BASE_URL", "https://gateway.example/v1")

    assert main(["init", "--yes"]) == 0

    env = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "STEWARD_LLM_BASE_URL=https://gateway.example/v1" in env
    for profile in (tmp_path / "hermes" / "profiles" / "arjun" / "config.yaml",
                    tmp_path / "hermes" / "config.yaml"):
        model = yaml.safe_load(profile.read_text(encoding="utf-8"))["model"]
        assert model["base_url"] == "https://gateway.example/v1"


def test_init_yes_keeps_no_endpoint_for_a_plain_cloud_key(tmp_path, monkeypatch):
    """The vendor's own endpoint is the absence of a base_url, not Ollama's."""
    import yaml

    _isolate(tmp_path, monkeypatch)
    _no_keys(monkeypatch)
    monkeypatch.delenv("STEWARD_LLM_BASE_URL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")

    assert main(["init", "--yes"]) == 0

    model = yaml.safe_load((tmp_path / "hermes" / "config.yaml").read_text(encoding="utf-8"))["model"]
    assert "base_url" not in model


def test_init_yes_copies_the_model_key_into_every_profile(tmp_path, monkeypatch):
    """A profile is its own HERMES_HOME: the container env is not enough."""
    _isolate(tmp_path, monkeypatch)
    _no_keys(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")

    assert main(["init", "--yes"]) == 0

    for home in (tmp_path / "hermes" / "profiles" / "arjun", tmp_path / "hermes"):
        assert "OPENAI_API_KEY=sk-test-not-a-real-key" in (home / ".env").read_text(encoding="utf-8")


def test_init_yes_drops_the_example_hub_placeholder(tmp_path, monkeypatch):
    """The example's HA_URL, with no token, is a host that never answers."""
    _isolate(tmp_path, monkeypatch)
    _no_keys(monkeypatch)
    for key in ("STEWARD_HA_URL", "STEWARD_HA_TOKEN", "HA_URL", "HA_TOKEN"):
        monkeypatch.delenv(key, raising=False)

    assert main(["init", "--yes"]) == 0

    env = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "homeassistant.local" not in env
    assert "HA_URL=\n" in env


def test_a_loopback_endpoint_becomes_the_host_in_a_container(monkeypatch):
    """127.0.0.1 in a container is the container, not the model server."""
    from steward import cli

    monkeypatch.setattr(cli, "_inside_container", lambda: True)
    assert cli._container_endpoint("http://127.0.0.1:11434/v1") == "http://host.docker.internal:11434/v1"
    assert cli._container_endpoint("https://gateway.example/v1") == "https://gateway.example/v1"
    monkeypatch.setattr(cli, "_inside_container", lambda: False)
    assert cli._container_endpoint("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1"


def test_init_yes_defaults_to_ollama_with_no_keys(tmp_path, monkeypatch):
    """No key is a supported path: the local model needs no account."""
    _isolate(tmp_path, monkeypatch)
    _no_keys(monkeypatch)
    for key in ("STEWARD_HA_URL", "STEWARD_HA_TOKEN", "HA_URL", "HA_TOKEN"):
        monkeypatch.delenv(key, raising=False)

    assert main(["init", "--yes"]) == 0
    assert "STEWARD_LLM_PROVIDER=ollama" in (tmp_path / ".env").read_text(encoding="utf-8")
