"""MCP server: home.

Thin wrapper over Home Assistant. Steward adds identity, policy and audit;
Home Assistant keeps doing device work.

    python -m steward.mcp.home
"""

from __future__ import annotations

from steward.mcp._server import act, get, make_server, run_server

mcp = make_server("steward-home")


@mcp.tool()
def home_status() -> dict:
    """Read the current state of the site's devices.

    Returns a compact, token-cheap list of entity ids with their states.
    Always call this before changing anything so entity ids are real rather
    than invented.
    """
    return act("home.read")


@mcp.tool()
def set_device(entity_id: str, state: str) -> dict:
    """Set one device to a target state.

    Args:
        entity_id: Exact Home Assistant entity id, e.g. `light.kitchen`.
        state: Target — `on`/`off`, a brightness percentage for lights, a
            temperature in °C for climate, `open`/`closed` for covers.

    Locks may only be locked, never unlocked; unlocking is hard-denied.
    """
    return act("home.control", entity_id=entity_id, state=state)


@mcp.tool()
def run_scene(scene: str) -> dict:
    """Activate a configured scene by name (e.g. `movie`, `good_night`).

    Scene names come from `home_assistant.scenes` in steward.yaml.
    """
    return act("home.scene", scene=scene)


@mcp.tool()
def who_is_home() -> dict:
    """Report the identified person(s) plus presence entities from Home Assistant.

    Combines Steward's identity estimate with Home Assistant's own
    device_tracker/person states. Read-only.
    """
    identity = get("/v1/identity")
    return {"identity": identity, "presence": act("home.read")}


if __name__ == "__main__":
    run_server(mcp)
