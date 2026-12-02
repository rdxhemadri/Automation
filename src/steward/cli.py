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
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import ClassVar

from steward import __version__, db
from steward.actions import ActionExecutor
from steward.config import Config, ConfigError, load_config
from steward.hermes.models import PROVIDERS, check_model, read_env_file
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

def _say(message: str = "") -> None:
    print(message)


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

    # --- model ------------------------------------------------------------
    # Local first: it is the only option that keeps the household's data on the
    # machine and needs no account. Cloud is two keystrokes away if there is no
    # GPU. Both end up as the same `model:` block in every Hermes profile.
    provider = args.llm or env.get("STEWARD_LLM_PROVIDER", "")
    model = args.model or env.get("STEWARD_LLM_MODEL", "")
    base_url = args.base_url or env.get("STEWARD_LLM_BASE_URL", "")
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
        base_url = base_url or spec["base_url"]
        if not model:
            model = _ask("  model name exactly as the server reports it", "qwen3:8b") or "qwen3:8b"
        _say(f"  endpoint: {base_url}")
        _say(f"  before the first chat: {spec['hint']}")
    else:
        # Cloud providers never need an endpoint, and a leftover local one would
        # silently send their requests to 127.0.0.1.
        base_url = args.base_url or ""
    if spec["env"]:
        existing = env.get(spec["env"]) or read_env_file(Path.home() / ".hermes" / ".env").get(spec["env"], "")
        if interactive and not existing:
            _say(f"  {spec['hint']}")
            api_key = _ask(f"  {spec['env']} (blank = add it later to ~/.hermes/.env)", secret=True)
            if api_key:
                updates[spec["env"]] = api_key
    updates["STEWARD_LLM_PROVIDER"] = provider
    updates["STEWARD_LLM_MODEL"] = model
    updates["STEWARD_LLM_BASE_URL"] = base_url or ""

    # --- hub --------------------------------------------------------------
    ha_url = args.ha_url or env.get("HA_URL", "")
    ha_token = args.ha_token or ""
    if interactive and not ha_url:
        _say("\nHome Assistant (press Enter to skip and configure later)")
        ha_url = _ask("  URL", "http://homeassistant.local:8123")
        if ha_url:
            ha_token = _ask("  long-lived access token", secret=True)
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
    checks.append(("hermes on PATH", bool(hermes), hermes or "install Hermes Agent first"))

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
    checks.append((
        "mcp wired",
        cfg_file.exists() and not missing,
        "3 stdio servers" if not missing and cfg_file.exists() else (
            f"missing {', '.join(missing)} - run `steward init`" if cfg_file.exists() else "no ~/.hermes/config.yaml yet"
        ),
    ))

    if config:
        for person in config.people.values():
            profile = home / "profiles" / person.profile
            checks.append((f"profile {person.profile}", profile.exists(), str(profile)))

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

    _say("Steward doctor\n")
    for name, ok, detail in checks:
        _say(f"  [{_ok(ok)}] {name:<22} {detail}")
    hard_failures = [c for c in checks if not c[1] and c[0] in ("config loads", "database writable", "hard denies present")]
    _say("")
    if hard_failures:
        _say("Blocking problems above must be fixed before shipping this install.")
        return 1
    _say("Core checks pass. Soft failures are optional integrations.")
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
    base_url = args.base_url or spec["base_url"]
    env = _read_env(ENV_PATH)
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
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("hermes-config", help="print the mcp_servers block to paste into Hermes")
    p.add_argument("--config", default=None)
    p.set_defaults(func=cmd_hermes_config)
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


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
