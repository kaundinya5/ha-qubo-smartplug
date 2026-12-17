"""Qubo Smart Plug for Home Assistant."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from qubopy import QuboAuth, QuboAuthError, QuboError

from .account import discover, renewal_interrupted, save_tokens
from .hub import Hub, QuboEntry

PLATFORMS = [Platform.SWITCH, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: QuboEntry) -> bool:
    auth = QuboAuth(device_id=entry.data["device_id"], session=async_get_clientsession(hass))
    auth.set_tokens(**entry.data["tokens"])
    try:
        devices = await discover(hass, auth)
    except QuboAuthError as err:
        if renewal_interrupted(auth, err):
            raise ConfigEntryNotReady("Qubo session renewal interrupted") from None
        raise ConfigEntryAuthFailed("Sign in to Qubo again") from None
    except QuboError, OSError, ValueError:
        raise ConfigEntryNotReady("Cannot reach Qubo") from None
    finally:
        save_tokens(hass, entry, auth)
    if not devices:
        raise ConfigEntryNotReady("No Qubo plugs found")
    entry.runtime_data = hub = Hub(hass, entry, auth, devices)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(hass, hub.run(), "Qubo plug MQTT")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: QuboEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
