"""Home Assistant adapter (REST).

Deliberately thin: Home Assistant already owns device discovery, pairing and
automation. Steward only needs (a) a state read for the model to reason about
and (b) a service call it has already authorised. MQTT-only sites can point
``home_assistant.url`` at any REST bridge.

Docs: https://developers.home-assistant.io/docs/api/rest/
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

INTERESTING_DOMAINS = (
    "light",
    "switch",
    "climate",
    "cover",
    "media_player",
    "lock",
    "fan",
    "scene",
    "script",
    "binary_sensor",
    "sensor",
    "person",
    "device_tracker",
)

MAX_ENTITIES = 80


class HomeAssistantError(RuntimeError):
    pass


class HomeAssistant:
    def __init__(self, url: str, token: str, timeout: float = 10.0) -> None:
        if not url or not token:
            raise HomeAssistantError("Home Assistant url and token are required")
        self.url = url.rstrip("/")
        self.token = token
        self.timeout = timeout
        self._client = None

    def _http(self):
        if self._client is None:
            try:
                import httpx
            except ImportError as exc:  # pragma: no cover
                raise HomeAssistantError("httpx is required: pip install httpx") from exc
            self._client = httpx.Client(
                timeout=self.timeout,
                headers={
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                },
            )
        return self._client

    # -- reads -------------------------------------------------------------
    def states(self) -> list[dict[str, Any]]:
        response = self._http().get(f"{self.url}/api/states")
        if response.status_code != 200:
            raise HomeAssistantError(
                f"Home Assistant returned HTTP {response.status_code}: {response.text[:200]}"
            )
        return response.json()

    def state(self, entity_id: str) -> dict[str, Any]:
        response = self._http().get(f"{self.url}/api/states/{entity_id}")
        if response.status_code == 404:
            raise HomeAssistantError(f"unknown entity: {entity_id}")
        if response.status_code != 200:
            raise HomeAssistantError(f"Home Assistant HTTP {response.status_code}")
        return response.json()

    # -- writes ------------------------------------------------------------
    def call_service(
        self,
        domain: str,
        service: str,
        *,
        entity_id: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = dict(data or {})
        if entity_id:
            payload["entity_id"] = entity_id
        response = self._http().post(f"{self.url}/api/services/{domain}/{service}", json=payload)
        if response.status_code >= 400:
            raise HomeAssistantError(
                f"service {domain}.{service} failed: HTTP {response.status_code} {response.text[:200]}"
            )
        try:
            return response.json()
        except ValueError:
            return {"ok": True}

    def scenes(self) -> dict[str, str]:
        return {
            s["entity_id"]: s["attributes"].get("friendly_name", s["entity_id"])
            for s in self.states()
            if s["entity_id"].startswith("scene.")
        }

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None


def summarize_states(states: Iterable[dict[str, Any]], limit: int = MAX_ENTITIES) -> str:
    """Compact, token-cheap state dump for the model.

    Entity ids are preserved verbatim — a model that invents one gets a clear
    'unknown entity' error instead of silently toggling the wrong lamp.
    """
    by_domain: dict[str, list[str]] = {}
    for state in states:
        entity_id = state.get("entity_id", "")
        domain = entity_id.split(".")[0]
        if domain not in INTERESTING_DOMAINS:
            continue
        attrs = state.get("attributes") or {}
        name = attrs.get("friendly_name") or entity_id
        value = state.get("state", "?")
        unit = attrs.get("unit_of_measurement") or ""
        line = f"{entity_id} = {value}{(' ' + unit) if unit else ''} ({name})"
        by_domain.setdefault(domain, []).append(line)

    lines: list[str] = []
    for domain in INTERESTING_DOMAINS:
        items = by_domain.get(domain)
        if not items:
            continue
        lines.append(f"[{domain}]")
        lines.extend(sorted(items)[: limit // 4 + 1])
        if len(lines) > limit:
            lines.append("… truncated")
            break
    return "\n".join(lines) or "(no devices exposed)"


def map_state_to_service(entity_id: str, desired: str) -> tuple[str, str, dict[str, Any]]:
    """Translate a natural target state into (domain, service, data).

    Pure function so the mapping is testable without a hub, and so the policy
    layer can see the *effect* (``lock``) rather than a vague ``set_state``.
    """
    domain = entity_id.split(".")[0]
    desired_raw = str(desired).strip()
    desired = desired_raw.lower()

    if domain == "lock":
        if desired in ("locked", "lock"):
            return domain, "lock", {}
        raise ValueError("unlocking is not supported: it is hard-denied by policy")
    if domain == "cover":
        if desired in ("open", "opening"):
            return domain, "open_cover", {}
        if desired in ("close", "closed", "closing"):
            return domain, "close_cover", {}
        if desired.isdigit():
            return domain, "set_cover_position", {"position": int(desired)}
        raise ValueError(f"unsupported cover state: {desired_raw}")
    if domain == "climate":
        try:
            temperature = float(desired_raw)
        except ValueError as exc:
            raise ValueError(
                f"climate targets a temperature in °C, got {desired_raw!r}"
            ) from exc
        return domain, "set_temperature", {"temperature": temperature}
    if domain == "media_player":
        mapping = {
            "play": "media_play",
            "pause": "media_pause",
            "stop": "media_stop",
            "next": "media_next_track",
            "previous": "media_previous_track",
        }
        if desired in mapping:
            return domain, mapping[desired], {}
    if domain == "scene":
        return "scene", "turn_on", {}
    if domain in ("light", "switch", "fan", "input_boolean", "automation"):
        if desired in ("on", "off"):
            return domain, f"turn_{desired}", {}
        if domain == "light" and desired.isdigit():
            return domain, "turn_on", {"brightness_pct": int(desired)}
        raise ValueError(f"unsupported {domain} state: {desired_raw}")

    raise ValueError(f"cannot map {entity_id} to a service call")
