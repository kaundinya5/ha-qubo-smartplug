"""Account discovery and refreshable session persistence."""

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from qubopy import QuboAuth, QuboAuthError, QuboClient, QuboPlug


def credentials(auth: QuboAuth) -> dict[str, Any]:
    """Only persist what is needed for the next login."""
    if not (tokens := auth.tokens):
        raise QuboAuthError("Missing session")
    return {
        "device_id": auth.device_id,
        "tokens": tokens.model_dump(
            include={"user_uuid", "access_token", "refresh_token", "expires_at"}
        ),
    }


def save_tokens(hass: HomeAssistant, entry: ConfigEntry, auth: QuboAuth) -> None:
    """Keep rotated refresh tokens across restarts."""
    if auth.tokens and (data := credentials(auth)) != entry.data:
        hass.config_entries.async_update_entry(entry, data=data)


async def discover(hass: HomeAssistant, auth: QuboAuth) -> list[QuboPlug]:
    """Ignore cameras and other products on the same account."""
    client = QuboClient(auth, session=async_get_clientsession(hass))
    return [
        device
        for device in await client.get_all_devices()
        if isinstance(device, QuboPlug)
        and device.model.upper().startswith("HSP")
        and device.entity_id
        and all(
            part and not any(c in part for c in "/+#\0")
            for part in (device.device_id, device.unit_id)
        )
        and not device.info.extra_data.get("isDeleted", False)
    ]


def renewal_interrupted(auth: QuboAuth, error: QuboAuthError) -> bool:
    """qubopy wraps renewal failures but clears tokens on credential rejection."""
    return bool(error.__cause__ and auth.tokens and auth.tokens.refresh_token)
