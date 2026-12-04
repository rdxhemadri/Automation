"""The Hermes wiring is generated code — it must parse and merge correctly."""

from __future__ import annotations

import yaml

from steward.hermes.profiles import (
    STEWARD_MODULES,
    mcp_servers_block,
    print_profile_routes,
    profile_dir,
    soul_markdown,
    sync_all,
)


def test_mcp_block_covers_all_servers(config):
    block = mcp_servers_block(config)
    assert set(block) == set(STEWARD_MODULES)
    for entry in block.values():
        assert entry["command"]
        assert entry["args"][0] == "-m"
        assert entry["env"]["STEWARD_TOKEN"] == "${STEWARD_TOKEN}"
        assert entry["enabled"] is True


def test_http_transport_points_at_the_daemon(config, monkeypatch):
    """A container install has no Steward package, so a command cannot work."""
    monkeypatch.setenv("STEWARD_MCP_TRANSPORT", "http")
    monkeypatch.setenv("STEWARD_URL", "http://127.0.0.1:8790")

    block = mcp_servers_block(config)
    assert set(block) == set(STEWARD_MODULES)
    assert block["steward-identity"]["url"] == "http://127.0.0.1:8790/mcp/identity/"
    for entry in block.values():
        assert "command" not in entry
        assert entry["headers"]["Authorization"] == "Bearer ${STEWARD_TOKEN}"
        assert entry["enabled"] is True
    # The same second lock exists in both transports.
    assert block["steward-home"]["tools"] == {"exclude": ["unlock", "disarm"]}


def test_stdio_remains_the_default(config, monkeypatch):
    monkeypatch.delenv("STEWARD_MCP_TRANSPORT", raising=False)
    block = mcp_servers_block(config)
    assert all("command" in entry and "url" not in entry for entry in block.values())


def test_switching_transport_replaces_the_entry(config, tmp_path, monkeypatch):
    """A profile written for stdio must not keep both ways to reach a server."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sync_all(config, provider="openai", model="gpt-4o-mini",
              env={"STEWARD_TOKEN": "t"})
    monkeypatch.setenv("STEWARD_MCP_TRANSPORT", "http")
    sync_all(config, provider="openai", model="gpt-4o-mini",
              env={"STEWARD_TOKEN": "t"})

    data = yaml.safe_load((profile_dir("arjun") / "config.yaml").read_text(encoding="utf-8"))
    entry = data["mcp_servers"]["steward-identity"]
    assert entry["url"].endswith("/mcp/identity/")
    assert "command" not in entry


def test_mcp_server_modules_exist():
    import importlib

    for module in STEWARD_MODULES.values():
        assert importlib.import_module(module) is not None


def test_soul_is_person_specific(config):
    text = soul_markdown(config.people["priya"], config)
    assert "Priya" in text
    assert "who_is_here" in text
    assert "Test House" in text
    assert "hard-denied" in text


def test_sync_all_writes_profiles_and_plugin(config, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    report = sync_all(config, provider="openai", model="gpt-4o-mini",
                      env={"STEWARD_TOKEN": "abc123"})

    for person in config.people.values():
        directory = profile_dir(person.profile)
        assert directory.exists(), person.profile
        data = yaml.safe_load((directory / "config.yaml").read_text(encoding="utf-8"))
        assert set(data["mcp_servers"]) == set(STEWARD_MODULES)
        assert data["model"]["provider"] == "openai"
        assert "steward" in data["plugins"]["enabled"]
        assert (directory / "SOUL.md").exists()
        assert "STEWARD_TOKEN=abc123" in (directory / ".env").read_text(encoding="utf-8")

    plugin = tmp_path / "hermes" / "plugins" / "steward" / "plugin.yaml"
    assert plugin.exists()
    assert any("plugin installed" in line for line in report)


def test_sync_all_preserves_existing_config(config, tmp_path, monkeypatch):
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    target = home / "profiles" / "arjun"
    target.mkdir(parents=True)
    (target / "config.yaml").write_text(
        "model:\n  provider: ollama\n  model: qwen3:8b\ncustom_key: keep-me\n",
        encoding="utf-8",
    )

    sync_all(config, provider="openai", model="gpt-4o-mini", env={"STEWARD_TOKEN": "x"})

    data = yaml.safe_load((target / "config.yaml").read_text(encoding="utf-8"))
    assert data["custom_key"] == "keep-me"
    # An explicitly configured model must not be overwritten.
    assert data["model"]["provider"] == "ollama"
    assert data["model"]["model"] == "qwen3:8b"


def test_local_model_block_points_at_the_server():
    from steward.hermes.models import model_config

    block = model_config("ollama", "qwen3:8b")
    # Ollama, vLLM and llama.cpp are all "custom" to Hermes.
    assert block["provider"] == "custom"
    assert block["default"] == "qwen3:8b"
    assert block["base_url"] == "http://127.0.0.1:11434/v1"
    # Ollama defaults to a 4k window under 24 GB VRAM, which breaks tool calls.
    assert block["context_length"] >= 64000
    # Local servers only speak /v1/chat/completions; say so explicitly.
    assert block["api_mode"] == "chat_completions"


def test_cloud_model_block_leaves_api_mode_to_hermes():
    from steward.hermes.models import model_config

    block = model_config("openrouter", "anthropic/claude-sonnet-4.5")
    assert "api_mode" not in block
    assert "base_url" not in block


def test_profile_env_receives_the_model_key(config, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sync_all(config, provider="openai", model="gpt-4o-mini",
             env={"STEWARD_TOKEN": "t", "OPENAI_API_KEY": "sk-test"})

    text = (profile_dir("arjun") / ".env").read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=sk-test" in text
    assert "STEWARD_TOKEN=t" in text


def test_explicit_llm_moves_every_profile(config, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sync_all(config, provider="openai", model="gpt-4o-mini", env={"STEWARD_TOKEN": "t"})
    sync_all(config, provider="ollama", model="qwen3:8b",
             env={"STEWARD_TOKEN": "t"}, overwrite_model=True)

    data = yaml.safe_load((profile_dir("arjun") / "config.yaml").read_text(encoding="utf-8"))
    assert data["model"]["provider"] == "custom"
    assert data["model"]["default"] == "qwen3:8b"
    # The legacy alias must not linger beside `default`.
    assert "model" not in data["model"]


def test_switching_to_cloud_drops_the_local_endpoint(config, tmp_path, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sync_all(config, provider="ollama", model="qwen3:8b", env={"STEWARD_TOKEN": "t"})
    sync_all(config, provider="openrouter", model="anthropic/claude-sonnet-4.5",
             env={"STEWARD_TOKEN": "t"}, overwrite_model=True)

    data = yaml.safe_load((profile_dir("arjun") / "config.yaml").read_text(encoding="utf-8"))
    # A stale base_url would send cloud requests to 127.0.0.1.
    assert "base_url" not in data["model"]
    assert "context_length" not in data["model"]
    # A stale api_mode would keep the local wire format on a cloud provider.
    assert "api_mode" not in data["model"]
    assert data["model"]["provider"] == "openrouter"


def test_profile_routes_stub_is_valid_json(config):
    import json

    payload = json.loads(print_profile_routes(config))
    assert payload["gateway"]["multiplex_profiles"] is True
    assert len(payload["gateway"]["profile_routes"]) == len(config.people)


def test_sync_all_installs_skills_and_seeds_context(config, tmp_path, monkeypatch):
    """A fresh install must know the house and the person before the first turn."""
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    sync_all(config, provider="openai", model="gpt-4o-mini",
             env={"STEWARD_TOKEN": "abc"})

    arjun = profile_dir("arjun")
    skill = arjun / "skills" / "house" / "house-devices" / "SKILL.md"
    assert skill.exists()
    text = skill.read_text(encoding="utf-8")
    assert "name: house-devices" in text
    assert "category: house" in text
    assert (arjun / "skills" / "media" / "personal-accounts" / "SKILL.md").exists()
    assert (arjun / "skills" / "identity" / "who-is-here" / "SKILL.md").exists()

    memory = (arjun / "memories" / "MEMORY.md").read_text(encoding="utf-8")
    assert "Test House" in memory
    assert "who_is_here" in memory
    user = (arjun / "memories" / "USER.md").read_text(encoding="utf-8")
    assert "Arjun" in user

    # The default profile gets the same seeds, so a plain `hermes chat` knows
    # where the daemon is and who lives here.
    home = tmp_path / "hermes"
    assert (home / "skills" / "identity" / "who-is-here" / "SKILL.md").exists()
    assert "Test House" in (home / "memories" / "MEMORY.md").read_text(encoding="utf-8")
    # And the token reaches that profile too, or its MCP servers connect with
    # an empty token and every tool call is refused.
    assert "STEWARD_TOKEN=abc" in (home / ".env").read_text(encoding="utf-8")


def test_sync_all_keeps_memory_the_agent_learned(config, tmp_path, monkeypatch):
    """Re-running `init` must not erase what the agent has written down."""
    home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(home))
    memories = home / "profiles" / "arjun" / "memories"
    memories.mkdir(parents=True)
    learned = "learned: the lounge lamp is light.lounge_lamp\n"
    (memories / "MEMORY.md").write_text(learned, encoding="utf-8")

    sync_all(config, provider="openai", model="gpt-4o-mini",
             env={"STEWARD_TOKEN": "x"})

    assert (memories / "MEMORY.md").read_text(encoding="utf-8") == learned
    # USER.md was missing, so the seed is allowed to fill that one.
    assert (memories / "USER.md").exists()


def test_seeded_memory_fits_the_hermes_caps(config):
    """Hermes truncates these files; a seed over the cap reads as a bug here."""
    from steward.hermes.profiles import (
        MEMORY_LIMIT,
        USER_LIMIT,
        memory_notes,
        user_profile,
    )

    assert len(memory_notes(config, "http://127.0.0.1:8790")) <= MEMORY_LIMIT
    for person in config.people.values():
        assert len(user_profile(person, config)) <= USER_LIMIT
    assert len(user_profile(None, config)) <= USER_LIMIT
