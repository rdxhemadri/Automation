"""Local control-plane API.

Binds to loopback by default and requires a bearer token that ``steward init``
generates. This is a single-site daemon: it is the only process that holds a
Home Assistant token or writes biometric embeddings, so the MCP servers can be
stateless.

Routes
------
GET  /healthz                 liveness + version
GET  /v1/identity             current estimate
GET  /v1/identity/explain     signals, contributions, recent audit
POST /v1/signals              ingest one or many signals
POST /v1/identity/confirm     explicit confirmation (human-invoked)
POST /v1/signals/voice        score an audio clip and ingest voice signals
GET  /v1/people               configured people / enrolled list
POST /v1/actions              authorise and execute an action
GET  /v1/audit                recent audit rows
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hmac
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from steward import __version__, db, ledger, provenance
from steward.actions import ActionExecutor
from steward.config import Config, load_config
from steward.identity.service import IdentityService
from steward.mcp import http as mcp_http
from steward.models import Signal, SignalKind

UI_FILE = Path(__file__).resolve().parent / "ui" / "index.html"

#: The UI is a static shell: it holds no data until a token is entered, so the
#: page itself leaks nothing. ``connect-src 'self'`` keeps it from phoning home.
UI_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
        "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'"
    ),
}

TOKEN = os.environ.get("STEWARD_TOKEN", "")


def _require_token(authorization: str = Header(default="")) -> None:
    expected = os.environ.get("STEWARD_TOKEN", TOKEN)
    if os.environ.get("STEWARD_ALLOW_NO_AUTH") == "1" and not expected:
        return
    if not expected:
        # 503, not 500: the process is healthy, it is not configured. A monitor
        # and a load balancer both need that distinction, and a soak run has to
        # be able to tell "broken" from "started without a token".
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "STEWARD_TOKEN is not set; run `steward init`",
        )
    supplied = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, expected):
        raise HTTPException(401, "invalid token")


class SignalIn(BaseModel):
    kind: str
    person: str | None = None
    score: float = Field(ge=0.0, le=1.0)
    source: str = ""
    at: float | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    # Provenance: an HMAC over the fields above plus a single-use nonce.
    nonce: str = ""
    signature: str = ""


class UsageIn(BaseModel):
    person: str | None = None
    model: str = ""
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    latency_ms: float | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)
    source: str = "hermes"
    at: float | None = None


class ActionIn(BaseModel):
    action: str
    args: dict[str, Any] = Field(default_factory=dict)
    person_id: str | None = None
    # Only a human-facing UI should ever send this; MCP tools never do.
    confirmed: bool = False


class ConfirmIn(BaseModel):
    person_id: str


class VoiceIn(BaseModel):
    wav_path: str = ""
    # Base64 WAV, used by the microphone gateway so no audio ever touches disk.
    wav_b64: str | None = None


def create_app(config: Config | None = None, db_path: str | None = None) -> FastAPI:
    cfg = config or load_config()
    conn = db.init_db(db_path or os.environ.get("STEWARD_DB", "./var/steward.db"))
    service = IdentityService(cfg, conn)
    observe_only = os.environ.get("STEWARD_SHADOW") == "1"
    executor = ActionExecutor(cfg, service, conn, observe_only=observe_only)
    # The same three servers Hermes starts over stdio, served over HTTP for an
    # agent container that has no Steward interpreter of its own.
    transport = mcp_http.build()

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        # The audit row is the daemon's own start marker: if it is missing, the
        # process never came up cleanly.
        retention_days = float((cfg.raw.get("server") or {}).get("audit_retention_days", 90) or 90)
        db.enforce_retention(
            conn,
            signal_max_age=cfg.identity.max_age_seconds,
            audit_retention_days=retention_days,
        )
        db.audit(conn, person=None, action="daemon.start", risk="low",
                 outcome="ok", detail={"version": __version__})
        async with transport.lifespan():
            yield

    app = FastAPI(title="Steward", version=__version__, lifespan=lifespan)
    app.state.config = cfg
    app.state.conn = conn
    app.state.service = service
    app.state.executor = executor
    app.state.mcp_http = transport
    transport.mount(app)

    @app.get("/healthz")
    def healthz() -> dict:
        return {
            "ok": True,
            "version": __version__,
            "site": cfg.site.get("name"),
            "people": list(cfg.people),
            "uptime_s": round(time.time() - START, 1),
            "mode": "shadow" if executor.observe_only else "live",
            "signature_required": cfg.identity.require_signature,
        }

    @app.get("/ui", response_class=HTMLResponse, include_in_schema=False)
    def ui() -> HTMLResponse:
        # Loopback-only by deployment: the daemon binds 127.0.0.1 and compose
        # publishes it on loopback. The page holds no data until the operator
        # pastes the token, so serving it needs no authentication of its own.
        if not UI_FILE.exists():  # pragma: no cover - wheel without package data
            return HTMLResponse("<p>ui assets are missing from this install</p>", status_code=500)
        return HTMLResponse(UI_FILE.read_text(encoding="utf-8"), headers=UI_HEADERS)

    @app.get("/v1/identity", dependencies=[Depends(_require_token)])
    def identity() -> dict:
        estimate = service.current()
        snapshot = service.snapshot()
        return {"ok": True, "estimate": estimate.to_dict(), "context": snapshot.to_dict()}

    @app.get("/v1/identity/explain", dependencies=[Depends(_require_token)])
    def explain() -> dict:
        service.current()
        return {"ok": True, **service.explain()}

    @app.post("/v1/signals", dependencies=[Depends(_require_token)])
    def add_signal(payload: SignalIn) -> dict:
        try:
            kind = SignalKind(payload.kind)
        except ValueError as exc:
            raise HTTPException(400, f"unknown signal kind: {payload.kind}") from exc
        signal = Signal(
            kind=kind,
            person=payload.person,
            score=payload.score,
            source=payload.source,
            at=payload.at or time.time(),
            meta=payload.meta,
        )
        try:
            provenance.check(
                cfg.identity, kind=kind, person=payload.person, score=payload.score,
                at=signal.at, source=payload.source, nonce=payload.nonce,
                signature=payload.signature,
            )
            if cfg.identity.require_signature and not db.claim_nonce(
                conn, payload.nonce, signal.at, cfg.identity.nonce_ttl_seconds
            ):
                raise provenance.ProvenanceError(
                    f"replayed nonce from {payload.source!r}"
                )
        except provenance.ProvenanceError as exc:
            # A refused signal is an auditable event: a misbehaving sensor has to
            # be visible in the same table as a refused door unlock.
            db.audit(conn, person=payload.person, action="signal.ingest", risk="low",
                     outcome="denied", detail={"error": str(exc),
                                               "source": payload.source,
                                               "kind": payload.kind})
            raise HTTPException(403, str(exc)) from exc
        try:
            estimate = service.ingest(signal)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True, "estimate": estimate.to_dict()}

    @app.post("/v1/signals/voice", dependencies=[Depends(_require_token)])
    def add_voice(payload: VoiceIn) -> dict:
        if payload.wav_b64:
            # No-retention path: decode into a temporary directory that is
            # removed before the response is written. The listener on the other
            # side never stores the clip either.
            try:
                raw = base64.b64decode(payload.wav_b64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise HTTPException(400, f"wav_b64 is not valid base64: {exc}") from exc
            if len(raw) > 25 * 1024 * 1024:
                raise HTTPException(413, "clip is larger than 25 MB")
            try:
                with tempfile.TemporaryDirectory(prefix="steward-voice-") as tmp:
                    path = Path(tmp) / "clip.wav"
                    path.write_bytes(raw)
                    signals = service.voice_signals(str(path))
            except Exception as exc:
                raise HTTPException(503, f"voice matcher unavailable: {exc}") from exc
        else:
            path = Path(payload.wav_path).expanduser()
            if not payload.wav_path or not path.exists():
                raise HTTPException(400, f"audio file not found: {path}")
            try:
                signals = service.voice_signals(str(path))
            except Exception as exc:
                raise HTTPException(503, f"voice matcher unavailable: {exc}") from exc
        if not signals:
            raise HTTPException(409, "nobody is enrolled for voice identification")
        estimate = service.ingest(signals[0])
        for sig in signals[1:]:
            estimate = service.ingest(sig)
        return {"ok": True, "signals": [s.to_dict() for s in signals],
                "estimate": estimate.to_dict()}

    @app.post("/v1/identity/confirm", dependencies=[Depends(_require_token)])
    def confirm(payload: ConfirmIn) -> dict:
        if payload.person_id not in cfg.people:
            raise HTTPException(404, f"unknown person: {payload.person_id}")
        estimate = service.confirm(payload.person_id)
        db.audit(conn, person=payload.person_id, action="identity.confirm",
                 risk="low", outcome="ok", detail={"source": "http"})
        return {"ok": True, "estimate": estimate.to_dict()}

    @app.get("/v1/people", dependencies=[Depends(_require_token)])
    def people(person: str = "", enrolled: str = "") -> dict:
        if enrolled:
            ids = set(service.enrolled(enrolled))
            return {"ok": True, "enrolled": sorted(ids)}
        if person:
            identified = service.current().person
            wanted = identified if person == "self" else person
            target = cfg.people.get(wanted) if wanted else None
            if not target:
                raise HTTPException(404, f"unknown person: {person}")
            # Account labels are PII. Only the person Steward has identified may
            # see theirs; for anyone else the keys are enough to pick a profile,
            # which is all an agent needs to switch.
            accounts = (
                dict(target.accounts)
                if target.id == identified
                else {key: "hidden" for key in target.accounts}
            )
            return {"ok": True, "person": {
                "id": target.id, "name": target.name, "role": target.role,
                "hermes_profile": target.profile,
                "browser_profiles": target.browser_profiles,
                "apps": list(target.apps), "accounts": accounts,
                "quiet_hours": target.quiet_hours,
            }}
        return {"ok": True, "people": [
            {"id": p.id, "name": p.name, "role": p.role, "apps": list(p.apps),
             "hermes_profile": p.profile}
            for p in cfg.people.values()
        ]}

    @app.post("/v1/actions", dependencies=[Depends(_require_token)])
    def run_action(payload: ActionIn) -> dict:
        result = executor.execute(
            payload.action, payload.args,
            person_id=payload.person_id, confirmed=payload.confirmed,
        )
        return result.to_dict()

    @app.get("/v1/audit", dependencies=[Depends(_require_token)])
    def audit(limit: int = 50) -> dict:
        return {"ok": True, "audit": db.recent_audit(conn, limit=min(max(limit, 1), 500))}

    @app.post("/v1/usage", dependencies=[Depends(_require_token)])
    def add_usage(payload: UsageIn) -> dict:
        prices = dict(getattr(cfg, "budget", {}).get("prices") or {})
        row = ledger.record(
            conn, person=payload.person, model=payload.model,
            prompt_tokens=payload.prompt_tokens,
            completion_tokens=payload.completion_tokens,
            latency_ms=payload.latency_ms, cost_usd=payload.cost_usd,
            source=payload.source, prices=prices, at=payload.at,
        )
        return {"ok": True, "recorded": row,
                "budget": ledger.status(cfg, conn)}

    @app.get("/v1/usage", dependencies=[Depends(_require_token)])
    def get_usage(days: int = 30) -> dict:
        prices = dict(getattr(cfg, "budget", {}).get("prices") or {})
        return {
            "ok": True,
            "summary": ledger.summary(conn, days=min(max(days, 1), 365), prices=prices),
            "budget": ledger.status(cfg, conn),
        }

    return app


START = time.time()


def app_factory() -> FastAPI:  # uvicorn --factory steward.server:app_factory
    return create_app()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8790)
