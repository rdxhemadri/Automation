"""How Steward points Hermes at a model.

Hermes keeps model settings in ``~/.hermes/config.yaml``::

    model:
      provider: custom            # ollama / vllm / llama.cpp all map to "custom"
      default: qwen3:8b
      base_url: http://127.0.0.1:11434/v1
      context_length: 64000

``provider: custom`` covers every OpenAI-compatible server (Ollama, vLLM,
llama.cpp, SGLang, LocalAI). LM Studio has its own provider name and default
port. Cloud providers read their API key from the profile's ``.env``.

This module stays small on purpose: a table, a block builder and two read-only
probes. Anything missing from the table is still reachable with ``hermes
model`` — Steward does not need to know about it.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# The shortlist we can write correctly, local options first. `hint` is the
# command a customer must run before the first chat; it is printed by `steward
# init` so nobody has to read the docs twice.
PROVIDERS: dict[str, dict[str, Any]] = {
    "ollama": {
        "label": "Ollama - local, private, no account (recommended)",
        "provider": "custom",
        "model": "qwen3:8b",
        "base_url": "http://127.0.0.1:11434/v1",
        "context_length": 64000,
        "env": "",
        "local": True,
        "hint": "ollama pull qwen3:8b",
    },
    "lmstudio": {
        "label": "LM Studio - local desktop app (GUI model manager)",
        "provider": "lmstudio",
        "model": "",
        "base_url": "http://127.0.0.1:1234/v1",
        "context_length": 65536,
        "env": "",
        "local": True,
        "hint": "start the server in LM Studio's Developer tab, then load a tools-capable model",
    },
    "vllm": {
        "label": "vLLM / llama.cpp server - local, GPU or CPU",
        "provider": "custom",
        "model": "",
        "base_url": "http://127.0.0.1:8000/v1",
        "context_length": 65536,
        "env": "",
        "local": True,
        "hint": "start the server with at least a 64k context window",
    },
    "openai": {
        "label": "OpenAI - cloud API key",
        "provider": "openai",
        "model": "gpt-4o-mini",
        "base_url": "",
        "context_length": 0,
        "env": "OPENAI_API_KEY",
        "local": False,
        "hint": "create a key at platform.openai.com/api-keys",
    },
    "anthropic": {
        "label": "Anthropic Claude - cloud API key",
        "provider": "anthropic",
        "model": "claude-sonnet-4-5",
        "base_url": "",
        "context_length": 0,
        "env": "ANTHROPIC_API_KEY",
        "local": False,
        "hint": "create a key at console.anthropic.com/settings/keys",
    },
    "gemini": {
        "label": "Google Gemini - cloud API key, free tier",
        "provider": "gemini",
        "model": "gemini-2.5-flash",
        "base_url": "",
        "context_length": 0,
        "env": "GEMINI_API_KEY",
        "local": False,
        "hint": "create a key at aistudio.google.com/apikey",
    },
    "openrouter": {
        "label": "OpenRouter - one key, many models",
        "provider": "openrouter",
        "model": "anthropic/claude-sonnet-4.5",
        "base_url": "",
        "context_length": 0,
        "env": "OPENROUTER_API_KEY",
        "local": False,
        "hint": "create a key at openrouter.ai/keys",
    },
    "nous": {
        "label": "Nous Portal - subscription, includes web search/browser tools",
        "provider": "nous-api",
        "model": "hermes-4-405b",
        "base_url": "",
        "context_length": 0,
        "env": "NOUS_API_KEY",
        "local": False,
        "hint": "or run `hermes setup --portal` to log in with OAuth instead",
    },
}

# API keys Hermes reads from a profile's .env. Steward copies every key it finds
# here into each person's profile, because a profile is a separate HERMES_HOME.
LLM_ENV_KEYS: tuple[str, ...] = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "OPENROUTER_API_KEY",
    "NOUS_API_KEY",
    "LM_API_KEY",
    "DEEPSEEK_API_KEY",
    "GROQ_API_KEY",
    "MISTRAL_API_KEY",
    "XAI_API_KEY",
)

_ENV_BY_PROVIDER: dict[str, str] = {
    spec["provider"]: spec["env"] for spec in PROVIDERS.values() if spec.get("env")
}


def detect_provider(environ: dict[str, str]) -> str:
    """The provider whose key is already in the environment, or ``""``.

    This is what makes a container start with nothing but `OPENAI_API_KEY` set:
    `steward init --yes` picks the provider the buyer already paid for rather
    than defaulting to Ollama and asking them to edit a file. Keys are checked
    in menu order, so an explicit `STEWARD_LLM_PROVIDER` still wins (the caller
    reads that first).
    """
    for key, spec in PROVIDERS.items():
        wanted = spec.get("env")
        if wanted and str(environ.get(wanted, "")).strip():
            return key
    return ""


def provider_names() -> list[str]:
    """Provider keys in menu order (local options first)."""
    return list(PROVIDERS)


def model_config(
    provider: str,
    model: str = "",
    base_url: str = "",
    context_length: int | None = None,
) -> dict[str, Any]:
    """Build the ``model:`` block Hermes expects for one provider.

    ``provider`` is a key from :data:`PROVIDERS`. Unknown keys are passed
    through unchanged so a hand-written provider name still works.
    """
    spec = PROVIDERS.get(provider, {})
    block: dict[str, Any] = {"provider": spec.get("provider") or provider}
    # Local OpenAI-compatible servers (Ollama, vLLM, llama.cpp, LM Studio) only
    # speak /v1/chat/completions. Declaring the wire format stops Hermes from
    # guessing and sending a Responses-style request a local server rejects.
    if spec.get("local"):
        block["api_mode"] = "chat_completions"
    default = (model or spec.get("model") or "").strip()
    if default:
        block["default"] = default
    url = (base_url or spec.get("base_url") or "").strip()
    if url:
        block["base_url"] = url.rstrip("/")
    window = int(context_length or spec.get("context_length") or 0)
    if window:
        block["context_length"] = window
    return block


def read_env_file(path: str | Path) -> dict[str, str]:
    """Parse ``KEY=VALUE`` lines, ignoring comments. Never raises."""
    values: dict[str, str] = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def read_model_config(home: str | Path) -> dict[str, Any]:
    """The ``model:`` mapping from a HERMES_HOME, or ``{}``."""
    path = Path(home) / "config.yaml"
    if not path.exists():
        return {}
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001 - a broken config is reported by `steward doctor`
        return {}
    model = data.get("model") if isinstance(data, dict) else None
    return dict(model) if isinstance(model, dict) else {}


def probe_endpoint(base_url: str, api_key: str = "", timeout: float = 4.0) -> tuple[bool, str]:
    """``GET {base_url}/models`` — the cheapest proof a local server is serving."""
    url = base_url.rstrip("/") + "/models"
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {api_key or 'local'}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return False, f"{url} unreachable ({reason})"
    rows = payload.get("data") if isinstance(payload, dict) else None
    names = [str(row.get("id")) for row in rows or [] if isinstance(row, dict) and row.get("id")]
    if not names:
        return True, f"{url} answered, no models listed"
    shown = ", ".join(names[:3]) + (" ..." if len(names) > 3 else "")
    return True, f"{len(names)} model(s): {shown}"


def endpoint_for(config: dict[str, Any]) -> str:
    """The base URL a model block points at, if any."""
    return str(config.get("base_url") or "").rstrip("/")


def check_model(home: str | Path, environ: dict[str, str] | None = None) -> list[tuple[str, bool, str]]:
    """Three doctor lines: is a model chosen, and can it be reached?"""
    environ = dict(os.environ if environ is None else environ)
    home = Path(home)
    config = read_model_config(home)
    name = str(config.get("default") or config.get("model") or "")
    provider = str(config.get("provider") or "auto")
    base_url = endpoint_for(config)
    checks: list[tuple[str, bool, str]] = [
        (
            "hermes model",
            bool(name),
            f"{provider} / {name}" if name else "none yet - run `steward llm --provider ollama` or `hermes model`",
        )
    ]
    if not name:
        return checks

    if base_url:
        checks.append(("model endpoint", *probe_endpoint(base_url, timeout=3.0)))
        return checks

    wanted = _ENV_BY_PROVIDER.get(provider)
    if wanted:
        present = bool(environ.get(wanted) or read_env_file(home / ".env").get(wanted))
        checks.append(
            (f"{wanted} set", present, "in the environment or ~/.hermes/.env")
        )
    return checks
