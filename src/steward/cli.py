"""Steward command line.

``steward init`` is the whole "plug and play" promise: it asks for the three
things only the customer knows (model, hub, people already in steward.yaml),
then writes every derived artefact - .env, Hermes profiles, MCP registrations,
SOUL files, the native plugin - and verifies them.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import ClassVar

from steward import __version__, db
from steward.actions import ActionExecutor
from steward.config import Config, ConfigError, load_config
from steward.hermes.models import PROVIDERS, check_model, detect_provider, read_env_file
from steward.identity.service import IdentityService
from steward.models import Signal, SignalKind

MINIMAL_CONFIG = """\
version: 1
site:
  name: "My Home"
  kind: home
  timezone: "UTC"
identity:
  half_life_seconds: 90
  require_strong_signal: true
policy:
  quiet_hours: { start: "23:00", end: "06:30" }
  hard_deny:
    - home.lock.unlock
    - home.alarm.disarm
    - home.camera.disable
    - finance.*
    - credentials.*
    - system.shell
  allow_guests: false
home_assistant:
  enabled: true
  scenes: {}
people:
  - id: owner
    name: Owner
    role: owner
    aliases: [owner]
    hermes_profile: owner
    os_users: []
    browser_profiles: { chrome: "Default" }
    accounts: {}
    devices: []
    apps: []
    permissions: { deny: [], extra_allow: [] }
"""

ENV_PATH = Path(".env")
EXAMPLE_CONFIG = "steward.example.yaml"


# -- small helpers ---------------------------------------------------------

def _say(message: str = "", *, flush: bool = False) -> None:
    # flush matters for commands that then block (ui, assist, shadow): a piped
    # stdout is block-buffered, and the URL would arrive only after Ctrl-C.
    print(message, flush=flush)


def _ok(flag: bool) -> str:
    return "PASS" if flag else "FAIL"


def _ask(prompt: str, default: str = "", secret: bool = False) -> str:
    if not sys.stdin or not sys.stdin.isatty():
        return default
    import getpass

    suffix = f" [{default}]" if default and not secret else ""
    try:
        value = getpass.getpass(f"{prompt}{suffix}: ") if secret else input(f"{prompt}{suffix}: ")
    except (EOFError, KeyboardInterrupt):
        _say()
        return default
    return value.strip() or default


def _read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def _update_env(path: Path, updates: dict[str, str]) -> None:
    """Rewrite KEY=VALUE lines in place, preserving comments and order."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    remaining = dict(updates)
    out: list[str] = []
    for line in lines:
        match = re.match(r"^(\s*)([A-Z0-9_]+)\s*=", line)
        if match and match.group(2) in remaining:
            key = match.group(2)
            out.append(f"{key}={remaining.pop(key)}")
        else:
            out.append(line)
    if remaining:
        out.append("")
        out.extend(f"{k}={v}" for k, v in remaining.items())
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def _inside_container() -> bool:
    return Path("/.dockerenv").exists() or Path("/run/.containerenv").exists()


def _container_endpoint(url: str) -> str:
    """Point a loopback model endpoint at the host when we run in a container.

    ``127.0.0.1:11434`` inside a container is that container, so the default
    that works on a laptop would make a container install talk to itself. The
    host is ``host.docker.internal`` (Docker Desktop, and Linux with the
    ``--add-host host.docker.internal:host-gateway`` the installer and compose
    add). An endpoint that is already a hostname is returned unchanged.
    """
    value = (url or "").strip()
    if not value or not _inside_container():
        return value
    parsed = urllib.parse.urlsplit(value)
    if parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        return value
    host = "host.docker.internal"
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    return urllib.parse.urlunsplit(parsed._replace(netloc=netloc))


def _example_config() -> str:
    candidate = _bundled_example()
    if candidate.exists():
        return candidate.read_text(encoding="utf-8")
    return MINIMAL_CONFIG


def _bundled_example() -> Path | None:
    """The example site shipped with the checkout (or beside the cwd).

    The README promises `steward demo` in a fresh clone, before anything has
    been written. Falling back to the example config is what keeps that
    promise: a brand-new install must never greet a buyer with a traceback.
    """
    # Wheel installs carry a copy inside the package; a checkout has it at the
    # root. A user's own copy in the cwd wins over both.
    package = Path(__file__).resolve().parent
    for base in (Path.cwd(), package, Path(__file__).resolve().parents[2]):
        candidate = base / EXAMPLE_CONFIG
        if candidate.exists():
            return candidate
    return None


# -- init ------------------------------------------------------------------

def cmd_init(args: argparse.Namespace) -> int:
    interactive = not args.yes
    _say(f"Steward {__version__} setup\n")

    config_path = Path(args.config or "steward.yaml")
    if not config_path.exists():
        config_path.write_text(_example_config(), encoding="utf-8")
        _say(f"  created {config_path} - edit the people list, then re-run if you change it")
    else:
        _say(f"  using existing {config_path}")

    config = load_config(config_path)
    _say(f"  site: {config.site.get('name')}  people: {', '.join(config.people)}")

    # --- .env -------------------------------------------------------------
    if not ENV_PATH.exists():
        example = Path(__file__).resolve().parents[2] / ".env.example"
        ENV_PATH.write_text(
            example.read_text(encoding="utf-8") if example.exists() else "", encoding="utf-8"
        )
    env = _read_env(ENV_PATH)
    updates: dict[str, str] = {}
    if not env.get("STEWARD_TOKEN") or env["STEWARD_TOKEN"] in ("change-me", ""):
        updates["STEWARD_TOKEN"] = secrets.token_urlsafe(32)
    updates.setdefault("STEWARD_DB", env.get("STEWARD_DB") or "./var/steward.db")
    updates.setdefault(
        "STEWARD_URL", env.get("STEWARD_URL") or "http://127.0.0.1:8790"
    )

    # --- model ------------------------------------------------------------
    # Local first: it is the only option that keeps the household's data on the
    # machine and needs no account. Cloud is two keystrokes away if there is no
    # GPU. Both end up as the same `model:` block in every Hermes profile.
    # A container passes these in its environment (compose, the one-command
    # script), not in `.env`: the first start is what writes `.env`. Read the
    # process environment too, or a compose file's STEWARD_LLM_PROVIDER would be
    # ignored and every profile would quietly move to the Ollama default.
    provider = (
        args.llm
        or env.get("STEWARD_LLM_PROVIDER")
        or os.environ.get("STEWARD_LLM_PROVIDER", "")
    )
    model = (
        args.model
        or env.get("STEWARD_LLM_MODEL")
        or os.environ.get("STEWARD_LLM_MODEL", "")
    )
    base_url = (
        args.base_url
        or env.get("STEWARD_LLM_BASE_URL")
        or os.environ.get("STEWARD_LLM_BASE_URL", "")
    )
    if not provider:
        # A container starts with one variable set and nothing else. Use the
        # provider whose key is there instead of defaulting to a local model the
        # buyer does not have; `--yes` without any key still means Ollama.
        detected = detect_provider({**os.environ, **env})
        if detected:
            provider = detected
            _say(f"  model: {PROVIDERS[detected]['label']} (key found in the environment)")
    if interactive and not provider:
        _say("\nWhich model should the agent use?")
        _say("  local = private, free after setup, wants 8 GB+ VRAM or Apple silicon")
        _say("  cloud = stronger reasoning, no GPU, pay per token")
        keys = list(PROVIDERS)
        for index, key in enumerate(keys, 1):
            _say(f"  {index}. {PROVIDERS[key]['label']}")
        choice = _ask("Number", "1")
        provider = keys[int(choice) - 1] if choice.isdigit() and 1 <= int(choice) <= len(keys) else "ollama"
    provider = provider if provider in PROVIDERS else "ollama"
    spec = PROVIDERS[provider]
    model = model or spec["model"]
    if spec["local"]:
        base_url = _container_endpoint(base_url or spec["base_url"])
        if not model:
            model = _ask("  model name exactly as the server reports it", "qwen3:8b") or "qwen3:8b"
        _say(f"  endpoint: {base_url}")
        _say(f"  before the first chat: {spec['hint']}")
    else:
        # A cloud provider needs no endpoint, and a leftover local default would
        # silently send its requests to 127.0.0.1. A base URL the caller named
        # is a different thing, and is kept: an OpenAI-compatible gateway or
        # proxy is how many of these keys are served, and dropping it sends the
        # requests to the vendor instead of the endpoint that holds the model.
        base_url = _container_endpoint(base_url) if base_url else ""
        if base_url:
            _say(f"  endpoint: {base_url}")
    if spec["env"]:
        home_env = Path(os.environ.get("HERMES_HOME") or (Path.home() / ".hermes")) / ".env"
        existing = env.get(spec["env"]) or read_env_file(home_env).get(spec["env"], "")
        if not existing:
            # A container is handed the key in its environment; the `.env` in
            # the volume is written on this first start and does not have it.
            # Copy it in, so every profile's own `.env` carries the key and the
            # agent keeps working when the container is recreated without `-e`.
            from_environment = os.environ.get(spec["env"], "").strip()
            if from_environment:
                existing = from_environment
                updates[spec["env"]] = from_environment
                env[spec["env"]] = from_environment
                _say(f"  {spec['env']}: read from the environment, copied to .env and every profile")
        if interactive and not existing:
            _say(f"  {spec['hint']}")
            api_key = _ask(f"  {spec['env']} (blank = add it later to ~/.hermes/.env)", secret=True)
            if api_key:
                updates[spec["env"]] = api_key
    updates["STEWARD_LLM_PROVIDER"] = provider
    updates["STEWARD_LLM_MODEL"] = model
    updates["STEWARD_LLM_BASE_URL"] = base_url or ""

    # --- hub --------------------------------------------------------------
    # `STEWARD_HA_URL` matches the `STEWARD_*` prefix the container uses for
    # everything else, so a compose file needs no rename to talk to a hub.
    ha_url = (
        args.ha_url or env.get("HA_URL", "") or os.environ.get("STEWARD_HA_URL", "")
    )
    ha_token = (
        args.ha_token
        or env.get("HA_TOKEN", "")
        or os.environ.get("STEWARD_HA_TOKEN", "")
    )
    if interactive and not ha_url:
        _say("\nHome Assistant (press Enter to skip and configure later)")
        ha_url = _ask("  URL", "http://homeassistant.local:8123")
        if ha_url:
            ha_token = _ask("  long-lived access token", secret=True)
    if ha_url and not ha_token and ha_url.rstrip("/") == "http://homeassistant.local:8123":
        # That is the shipped example file's placeholder, not a hub this
        # install has. Left in `.env`, every home tool call would wait for it
        # to time out, which reads as "Steward is broken".
        ha_url = ""
        updates["HA_URL"] = ""
    if ha_url:
        updates["HA_URL"] = ha_url
        env["HA_URL"] = ha_url
    if ha_token:
        updates["HA_TOKEN"] = ha_token
        env["HA_TOKEN"] = ha_token

    _update_env(ENV_PATH, updates)
    env.update(updates)
    _say(f"  wrote {ENV_PATH} (token generated, secrets file is git-ignored)")

    # --- Hermes -----------------------------------------------------------
    if args.skip_hermes:
        _say("  skipping Hermes wiring (--skip-hermes)")
    else:
        from steward.hermes.profiles import sync_all

        report = sync_all(
            config,
            provider=provider,
            model=model,
            base_url=base_url,
            context_length=spec.get("context_length"),
            env=env,
            # An explicit --llm/--model is a decision; re-running `init` to add
            # a person is not, and must not move a working model.
            overwrite_model=bool(args.llm or args.model),
        )
        for line in report:
            _say(f"  {line}")

    # --- done -------------------------------------------------------------
    _say(f"  people and scenes live in {config_path} - edit and restart to change them")
    _say("\nNext:")
    if spec["local"]:
        _say(f"  * local server: {spec['hint']}")
    _say("  1. steward doctor     verify model, hub, profiles and MCP wiring")
    _say("  2. steward demo       90-second demo that needs no hardware")
    _say("  3. steward run        identity daemon on 127.0.0.1:8790")
    _say("  4. hermes chat        or the per-person command, e.g. `arjun chat`")
    _say("")
    _say("  Full walkthrough: docs/QUICKSTART.md")
    return 0


# -- run -------------------------------------------------------------------

def cmd_run(args: argparse.Namespace) -> int:
    import uvicorn

    from steward.server import create_app

    _load_env_file()
    config = load_config(args.config)
    app = create_app(config, db_path=args.db or os.environ.get("STEWARD_DB"))
    _say(f"Steward daemon on http://{args.host}:{args.port}  (Ctrl-C to stop)")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


# -- enroll / who ----------------------------------------------------------

def _local_service(
    args: argparse.Namespace, *, allow_example: bool = False
) -> tuple[Config, IdentityService]:
    explicit = getattr(args, "config", None)
    try:
        config = load_config(explicit)
    except ConfigError:
        # Only read-only commands get the fallback, and never when a path was
        # named on the command line: `steward act` must not run a real side
        # effect against demo people, and a typo must not be papered over.
        example = _bundled_example() if allow_example and not explicit else None
        if example is None:
            raise
        _say(f"no steward.yaml found - using the shipped example ({example})\n")
        config = load_config(example)
    conn = db.init_db(getattr(args, "db", None) or os.environ.get("STEWARD_DB", "./var/steward.db"))
    return config, IdentityService(config, conn)


def cmd_enroll(args: argparse.Namespace) -> int:
    config, service = _local_service(args)
    if args.person not in config.people:
        _say(f"unknown person '{args.person}'. Known: {', '.join(config.people)}")
        return 2
    if args.voice:
        try:
            result = service.enroll_voice(args.person, args.voice)
        except Exception as exc:  # noqa: BLE001
            _say(f"enrolment failed: {exc}")
            return 1
        _say(f"enrolled {result['person']} from {result['samples']} clips (voice)")
        return 0
    _say("nothing to enrol: pass --voice <clips...>")
    return 2


def cmd_who(args: argparse.Namespace) -> int:
    _config, service = _local_service(args, allow_example=True)
    estimate = service.current()
    _say(f"person:     {estimate.person or '(unknown)'}")
    _say(f"decision:   {estimate.decision.value}")
    _say(f"confidence: {estimate.confidence:.2f}   evidence: {estimate.evidence:.2f}")
    if args.explain:
        for c in estimate.contributions[:10]:
            _say(f"  {c['kind']:<10} {c['person']:<8} score={c['score']:.2f} "
                 f"decay={c['decay']:.2f} delta={c['delta']:+.2f}  {c['source']}")
    return 0


def cmd_simulate(args: argparse.Namespace) -> int:
    config, service = _local_service(args, allow_example=True)
    if args.person not in config.people:
        _say(f"unknown person '{args.person}'")
        return 2
    now = time.time()
    for kind, score in ((SignalKind.VOICE, 0.93), (SignalKind.DEVICE, 0.9), (SignalKind.OS_SESSION, 0.95)):
        service.ingest(Signal(kind=kind, person=args.person, score=score, source="simulate", at=now))
    estimate = service.refit()
    _say(json.dumps(estimate.to_dict(), indent=2))
    return 0 if estimate.person == args.person else 1


# -- act -------------------------------------------------------------------

def cmd_act(args: argparse.Namespace) -> int:
    config, service = _local_service(args)
    conn = db.init_db(args.db or os.environ.get("STEWARD_DB", "./var/steward.db"))
    service.conn = conn
    executor = ActionExecutor(config, service, conn, dry_run=args.dry_run)
    payload = json.loads(args.args) if args.args else {}
    result = executor.execute(args.action, payload, person_id=args.person, confirmed=args.confirm)
    _say(json.dumps(result.to_dict(), indent=2))
    return 0 if result.ok else 1


# -- doctor ----------------------------------------------------------------

def cmd_doctor(args: argparse.Namespace) -> int:
    checks: list[tuple[str, bool, str]] = []

    try:
        config = load_config(args.config)
        checks.append((
            "config loads",
            True,
            f"{len(config.people)} people at {config.site.get('name')!r}",
        ))
    except ConfigError as exc:
        checks.append(("config loads", False, str(exc)))
        config = None

    if config:
        checks.append(("owner exists", any(p.is_owner for p in config.people.values()),
                       ", ".join(p.id for p in config.people.values() if p.is_owner)))
        required = {"home.lock.unlock", "finance.*", "credentials.*", "system.shell"}
        missing = required - set(config.policy.hard_deny)
        checks.append(("hard denies present", not missing,
                       f"missing: {sorted(missing)}" if missing else "unlock/payments/credentials/shell"))
        checks.append((
            "signal provenance",
            config.identity.require_signature,
            f"signed by {len(config.identity.sources)} source(s)"
            if config.identity.require_signature
            else "unsigned signals accepted; run `steward signal-key <source>`",
        ))
        budget = dict(getattr(config, "budget", {}) or {})
        checks.append((
            "budget cap",
            bool(budget.get("monthly_usd")),
            f"${float(budget['monthly_usd']):.2f}/month, {budget.get('on_exceed', 'notify')}"
            if budget.get("monthly_usd")
            else "no budget.monthly_usd; cost is tracked but not capped",
        ))

    db_path = args.db or os.environ.get("STEWARD_DB", "./var/steward.db")
    try:
        conn = db.init_db(db_path)
        db.audit(conn, person=None, action="doctor", risk="low", outcome="ok")
        checks.append(("database writable", True, str(Path(db_path).resolve())))
    except Exception as exc:  # noqa: BLE001
        checks.append(("database writable", False, str(exc)))

    token = os.environ.get("STEWARD_TOKEN") or _read_env(ENV_PATH).get("STEWARD_TOKEN", "")
    checks.append(("STEWARD_TOKEN set", bool(token), "from env or .env"))

    hermes = shutil.which("hermes")
    if hermes:
        hint = hermes
    elif Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        # The image is the control plane, not the agent loop. Say which of the
        # two supported ways to add Hermes is one command away from here.
        hint = "install Hermes on the desk that uses it, or start the container: `docker compose up -d`"
    else:
        hint = "install Hermes Agent first"
    checks.append(("hermes on PATH", bool(hermes), hint))

    from steward.hermes.profiles import hermes_home

    home = hermes_home()
    checks.append(("hermes home", home.exists(), str(home)))

    if home.exists():
        for name, ok, detail in check_model(home):
            checks.append((name, ok, detail))

    cfg_file = home / "config.yaml"
    servers: dict = {}
    if cfg_file.exists():
        try:
            import yaml as _yaml

            servers = (_yaml.safe_load(cfg_file.read_text(encoding="utf-8")) or {}).get("mcp_servers") or {}
        except Exception:  # noqa: BLE001 - a broken YAML is itself the finding
            servers = {}
    missing = [name for name in ("steward-identity", "steward-home", "steward-desktop") if name not in servers]
    over_http = any(isinstance(entry, dict) and entry.get("url") for entry in servers.values())
    if not missing and cfg_file.exists():
        detail = "3 servers over http" if over_http else "3 stdio servers"
    elif cfg_file.exists():
        detail = f"missing {', '.join(missing)} - run `steward init`"
    else:
        detail = "no ~/.hermes/config.yaml yet"
    checks.append(("mcp wired", cfg_file.exists() and not missing, detail))

    if config:
        for person in config.people.values():
            profile = home / "profiles" / person.profile
            checks.append((
                f"profile {person.profile}",
                profile.exists(),
                str(profile) if profile.exists()
                else f"missing {profile} - run `steward init` (without --skip-hermes)",
            ))

    from steward.adapters.browser import find_binary

    chrome = find_binary("chrome") or find_binary("edge")
    checks.append(("browser binary", bool(chrome), chrome or "install Chrome or Edge"))

    ha_url = os.environ.get("HA_URL") or _read_env(ENV_PATH).get("HA_URL", "")
    ha_token = os.environ.get("HA_TOKEN") or _read_env(ENV_PATH).get("HA_TOKEN", "")
    if ha_url and ha_token:
        try:
            from steward.adapters.home_assistant import HomeAssistant

            ha = HomeAssistant(ha_url, ha_token, timeout=5)
            count = len(ha.states())
            ha.close()
            checks.append(("home assistant", True, f"{count} entities"))
        except Exception as exc:  # noqa: BLE001
            checks.append(("home assistant", False, str(exc)[:120]))
    else:
        checks.append(("home assistant", False, "HA_URL/HA_TOKEN not set (text-only demo still works)"))

    if args.voice:
        from steward.identity.voice import voice_support

        support = voice_support()
        checks.append(("voice model", support["available"],
                       "ready" if support["available"] else "pip install -e \".[voice]\" (missing: "
                       + ", ".join(support["missing"]) + ")"))

    daemon_url = os.environ.get("STEWARD_URL") or _read_env(ENV_PATH).get("STEWARD_URL", "http://127.0.0.1:8790")
    try:
        with urllib.request.urlopen(daemon_url.rstrip("/") + "/healthz", timeout=2) as response:
            alive = response.status == 200
        checks.append(("daemon", alive, daemon_url))
    except (urllib.error.URLError, OSError, ValueError):
        checks.append(("daemon", False, f"{daemon_url} (start it with: steward run)"))

    hard_failures = [
        c for c in checks
        if not c[1] and c[0] in ("config loads", "database writable", "hard denies present")
    ]
    # A fail here does not stop the daemon or the demo, but it does stop
    # `hermes chat`, which is what the guides call step 5. Say so instead of
    # calling every remaining FAIL "optional".
    for_chat = [name for name, ok, _detail in checks
                if not ok and name in ("hermes on PATH", "model endpoint", "hermes home")]
    if args.json:
        _say(json.dumps({
            "version": __version__,
            "checks": [{"name": name, "pass": ok, "detail": detail}
                       for name, ok, detail in checks],
            "blocking_failures": [name for name, _ok, _detail in hard_failures],
            "ok": not hard_failures,
        }, indent=2))
        return 1 if hard_failures else 0

    _say("Steward doctor\n")
    for name, ok, detail in checks:
        _say(f"  [{_ok(ok)}] {name:<22} {detail}")
    _say("")
    if hard_failures:
        _say("Blocking problems above must be fixed before shipping this install.")
        return 1
    if for_chat:
        _say(f"Daemon and demo are ready. Before `hermes chat`, fix: {', '.join(for_chat)}. "
             "The other FAIL lines are optional integrations.")
    else:
        _say("Every link is up. Nothing here blocks `hermes chat`.")
    return 0


def cmd_hermes_config(args: argparse.Namespace) -> int:
    from steward.hermes.profiles import mcp_servers_block

    config = load_config(args.config)
    _say(json.dumps({"mcp_servers": mcp_servers_block(config)}, indent=2))
    return 0


def cmd_llm(args: argparse.Namespace) -> int:
    """Point every profile at a different model without touching people."""
    from steward.hermes.profiles import sync_all

    config = load_config(args.config)
    spec = PROVIDERS[args.provider]
    model = args.model or spec["model"]
    if not model:
        _say(f"{args.provider} needs an explicit --model (the name your server reports).")
        return 2
    env = _read_env(ENV_PATH)
    # Keep an endpoint this install already uses when the provider does not
    # change: a gateway is configured once. Switching provider drops it, because
    # a local endpoint would send cloud requests to 127.0.0.1.
    same_provider = env.get("STEWARD_LLM_PROVIDER", "") == args.provider
    base_url = _container_endpoint(
        args.base_url
        or spec["base_url"]
        or (env.get("STEWARD_LLM_BASE_URL", "") if same_provider else "")
    )
    updates = {
        "STEWARD_LLM_PROVIDER": args.provider,
        "STEWARD_LLM_MODEL": model,
        "STEWARD_LLM_BASE_URL": base_url or "",
    }
    _update_env(ENV_PATH, updates)
    env.update(updates)
    if spec["env"] and not (env.get(spec["env"]) or read_env_file(Path.home() / ".hermes" / ".env").get(spec["env"])):
        _say(f"  set {spec['env']} in ~/.hermes/.env before chatting")
    report = sync_all(
        config,
        provider=args.provider,
        model=model,
        base_url=base_url,
        context_length=spec.get("context_length"),
        env=env,
        overwrite_model=True,
    )
    for line in report:
        _say(f"  {line}")
    _say("\n  Done. Restart any running chat; `steward doctor` re-checks the endpoint.")
    return 0


class _DemoHome:
    """Four fake entities, so `steward demo` works before Home Assistant exists."""

    _ENTITIES: ClassVar[list[dict]] = [
        {"entity_id": "light.kitchen", "state": "off", "attributes": {"friendly_name": "Kitchen light"}},
        {"entity_id": "light.living_room", "state": "on", "attributes": {"friendly_name": "Living room"}},
        {"entity_id": "climate.study", "state": "heat", "attributes": {"current_temperature": 20.5}},
        {"entity_id": "media_player.tv", "state": "idle", "attributes": {"friendly_name": "Living room TV"}},
    ]

    def states(self) -> list[dict]:
        return [dict(entity) for entity in self._ENTITIES]

    def call_service(self, domain: str, service: str, *, entity_id=None, data=None):
        return [{"entity_id": entity_id, "service": f"{domain}.{service}"}]

    def close(self) -> None:
        return None


def cmd_demo(args: argparse.Namespace) -> int:
    """A 90-second demo of identity, policy and tools - no hardware, no side effects."""
    # A demo must not write into the site's audit trail, and must give the same
    # answer twice: habit priors from earlier runs would otherwise drift the
    # confidence numbers. Unless a database is named, use a throwaway one.
    throwaway: str | None = None
    if not args.db and not os.environ.get("STEWARD_DB"):
        import tempfile

        workspace = tempfile.mkdtemp(prefix="steward-demo-")
        throwaway = os.path.join(workspace, "demo.db")
        args.db = throwaway

    try:
        return _run_demo(args)
    finally:
        if throwaway:
            import shutil

            shutil.rmtree(os.path.dirname(throwaway), ignore_errors=True)


def _run_demo(args: argparse.Namespace) -> int:
    config, service = _local_service(args, allow_example=True)
    owner = next((person for person in config.people.values() if person.is_owner), None)
    if owner is None:
        _say("no owner in steward.yaml")
        return 1

    _say(f"Steward demo - {config.site.get('name')}")
    _say(f"{len(config.people)} people, dry run: nothing is unlocked, switched or launched.\n")

    # One clock for the whole demo. Quiet hours are wall-clock dependent and the
    # fusion confidence decays with the age of a signal, so both are taken at
    # local noon: the transcript — and the README figure generated from it — must
    # be byte-identical at any hour, or a check that compares them goes red
    # because the job ran at 06:29 instead of midday.
    policy_now = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0).timestamp()
    # Five seconds old, like a person who just walked in: a demo that prints a
    # perfect 1.00 would be advertising a number no real installation sees.
    now = policy_now - 5.0
    for kind, score, source in (
        (SignalKind.VOICE, 0.93, "demo: voice"),
        (SignalKind.DEVICE, 0.90, "demo: phone on the network"),
    ):
        service.ingest(Signal(kind=kind, person=owner.id, score=score, source=source, at=now))
    estimate = service.refit(now=policy_now)
    _say(f"1. identity   {estimate.person} / {estimate.decision.value} (confidence {estimate.confidence:.2f})")
    for contribution in estimate.contributions[:3]:
        _say(f"   evidence   {contribution['kind']:<10} +{contribution['delta']:.2f}  {contribution['source']}")

    executor = ActionExecutor(
        config, service, service.conn, ha=_DemoHome(), dry_run=True
    )
    scenes = (config.raw.get("home_assistant") or {}).get("scenes") or {"movie": "scene.movie"}
    calls = [
        ("home.read", {}, "read the house"),
        ("home.scene", {"scene": next(iter(scenes), "movie")}, "run a scene by name"),
        ("desktop.switch_account", {"service": "youtube", "app": "chrome"}, f"open {owner.name}'s YouTube"),
        ("home.lock.unlock", {"entity_id": "lock.front_door"}, "unlock the front door"),
    ]
    _say("\n2. tools")
    for action, payload, label in calls:
        result = executor.execute(action, payload, person_id=owner.id, confirmed=True,
                                  now=policy_now)
        _say(f"   {action:<24} {'ok' if result.ok else 'refused':<8} {label}")
        if not result.ok:
            _say(f"   {'':<24}          {result.reason}")

    _say("\n3. next")
    _say("   steward run          identity daemon on 127.0.0.1:8790")
    _say("   hermes chat          the agent, with these tools registered")
    _say(f"   {(owner.profile + ' chat'):<21}that person's own profile, memory and browser")
    return 0


# -- pilot / replay / shadow ------------------------------------------------

def cmd_pilot(args: argparse.Namespace) -> int:
    """The five numbers from ``docs/RESEARCH.md`` §8, from this install."""
    from steward import pilot

    config, service = _local_service(args, allow_example=True)
    data = pilot.collect(config, service.conn, days=args.days)
    text = json.dumps(data, indent=2, default=str) if args.json else pilot.render(data)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        _say(f"wrote {args.out}")
    else:
        _say(text)
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    """Re-decide a recorded window with different settings. Never applies."""
    from steward import replay as replay_module

    config, service = _local_service(args)
    now = time.time()
    try:
        since = replay_module.parse_time(args.since, now - args.days * 86400)
        until = replay_module.parse_time(args.until, now)
        overrides = replay_module.parse_overrides(args.set)
    except ValueError as exc:
        _say(f"steward: {exc}")
        return 2
    report = replay_module.replay(config, service.conn, since=since, until=until,
                                 overrides=overrides)
    _say(json.dumps(report, indent=2, default=str) if args.json
         else replay_module.render(report))
    return 0


def cmd_shadow(args: argparse.Namespace) -> int:
    """Run the full chain in observe-only mode, then report what it would do."""
    from steward import shadow as shadow_module

    # A report only reads the audit table, so the shipped example is fine when
    # there is no config yet; starting the daemon still needs a real site.
    if not args.report:
        # Same reason as `run`: shadow is a daemon, and the token it needs was
        # written to .env by `init`.
        _load_env_file()
    config, service = _local_service(args, allow_example=args.report)
    since = (
        time.time() - max(int(args.days), 1) * 86400 if args.report else time.time()
    )
    if not args.report:
        import threading

        import uvicorn

        from steward.server import create_app

        os.environ["STEWARD_SHADOW"] = "1"
        app = create_app(config, db_path=args.db or os.environ.get("STEWARD_DB"))
        server = uvicorn.Server(
            uvicorn.Config(app, host=args.host, port=args.port, log_level="info")
        )
        if args.minutes:
            delay = max(float(args.minutes), 0.01) * 60
            timer = threading.Timer(delay, lambda: setattr(server, "should_exit", True))
            timer.daemon = True
            timer.start()
            _say(f"shadow mode for {args.minutes:g} minutes on port {args.port} — nothing will execute")
        else:
            _say(f"shadow mode on port {args.port} — nothing will execute. Ctrl-C to stop and report.")
        try:
            server.run()
        except KeyboardInterrupt:  # pragma: no cover - interactive
            pass

    data = shadow_module.report(service.conn, since=since)
    text = json.dumps(data, indent=2, default=str) if args.json else shadow_module.render(data)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        _say(f"wrote {args.out}")
    else:
        _say("\n" + text)
    return 0


# -- apply -----------------------------------------------------------------

def cmd_apply(args: argparse.Namespace) -> int:
    """Diff steward.yaml against the filesystem, then optionally repair it."""
    from steward import reconcile

    config = load_config(args.config)
    env = _read_env(ENV_PATH)
    drifts = reconcile.plan(config, env=env)
    fixed: list[str] | None = None
    if args.apply and drifts:
        fixed = reconcile.apply(config, drifts, env=env)
    if args.json:
        _say(json.dumps({"drift": [d.to_dict() for d in drifts],
                         "applied": fixed or []}, indent=2))
    else:
        _say(reconcile.render(drifts, fixed=fixed))
    if args.apply and any(d.fixable for d in drifts):
        _say("\n  Restart running chats so they reload config.yaml and SOUL.md.")
    return 0 if not drifts or fixed is not None or not any(d.fixable for d in drifts) else 1


# -- privacy ---------------------------------------------------------------

def cmd_privacy(args: argparse.Namespace) -> int:
    from steward import privacy

    config, service = _local_service(args)
    try:
        if args.privacy_cmd == "export":
            payload = privacy.export(config, service.conn, args.person)
            text = json.dumps(payload, indent=2, default=str)
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8")
                _say(f"wrote {args.out}")
            else:
                _say(text)
            return 0
        if args.privacy_cmd == "delete":
            if not args.yes:
                plan = privacy.export(config, service.conn, args.person)
                _say(f"This would delete {args.person}'s biometrics and history:")
                _say(f"  signals {len(plan['data']['signals'])} · "
                     f"decisions {len(plan['data']['decisions'])} · "
                     f"audit rows {len(plan['data']['audit'])} · "
                     f"enrolments {len(plan['data']['enrollments'])}")
                _say("\nRe-run with --yes to delete. Export first if you need a copy.")
                return 2
            result = privacy.delete(config, service.conn, args.person, files=args.files)
            _say(json.dumps(result, indent=2, default=str))
            return 0
        if args.privacy_cmd == "policy":
            text = privacy.policy_document(config)
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8")
                _say(f"wrote {args.out}")
            else:
                _say(text)
            return 0
    except privacy.PrivacyError as exc:
        _say(f"steward: {exc}")
        return 2
    return 2


# -- ui / assist / cost ----------------------------------------------------

def cmd_ui(args: argparse.Namespace) -> int:
    """Serve the daemon and open the three-screen local UI.

    `steward run` and `steward ui` serve the same app on the same port, so the
    documented two-terminal flow (daemon in one, UI in the other) must detect a
    live daemon instead of failing to bind. If nothing answers, this becomes the
    daemon, and the UI is the same origin.
    """
    import threading
    import webbrowser

    import uvicorn

    from steward.server import create_app

    _load_env_file()
    url = f"http://{args.host}:{args.port}/ui"
    health = f"http://{args.host}:{args.port}/healthz"
    try:
        with urllib.request.urlopen(health, timeout=1.5) as response:
            alive = response.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        alive = False
    if alive:
        _say(f"A Steward daemon already answers on {args.host}:{args.port}.")
        _say(f"UI: {url} — paste STEWARD_TOKEN from {ENV_PATH.resolve() if ENV_PATH.exists() else ENV_PATH}")
        if not args.no_open:
            webbrowser.open(url)
        return 0

    config = load_config(args.config)
    app = create_app(config, db_path=args.db or os.environ.get("STEWARD_DB"))
    if not args.no_open:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    _say(f"Steward UI on {url} — paste the token from {ENV_PATH}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_assist(args: argparse.Namespace) -> int:
    """Home Assistant Assist bridge on its own port."""
    import uvicorn

    from steward.assist import create_app

    _load_env_file()
    config = load_config(args.config)
    app = create_app(config, db_path=args.db or os.environ.get("STEWARD_DB"))
    _say(f"Steward Assist bridge on http://{args.host}:{args.port}/api/conversation/process")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def cmd_cost(args: argparse.Namespace) -> int:
    from steward import ledger as ledger_module

    config, service = _local_service(args, allow_example=True)
    prices = dict(getattr(config, "budget", {}).get("prices") or {})
    data = ledger_module.summary(service.conn, days=args.days, prices=prices)
    state = ledger_module.status(config, service.conn)
    if args.enforce:
        if not state["over"]:
            _say("within budget; nothing to enforce")
            return 0
        from steward.hermes.profiles import sync_all

        provider = state["fallback_provider"]
        model = state["fallback_model"]
        updates = {"STEWARD_LLM_PROVIDER": provider, "STEWARD_LLM_MODEL": model,
                   "STEWARD_LLM_BASE_URL": ""}
        _update_env(ENV_PATH, updates)
        env = _read_env(ENV_PATH)
        for line in sync_all(config, provider=provider, model=model, env=env,
                             overwrite_model=True):
            _say(f"  {line}")
        _say(f"\n  Every profile now uses {provider}/{model}. Restart chats.")
        return 0
    if args.json:
        _say(json.dumps({"summary": data, "budget": state}, indent=2, default=str))
    else:
        _say(ledger_module.render(data, state))
    return 0


# -- listening and signing -------------------------------------------------

class _StopListening(Exception):
    pass


def cmd_listen(args: argparse.Namespace) -> int:
    """Watch a microphone, cut utterances, post them, discard the audio."""
    from steward import listen as listen_module

    url = args.url or _env_value("STEWARD_URL", "http://127.0.0.1:8790")
    token = _env_value("STEWARD_TOKEN")
    if not token:
        _say("STEWARD_TOKEN is not set. Run `steward init` first.")
        return 2

    segmenter = listen_module.Segmenter(
        threshold_db=args.threshold_db, min_speech_ms=args.min_speech_ms
    )
    stats = {"segments": 0, "identified": 0, "failed": 0}

    def on_segment(segment: listen_module.Segment) -> dict:
        result = listen_module.post_segment(url, token, segment)
        stats["segments"] += 1
        elapsed = (time.time() - segment.started_at) * 1000 if segment.started_at else 0
        if not result.get("ok"):
            stats["failed"] += 1
            _say(f"  clip {segment.duration_s:4.1f}s  error: {result.get('error')}")
            return result
        estimate = result.get("estimate") or {}
        if estimate.get("person"):
            stats["identified"] += 1
        _say(
            f"  clip {segment.duration_s:4.1f}s  peak {segment.peak_db:5.1f} dB  "
            f"→ {estimate.get('person') or 'nobody'} / {estimate.get('decision')} "
            f"({elapsed:.0f} ms)"
        )
        if args.once:
            raise _StopListening
        return result

    listener = listen_module.Listener(on_segment, segmenter,
                                      on_event=lambda message: _say(f"  ! {message}"))
    _say(f"Listening{' (file)' if args.wav else ''}; audio is never stored.")
    try:
        if args.wav:
            pcm = listen_module.read_pcm16(args.wav)
            for frame in listen_module.frames(pcm):
                listener.push(frame)
            listener.close()
        else:
            listen_module.capture_forever(
                listener.push, device=args.device, max_seconds=args.seconds
            )
            listener.close()
    except _StopListening:
        pass
    except (listen_module.ListenerUnavailable, FileNotFoundError) as exc:
        _say(f"steward: {exc}")
        return 2
    _say(f"\n{stats['segments']} utterance(s), {stats['identified']} identified, "
         f"{listener.dropped} dropped. Audio discarded.")
    return 0


def cmd_signal_key(args: argparse.Namespace) -> int:
    """Generate a per-sensor key and the configuration line to paste."""
    from steward import provenance

    key = provenance.new_key()
    _say(f"source: {args.source}")
    _say(f"key:    {key}")
    _say("")
    _say("Add this to steward.yaml:")
    _say("")
    _say("identity:")
    _say("  require_signature: true")
    _say("  sources:")
    _say(f"    {args.source}: \"{key}\"")
    _say("")
    _say("Then give the sensor the key as STEWARD_SIGNAL_KEY and have it POST")
    _say("the payload printed by `steward signal ... --show`.")
    return 0


def cmd_signal(args: argparse.Namespace) -> int:
    """Sign one signal as a sensor would, and optionally send it."""
    import urllib.error
    import urllib.request

    from steward import provenance

    key = args.key or _env_value("STEWARD_SIGNAL_KEY")
    if not key:
        _say("no key: pass --key or set STEWARD_SIGNAL_KEY (see `steward signal-key`)")
        return 2
    payload = provenance.signed_payload(
        key, kind=args.kind, person=args.person, score=args.score,
        source=args.source, nonce=args.nonce,
    )
    if args.show:
        _say(json.dumps(payload, indent=2))
        return 0
    token = _env_value("STEWARD_TOKEN")
    url = _env_value("STEWARD_URL", "http://127.0.0.1:8790").rstrip("/")
    request = urllib.request.Request(
        url + "/v1/signals", data=json.dumps(payload).encode(), method="POST"
    )
    request.add_header("Content-Type", "application/json")
    request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            _say(response.read().decode())
        return 0
    except urllib.error.HTTPError as exc:
        _say(f"rejected (HTTP {exc.code}): {exc.read().decode('utf-8', 'replace')}")
        return 1
    except (urllib.error.URLError, OSError) as exc:
        _say(f"daemon unreachable at {url}: {exc}")
        return 2


def cmd_redteam(args: argparse.Namespace) -> int:
    """Run the adversarial corpus against this build.

    The corpus runs against a throwaway database. It must audit every refusal,
    but those rows are synthetic: writing them to the site database would count
    as real traffic in `steward pilot` and push false-accept and profile-switch
    numbers off on a fresh install.
    """
    import tempfile

    from steward import adversarial

    config, site = _local_service(args, allow_example=True)
    try:
        with tempfile.TemporaryDirectory(prefix="steward-redteam-") as tmp:
            conn = db.init_db(str(Path(tmp) / "redteam.db"))
            try:
                service = IdentityService(config, conn)
                # dry_run keeps the browser and app adapters from launching
                # anything; the corpus only ever asks for actions that must be
                # refused before dispatch.
                executor = ActionExecutor(config, service, conn, dry_run=True)
                results = adversarial.run(executor)
                summary = adversarial.summary(results)
                _say(json.dumps(summary, indent=2) if args.json
                     else adversarial.render(results))
                return 0 if summary["clean"] else 1
            finally:
                # Windows refuses to remove the temporary directory while
                # SQLite still holds redteam.db open (WinError 32), so the
                # handle is closed before the context manager exits.
                conn.close()
    finally:
        # The site database `_local_service` opened is a file too.
        site.conn.close()


def _env_value(key: str, default: str = "") -> str:
    return os.environ.get(key) or _read_env(ENV_PATH).get(key, default)


def _load_env_file(path: Path | None = None) -> None:
    """Make ``.env`` visible to a process this command starts.

    ``steward init`` writes the generated ``STEWARD_TOKEN`` and the hub
    credentials to ``.env``; the daemon, the UI and the Assist bridge must then
    work in a fresh shell without the user exporting anything by hand. Real
    environment variables win, so a container's ``environment:`` block and an
    operator's ``export`` still override the file.
    """
    source = path or ENV_PATH
    if not source.exists():
        return
    for key, value in _read_env(source).items():
        if value and key not in os.environ:
            os.environ[key] = value


# -- parser ----------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="steward", description="Identity-aware automation agent")
    parser.add_argument("--version", action="version", version=f"steward {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="guided setup: model, hub, Hermes profiles, MCP wiring")
    p.add_argument("--config", default=None)
    p.add_argument("--yes", action="store_true", help="non-interactive, use defaults")
    p.add_argument("--llm", choices=sorted(PROVIDERS), default=None)
    p.add_argument("--model", default=None)
    p.add_argument("--base-url", default=None, help="OpenAI-compatible endpoint for local models")
    p.add_argument("--ha-url", default=None)
    p.add_argument("--ha-token", default=None)
    p.add_argument("--skip-hermes", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("run", help="run the identity daemon")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.add_argument("--host", default=os.environ.get("STEWARD_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.environ.get("STEWARD_PORT", "8790")))
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("enroll", help="enrol a person's voice")
    p.add_argument("person")
    p.add_argument("--voice", nargs="+", default=None, metavar="WAV")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_enroll)

    p = sub.add_parser("who", help="show the current identity estimate")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.add_argument("--explain", action="store_true")
    p.set_defaults(func=cmd_who)

    p = sub.add_parser("act", help="run one action locally through the policy engine")
    p.add_argument("action")
    p.add_argument("--person", default=None)
    p.add_argument("--args", default="{}", help="JSON object")
    p.add_argument("--confirm", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_act)

    p = sub.add_parser("simulate", help="feed sample signals and show the decision")
    p.add_argument("person")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("llm", help="switch model provider for every profile")
    p.add_argument("--provider", choices=sorted(PROVIDERS), required=True)
    p.add_argument("--model", default=None)
    p.add_argument("--base-url", default=None)
    p.add_argument("--config", default=None)
    p.set_defaults(func=cmd_llm)

    p = sub.add_parser("demo", help="90-second demo with no hardware and no side effects")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("doctor", help="verify model, hub, profiles, browsers, policy")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.add_argument("--voice", action="store_true", help="also load the voice model")
    p.add_argument("--json", action="store_true", help="machine-readable output for a monitor")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("hermes-config", help="print the mcp_servers block to paste into Hermes")
    p.add_argument("--config", default=None)
    p.set_defaults(func=cmd_hermes_config)

    p = sub.add_parser("pilot", help="the five numbers a client should be quoted")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", default=None, help="write the report to a file")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_pilot)

    p = sub.add_parser("replay", help="re-decide a recorded window with different settings")
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--since", default=None, help="epoch or 2026-12-01T08:00")
    p.add_argument("--until", default=None)
    p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                   help="identity setting to override (repeatable)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_replay)

    p = sub.add_parser("shadow", help="authorise everything, execute nothing, report")
    p.add_argument("--minutes", type=float, default=0, help="0 = until Ctrl-C")
    p.add_argument("--report", action="store_true", help="report on what was already observed")
    p.add_argument("--days", type=int, default=7, help="window for --report")
    p.add_argument("--json", action="store_true")
    p.add_argument("--out", default=None)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8790)
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_shadow)

    p = sub.add_parser("apply", help="reconcile profiles and wiring with steward.yaml")
    p.add_argument("--plan", action="store_true",
                   help="report drift only, repair nothing (the default)")
    p.add_argument("--apply", action="store_true", help="repair the fixable drift")
    p.add_argument("--json", action="store_true")
    p.add_argument("--config", default=None)
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("privacy", help="export, delete or document a person's data")
    privacy_sub = p.add_subparsers(dest="privacy_cmd", required=True)
    for name, help_text in (("export", "write a JSON subject-access export"),
                            ("delete", "erase biometrics and history"),
                            ("policy", "generate the retention policy document")):
        child = privacy_sub.add_parser(name, help=help_text)
        child.add_argument("--config", default=None)
        child.add_argument("--db", default=None)
        child.add_argument("--out", default=None)
        if name != "policy":
            child.add_argument("person")
        if name == "delete":
            child.add_argument("--yes", action="store_true", help="actually delete")
            child.add_argument("--files", action="store_true",
                               help="also remove profile and browser directories")
        child.set_defaults(func=cmd_privacy)

    p = sub.add_parser("ui", help="serve the daemon and open the local UI")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8790)
    p.add_argument("--no-open", action="store_true")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("assist", help="run the Home Assistant Assist bridge")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8791)
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_assist)

    p = sub.add_parser("cost", help="model cost, latency and the monthly cap")
    p.add_argument("--days", type=int, default=30)
    p.add_argument("--json", action="store_true")
    p.add_argument("--enforce", action="store_true",
                   help="move every profile to the fallback model if over budget")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_cost)

    p = sub.add_parser("listen", help="watch a microphone and post utterances")
    p.add_argument("--wav", default=None, help="segment a file instead of a live device")
    p.add_argument("--device", default=None, help="sounddevice index or name")
    p.add_argument("--seconds", type=float, default=None)
    p.add_argument("--once", action="store_true", help="stop after the first utterance (file mode)")
    p.add_argument("--threshold-db", type=float, default=-38.0)
    p.add_argument("--min-speech-ms", type=int, default=350)
    p.add_argument("--url", default=None)
    p.set_defaults(func=cmd_listen)

    p = sub.add_parser("signal-key", help="generate a per-sensor signing key")
    p.add_argument("source")
    p.set_defaults(func=cmd_signal_key)

    p = sub.add_parser("signal", help="sign (and optionally send) one sensor signal")
    p.add_argument("--source", required=True)
    p.add_argument("--kind", default="voice", choices=[k.value for k in SignalKind])
    p.add_argument("--person", default=None)
    p.add_argument("--score", type=float, default=0.9)
    p.add_argument("--key", default=None)
    p.add_argument("--nonce", default=None)
    p.add_argument("--show", action="store_true", help="print the payload, do not send")
    p.set_defaults(func=cmd_signal)

    p = sub.add_parser("redteam", help="run the adversarial corpus against this build")
    p.add_argument("--json", action="store_true")
    p.add_argument("--config", default=None)
    p.add_argument("--db", default=None)
    p.set_defaults(func=cmd_redteam)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ConfigError as exc:
        # A configuration mistake is a message, not a stack trace.
        _say(f"steward: {exc}")
        return 2
    except BrokenPipeError:
        # `steward doctor | grep -q config` closes the pipe as soon as it
        # matches. The command did its job; Python then fails again while
        # flushing stdout at exit, which is a traceback and status 1 for a
        # pipeline that worked (and, with `pipefail`, a failed CI step).
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
