"""Authenticated MQTT transport and per-plug state."""

import asyncio
import logging
from time import monotonic

import aiomqtt
from aiomqtt.exceptions import MqttConnectError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util.ssl import client_context
from qubopy import QuboAuth, QuboAuthError, QuboError, QuboPlug
from qubopy.const import MQTT_BROKER_HOST, MQTT_BROKER_PORT

from .account import renewal_interrupted, save_tokens
from .protocol import (
    METER_INTERVAL,
    REFRESH,
    SWITCH,
    Readings,
    command,
    parse_report,
    readings,
)

_LOGGER = logging.getLogger(__name__)
STALE_AFTER = 2 * METER_INTERVAL


class Plug(DataUpdateCoordinator[Readings]):
    """One relay and its metering data. Only reports can change the relay state."""

    def __init__(self, hub: Hub, device: QuboPlug) -> None:
        super().__init__(hub.hass, _LOGGER, name=device.name, config_entry=hub.entry)
        self.hub = hub
        self.device = device
        self.address = f"{device.unit_id}/{device.device_id}"
        self.data = {}
        self.last_seen = 0.0
        self.meter_times: dict[str, float] = {}
        self._write_lock = asyncio.Lock()
        self._reported = asyncio.Event()

    async def _async_update_data(self) -> Readings:
        """Seed the relay from the cloud. Meter readings arrive over MQTT."""
        try:
            shadow = await self.device.refresh()
        except QuboAuthError as err:
            if renewal_interrupted(self.hub.auth, err):
                raise UpdateFailed("Session renewal interrupted") from None
            self.hub.entry.async_start_reauth(self.hass)
            raise UpdateFailed("Qubo authentication failed") from None
        except QuboError, OSError, ValueError:
            raise UpdateFailed("Cannot read plug state") from None
        finally:
            self.hub.save_session()
        # A missing relay value cannot confirm an earlier command.
        result = self.data.copy()
        result.pop("on", None)
        result.update(readings(SWITCH, shadow.reported.get(SWITCH)))
        return result

    def report(self, values: Readings) -> None:
        """Apply a partial report, preserving the last good values."""
        if not values:
            return
        if values.get("online") is False:
            self.meter_times.clear()
            self.async_set_updated_data({"online": False})
            return
        self.last_seen = monotonic()
        for key in values.keys() - {"on", "online"}:
            self.meter_times[key] = self.last_seen
        self.async_set_updated_data({**self.data, **values, "online": True})
        if "on" in values:
            self._reported.set()

    def expire(self, now: float) -> None:
        """Don't keep showing readings when a plug stops sending measurements."""
        if not self.data.get("online"):
            return
        if now - self.last_seen > STALE_AFTER:
            self.report({"online": False})
            return
        expired = {key for key, stamp in self.meter_times.items() if now - stamp > STALE_AFTER}
        if expired:
            for key in expired:
                del self.meter_times[key]
            self.async_set_updated_data({k: v for k, v in self.data.items() if k not in expired})

    async def set_power(self, on: bool) -> None:
        """Serialize relay commands and wait for independent confirmation."""
        async with self._write_lock:
            mqtt = self.hub.mqtt
            if mqtt is None or not self.data.get("online"):
                raise HomeAssistantError("Qubo plug is unavailable")
            self._reported.clear()
            payload = command(
                self.device.device_id,
                SWITCH,
                entity=self.device.entity_id,
                power="on" if on else "off",
            )
            try:
                await mqtt.publish(
                    f"/control/{self.address}/{SWITCH}", payload, qos=1, retain=False
                )
            except aiomqtt.MqttError, OSError, TimeoutError:
                raise HomeAssistantError("Could not send Qubo command") from None
            try:
                async with asyncio.timeout(5):
                    while True:
                        await self._reported.wait()
                        if self.data.get("on") is on:
                            return
                        self._reported.clear()
            except TimeoutError:
                # Some firmware updates the REST shadow without a monitor event.
                await self.async_refresh()
                if not self.last_update_success or self.data.get("on") is not on:
                    raise HomeAssistantError(
                        "The plug did not confirm the requested state"
                    ) from None


class Hub:
    """Share one verified TLS connection across all plugs on an account."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, auth: QuboAuth, devices: list[QuboPlug]
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.auth = auth
        self.mqtt: aiomqtt.Client | None = None
        self.plugs = {plug.address: plug for plug in (Plug(self, d) for d in devices)}

    def save_session(self) -> None:
        save_tokens(self.hass, self.entry, self.auth)

    async def run(self) -> None:
        """Reconnect on network errors, allowing HA to cancel on unload."""
        delay = 5
        while True:
            try:
                token = await self.auth.get_valid_access_token()
                self.save_session()
                async with aiomqtt.Client(
                    MQTT_BROKER_HOST,
                    MQTT_BROKER_PORT,
                    username=self.auth.user_uuid,
                    password=token,
                    tls_context=client_context(),
                    timeout=10,
                ) as mqtt:
                    for plug in self.plugs.values():
                        codes = await mqtt.subscribe(f"/monitor/{plug.address}/#")
                        if any(
                            (code if isinstance(code, int) else code.value) >= 128 for code in codes
                        ):
                            raise aiomqtt.MqttError("Subscription rejected")
                    self.mqtt = mqtt
                    delay = 5
                    await self._listen(mqtt)
            except (aiomqtt.MqttError, QuboError, OSError) as err:
                if (isinstance(err, QuboAuthError) and not renewal_interrupted(self.auth, err)) or (
                    isinstance(err, MqttConnectError)
                    and getattr(err.rc, "value", err.rc) in (4, 5, 134, 135)
                ):
                    self.entry.async_start_reauth(self.hass)
                    return
                _LOGGER.warning(
                    "Qubo connection interrupted (%s), retrying in %s s", type(err).__name__, delay
                )
            finally:
                self.mqtt = None
                for plug in self.plugs.values():
                    plug.report({"online": False})
            await asyncio.sleep(delay)
            delay = min(300, delay * 2)

    async def _listen(self, mqtt: aiomqtt.Client) -> None:
        while True:
            await self.auth.get_valid_access_token()
            self.save_session()
            for plug in self.plugs.values():
                plug.expire(monotonic())
                if plug.data.get("online") and "on" not in plug.data:
                    await plug.async_refresh()
                payload = command(plug.device.device_id, REFRESH, user=self.auth.user_uuid or "")
                await mqtt.publish(
                    f"/control/{plug.address}/{REFRESH}", payload, qos=1, retain=False
                )
            try:
                async with asyncio.timeout(METER_INTERVAL - 5):
                    async for msg in mqtt.messages:
                        if msg.retain or not isinstance(msg.payload, bytes):
                            continue
                        address, _, service = (
                            str(msg.topic).removeprefix("/monitor/").rpartition("/")
                        )
                        if target := self.plugs.get(address):
                            values = parse_report(msg.payload, target.device.device_id, service)
                            if (
                                values
                                and values.get("online") is not False
                                and not target.data.get("online")
                                and "on" not in values
                            ):
                                await target.async_refresh()
                            target.report(values)
            except TimeoutError:
                continue


type QuboEntry = ConfigEntry[Hub]
