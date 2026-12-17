"""Home Assistant lifecycle, entity state, MQTT reconnect and command handling."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import aiomqtt
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from qubopy import DeviceShadow, QuboAuthError, QuboClient, QuboConnectionError

from custom_components.qubo_smartplug.hub import STALE_AFTER
from custom_components.qubo_smartplug.protocol import METER, REFRESH, SWITCH


class Broker:
    """Drive the real consumer through a queue instead of network sockets."""

    def __init__(self):
        self.queue = asyncio.Queue()
        self.subscribe = AsyncMock(return_value=[0])
        self.ready = asyncio.Event()
        self.publish = AsyncMock(side_effect=lambda *args, **kwargs: self.ready.set())
        self.connections = 0
        self.closed = asyncio.Event()

    async def __aenter__(self):
        self.connections += 1
        return self

    async def __aexit__(self, *args):
        self.closed.set()

    @property
    async def messages(self):
        while True:
            msg = await self.queue.get()
            if isinstance(msg, Exception):
                self.queue.task_done()
                raise msg
            yield msg
            self.queue.task_done()

    def emit(self, service, values, address="unit/device", retain=False):
        payload = json.dumps({"devices": {"services": {service: {"attributes": values}}}}).encode()
        self.queue.put_nowait(
            SimpleNamespace(topic=f"/monitor/{address}/{service}", payload=payload, retain=retain)
        )


@pytest.fixture
async def broker(hass, device, entry):
    broker = Broker()
    entry.add_to_hass(hass)
    device.refresh = AsyncMock(
        return_value=DeviceShadow(device_uuid="device", reported={SWITCH: {"power": "on"}})
    )
    with (
        patch.object(QuboClient, "get_all_devices", return_value=[device]),
        patch("aiomqtt.Client", return_value=broker),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await asyncio.wait_for(broker.ready.wait(), 3)
        yield broker
        if entry.state == ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)
        assert broker.closed.is_set()


async def test_setup_meter_control_unload(hass, broker, entry):
    broker.subscribe.assert_awaited_once_with("/monitor/unit/device/#")
    initial = broker.publish.await_args
    assert initial.args[0] == f"/control/unit/device/{REFRESH}"
    assert initial.kwargs == {"qos": 1, "retain": False}
    assert hass.states.is_state("switch.lamp", "unavailable")
    broker.emit(SWITCH, {"power": "off"}, retain=True)
    broker.emit(SWITCH, {"power": "off"}, address="unit/other")
    broker.emit(
        METER, {"current": "120", "voltage": "240", "power": "21.9", "consumption": "0.123"}
    )
    await asyncio.wait_for(broker.queue.join(), 3)
    assert hass.states.is_state("switch.lamp", "on")
    sensors = {s.attributes["device_class"]: s for s in hass.states.async_all("sensor")}
    assert {k: float(s.state) for k, s in sensors.items()} == {
        "current": 0.12,
        "power": 21.9,
        "voltage": 240,
        "energy": 0.123,
    }
    assert sensors["energy"].attributes["state_class"] == "total_increasing"

    async def publish(topic, payload, **kwargs):
        assert topic == f"/control/unit/device/{SWITCH}"
        assert kwargs == {"qos": 1, "retain": False}
        power = json.loads(payload)["command"]["devices"]["services"][SWITCH]["attributes"]["power"]
        assert not hass.states.is_state("switch.lamp", power)
        broker.emit(SWITCH, {"power": power})

    broker.publish.side_effect = publish
    for target in ("off", "on"):
        await hass.services.async_call(
            "switch", f"turn_{target}", {"entity_id": "switch.lamp"}, blocking=True
        )
        assert hass.states.is_state("switch.lamp", target)
    plug = entry.runtime_data.plugs["unit/device"]
    plug.expire(plug.last_seen + STALE_AFTER + 1)
    assert hass.states.is_state("switch.lamp", "unavailable")
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state == ConfigEntryState.NOT_LOADED


async def test_reconnect_and_refresh_token(hass, entry, broker):
    hub = entry.runtime_data
    hub.auth.set_tokens("rotated", "new", "user", 4102444800)
    broker.emit(SWITCH, {"power": "on"})
    await asyncio.wait_for(broker.queue.join(), 3)
    assert hass.states.is_state("switch.lamp", "on")
    broker.ready.clear()
    with patch("custom_components.qubo_smartplug.hub.asyncio.sleep", new_callable=AsyncMock):
        broker.queue.put_nowait(aiomqtt.MqttError("disconnected"))
        await asyncio.wait_for(broker.ready.wait(), 3)
    assert broker.connections == 2
    assert hass.states.is_state("switch.lamp", "unavailable")
    assert entry.data["tokens"]["refresh_token"] == "new"
    broker.emit(METER, {"power": "10"})
    await asyncio.wait_for(broker.queue.join(), 3)
    assert hass.states.is_state("switch.lamp", "on")


async def test_publish_failure_no_optimism(broker, entry):
    plug = entry.runtime_data.plugs["unit/device"]
    with pytest.raises(HomeAssistantError, match="unavailable"):
        await plug.set_power(False)
    plug.report({"on": True})
    broker.publish.side_effect = aiomqtt.MqttError("disconnected")
    with pytest.raises(HomeAssistantError, match="Could not send"):
        await plug.set_power(False)
    assert plug.data["on"] is True


async def test_command_timeout_needs_confirming_shadow(broker, entry, device):
    plug = entry.runtime_data.plugs["unit/device"]
    plug.report({"on": True})
    with patch.object(plug._reported, "wait", side_effect=TimeoutError):
        with pytest.raises(HomeAssistantError, match="did not confirm"):
            await plug.set_power(False)
        device.refresh.return_value = DeviceShadow(
            device_uuid="device", reported={SWITCH: {"power": "off"}}
        )
        await plug.set_power(False)
        assert plug.data["on"] is False


@pytest.mark.parametrize(
    ("error", "state"),
    [
        (QuboAuthError, ConfigEntryState.SETUP_ERROR),
        (QuboConnectionError, ConfigEntryState.SETUP_RETRY),
    ],
)
async def test_setup_failure(hass, entry, error, state):
    entry.add_to_hass(hass)
    with patch.object(QuboClient, "get_all_devices", side_effect=error):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state == state
    if error == QuboAuthError:
        assert (
            hass.config_entries.flow.async_progress_by_handler(entry.domain)[0]["context"]["source"]
            == "reauth"
        )


async def test_expire_old_readings_while_heartbeat_continues(broker, entry):
    plug = entry.runtime_data.plugs["unit/device"]
    plug.report({"power": 18.5, "on": True})
    plug.meter_times["power"] -= STALE_AFTER + 1
    plug.report({"online": True})
    plug.expire(plug.last_seen)
    assert plug.data == {"online": True, "on": True}
    plug.report({"online": False})
    assert plug.data == {"online": False}


async def test_repeated_partial_readings_expire_independently(broker, entry):
    plug = entry.runtime_data.plugs["unit/device"]
    with patch("custom_components.qubo_smartplug.hub.monotonic", return_value=100):
        plug.report({"power": 21.0, "voltage": 240.0, "on": True})
    for now in (150, 200, 250):
        with patch("custom_components.qubo_smartplug.hub.monotonic", return_value=now):
            plug.report({"voltage": 235.0})
            plug.expire(now)
    assert plug.data == {"voltage": 235.0, "on": True, "online": True}


async def test_renewal_outage_recovers_without_sms(hass, entry, broker):
    auth = entry.runtime_data.auth
    auth.set_tokens("expired", "refresh", "user", 1)
    broker.ready.clear()
    attempts = 0

    async def refresh():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise QuboConnectionError("temporary outage")
        return auth.set_tokens("new", "rotated", "user", 4102444800)

    with (
        patch.object(auth, "refresh_session", refresh),
        patch("custom_components.qubo_smartplug.hub.asyncio.sleep", new_callable=AsyncMock),
    ):
        broker.queue.put_nowait(aiomqtt.MqttError("disconnected"))
        await asyncio.wait_for(broker.ready.wait(), 1)
    assert entry.data["tokens"]["refresh_token"] == "rotated"
    assert not hass.config_entries.flow.async_progress_by_handler(entry.domain)
