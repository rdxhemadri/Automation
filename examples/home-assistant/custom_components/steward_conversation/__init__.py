"""Steward as a Home Assistant conversation agent.

This is a thin client for `steward assist` (port 8791). It holds no logic and no
policy: every sentence is forwarded to Steward, which answers with who is
present and whether an action is allowed. A refusal is spoken, not swallowed.

Copy this directory to `config/custom_components/steward_conversation`, restart
Home Assistant, then add the integration and point it at the bridge:

    http://127.0.0.1:8791        (bridge on the same machine as HA)
    http://<mini-pc>:8791        (bridge elsewhere on the LAN — see the warning
                                  in examples/home-assistant/README.md)

Requires Home Assistant 2023.3 or newer. Steward's own CI cannot import Home
Assistant, so this file is exercised by hand, not by `pytest`.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN

PLATFORMS = ["conversation"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = entry
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unloaded
