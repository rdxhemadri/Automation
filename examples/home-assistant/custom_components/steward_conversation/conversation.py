"""Forward Assist turns to the Steward bridge and speak its answer."""

from __future__ import annotations

import aiohttp
from homeassistant.components.conversation import (
    ConversationEntity,
    ConversationInput,
    ConversationResult,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.intent import IntentResponse

from .const import CONF_TOKEN, CONF_URL, DOMAIN

TIMEOUT = aiohttp.ClientTimeout(total=20)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([StewardAgent(hass, entry)])


class StewardAgent(ConversationEntity):
    _attr_has_entity_name = True
    _attr_name = "Steward"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._attr_unique_id = f"{DOMAIN}_{entry.entry_id}"

    @property
    def supported_languages(self) -> list[str]:
        return ["en"]

    async def async_process(self, user_input: ConversationInput) -> ConversationResult:
        response = IntentResponse(language=user_input.language)
        url = str(self.entry.data[CONF_URL]).rstrip("/") + "/api/conversation/process"
        payload = {
            "text": user_input.text,
            "language": user_input.language,
            "conversation_id": user_input.conversation_id,
        }
        try:
            async with aiohttp.ClientSession(timeout=TIMEOUT) as session:
                async with session.post(
                    url,
                    json=payload,
                    headers={"Authorization": f"Bearer {self.entry.data[CONF_TOKEN]}"},
                ) as result:
                    body = await result.json()
            speech = body["response"]["speech"]["plain"]["speech"]
        except Exception:  # noqa: BLE001 - a satellite must always get an answer
            speech = "I cannot reach Steward right now."
        response.async_set_speech(speech)
        return ConversationResult(
            response=response, conversation_id=user_input.conversation_id
        )
