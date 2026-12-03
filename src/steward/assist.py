"""Home Assistant Assist bridge.

Adoption is decided by where people already speak. In a home that is HA
Assist, a satellite in the kitchen, or the HA app — not ``hermes chat`` in a
terminal. This exposes Steward's identity and policy over the conversation
contract HA uses, so the household asks the assistant it already has and
Steward supplies *who* and *whether*, while HA supplies the device plane.

The bridge is a translation layer, not a second brain: every device call goes
through ``ActionExecutor`` and therefore through the same policy engine, the
same hard denies and the same audit trail as an MCP tool call.

Wire it into HA with ``examples/home-assistant/custom_components/steward_conversation``
(a conversation agent) or call it from a ``rest_command`` if you prefer YAML.

    steward assist --port 8791
    curl -s -X POST localhost:8791/api/conversation/process \\
      -H "Authorization: Bearer $STEWARD_TOKEN" \\
      -H 'Content-Type: application/json' \\
      -d '{"text": "who is home"}'
"""

from __future__ import annotations

import hmac
import os
import re
import time
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from steward import db
from steward.actions import ActionExecutor
from steward.config import Config, load_config
from steward.identity.service import IdentityService


class ConversationIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    language: str = "en"
    conversation_id: str | None = None
    # HA passes the satellite/device area; kept for future per-room thresholds.
    area: str | None = None


def _speech(text: str, *, response_type: str = "action_done",
            data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "response": {
            "response_type": response_type,
            "speech": {"plain": {"speech": text}},
            "data": data or {},
        }
    }


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower()).strip(" ?!.")


def _entity_from(text: str, states: list[dict]) -> str | None:
    """Find the entity whose friendly name best matches the spoken words.

    Exact token containment only: guessing between ``light.kitchen`` and
    ``light.kitchen_ceiling`` is how an assistant turns on the wrong light, and
    the executor will refuse an invented id anyway.
    """
    words = set(re.findall(r"[a-z0-9]+", text))
    if not words:
        return None
    best: tuple[int, str] | None = None
    for state in states:
        entity_id = str(state.get("entity_id") or "")
        friendly = str((state.get("attributes") or {}).get("friendly_name") or "")
        candidates = set(re.findall(r"[a-z0-9]+", f"{entity_id.replace('.', ' ')} {friendly}"))
        if not candidates:
            continue
        overlap = len(words & candidates)
        if overlap and (best is None or overlap > best[0]):
            best = (overlap, entity_id)
    return best[1] if best else None


def answer(text: str, *, config: Config, service: IdentityService,
           executor: ActionExecutor) -> tuple[str, dict[str, Any]]:
    """One turn: text in, speech out. Pure enough to test without HA."""
    said = _clean(text)
    estimate = service.current()
    person = estimate.person
    who = config.people.get(person or "")

    if not said:
        return "I did not catch that.", {"intent": "empty"}

    if re.search(r"\b(who('| i)?s (here|home|there)|who is (here|home|there)|who am i)\b", said):
        if who and estimate.decision.value in {"confident", "candidate"}:
            return (
                (f"{who.name} is here, and I am "
                f"{'sure' if estimate.decision.value == 'confident' else 'fairly sure'}."),
                {"intent": "identity", "person": who.id,
                 "decision": estimate.decision.value,
                 "confidence": round(estimate.confidence, 3)},
            )
        return "I cannot tell who is here right now.", {"intent": "identity", "person": None}

    if re.search(r"\b(what can you do|help|capabilities)\b", said):
        return (
            ("I know who is present, I can run scenes and control lights, and I can "
            "open the right browser profile for the person here. I refuse locks, "
            "alarms, payments and shell commands."),
            {"intent": "help"},
        )

    if said.startswith(("unlock", "disarm", "open the door", "open the garage")):
        result = executor.execute("home.lock.unlock", {}, person_id=person, confirmed=False)
        return (
            ("I cannot unlock doors or disarm alarms. That is a fixed rule, not a "
            "permission setting."),
            {"intent": "denied", "reason": result.reason},
        )

    scene = re.match(r"^(?:run|start|activate|set)\s+(?:the\s+)?(.+?)(?:\s+scene)?$", said)
    if scene:
        wanted = scene.group(1).strip()
        result = executor.execute("home.scene", {"scene": wanted}, person_id=person)
        if result.ok:
            names = ", ".join((config.raw.get("home_assistant") or {}).get("scenes") or {})
            return f"Running {wanted}.", {"intent": "scene", "scene": wanted}
        if "unknown scene" in result.reason:
            return (
                f"I do not know a scene called {wanted}. I know: {names or 'none yet'}.",
                {"intent": "scene", "error": result.reason},
            )
        return f"I could not run that: {result.reason}", {"intent": "scene", "error": result.reason}

    toggle = re.match(r"^(turn|switch)\s+(on|off)\s+(?:the\s+)?(.+)$", said)
    if toggle:
        state, target = toggle.group(2), toggle.group(3)
        try:
            entity_id = _entity_from(target, executor.ha.states())
        except Exception as exc:  # noqa: BLE001 - hub down is an answer, not a crash
            return f"I cannot reach Home Assistant: {type(exc).__name__}.", {"intent": "device"}
        if not entity_id:
            return f"I could not find anything called {target}.", {"intent": "device"}
        result = executor.execute(
            "home.control", {"entity_id": entity_id, "state": state}, person_id=person
        )
        if result.ok:
            return f"Turned {entity_id.split('.')[-1].replace('_', ' ')} {state}.", {
                "intent": "device", "entity_id": entity_id, "state": state,
            }
        return f"I could not do that: {result.reason}", {"intent": "device", "error": result.reason}

    if said in {"status", "what is the status", "is the door locked"}:
        result = executor.execute("home.read", {}, person_id=person)
        if result.ok:
            return str(result.data.get("summary") or "I cannot see any devices."), {"intent": "read"}
        return f"I could not read the house: {result.reason}", {"intent": "read"}

    return (
        "I can tell you who is here, run a scene, or turn something on or off.",
        {"intent": "fallback"},
    )


def create_app(config: Config | None = None, db_path: str | None = None) -> FastAPI:
    cfg = config or load_config()
    conn = db.init_db(db_path or os.environ.get("STEWARD_DB", "./var/steward.db"))
    service = IdentityService(cfg, conn)
    executor = ActionExecutor(cfg, service, conn)

    def require_token(authorization: str = Header(default="")) -> None:
        expected = os.environ.get("STEWARD_TOKEN", "")
        if os.environ.get("STEWARD_ALLOW_NO_AUTH") == "1" and not expected:
            return
        if not expected:
            raise HTTPException(503, "STEWARD_TOKEN is not set; run `steward init`")
        supplied = authorization.removeprefix("Bearer ").strip()
        if not hmac.compare_digest(supplied, expected):
            raise HTTPException(401, "invalid token")

    app = FastAPI(title="Steward Assist bridge", version="1")

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "site": cfg.site.get("name"), "people": list(cfg.people)}

    @app.post("/api/conversation/process", dependencies=[Depends(require_token)])
    def conversation(payload: ConversationIn) -> dict:
        started = time.time()
        try:
            speech, data = answer(payload.text, config=cfg, service=service, executor=executor)
        except Exception as exc:  # noqa: BLE001 - never 500 a satellite
            db.audit(conn, person=None, action="assist.turn", risk="low",
                     outcome="error", detail={"error": type(exc).__name__, "text": payload.text[:200]})
            speech, data = "Something went wrong on my side.", {"intent": "error"}
        data["latency_ms"] = round((time.time() - started) * 1000, 1)
        response = _speech(speech, data=data)
        response["conversation_id"] = payload.conversation_id
        response["language"] = payload.language
        return response

    return app
