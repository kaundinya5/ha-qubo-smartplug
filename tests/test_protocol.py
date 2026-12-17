"""HSP10A wire format, with synthetic IDs."""

import json

import pytest

from custom_components.qubo_smartplug.protocol import (
    HEARTBEAT,
    METER,
    REFRESH,
    SWITCH,
    command,
    parse_report,
    readings,
)


def test_meter_report():
    payload = b'{"devices":{"deviceUUID":"device","services":{"plugMetering":{"events":{"stateChanged":{"voltage":"239.439835","current":"143.750595","power":"19.879038","consumption":"0.005161","duration":"12"}}}}}}'
    assert parse_report(payload, "device", METER) == pytest.approx(
        {"power": 19.879038, "voltage": 239.439835, "current": 0.143750595, "consumption": 0.005161}
    )
    assert not parse_report(payload, "different", METER)
    assert not parse_report(payload, "device", SWITCH)


def test_heartbeat():
    payload = (
        b'{"devices":{"srcDeviceId":"HSP_abc","msgSequenceId":0001,"operationState":"offline"}}'
    )
    assert parse_report(payload, "device", HEARTBEAT) == {"online": False}
    assert not parse_report(payload.replace(b"HSP_", b"HPH_"), "device", HEARTBEAT)


@pytest.mark.parametrize(
    "bad",
    [
        b"no",
        b"[]",
        b'{"devices":1}',
        b'{"devices":{"services":{"lcSwitchControl":{"events":false}}}}',
    ],
)
def test_unknown_is_not_off(bad):
    assert parse_report(bad, "device", SWITCH) == {}
    assert readings(SWITCH, {"power": "broken"}) == {}


def test_partial_meter():
    assert readings(
        METER, {"voltage": "nan", "power": "0", "consumption": True, "current": "-99"}
    ) == {"power": 0}
    assert readings(METER, {"voltage": "inf", "power": []}) == {}


def test_commands():
    relay = json.loads(command("device", SWITCH, entity="entity", power="on"))
    assert relay == {
        "command": {
            "devices": {
                "deviceUUID": "device",
                "entityUUID": "entity",
                "services": {"lcSwitchControl": {"attributes": {"power": "on"}, "instanceId": 0}},
            }
        }
    }
    refresh = json.loads(command("device", REFRESH, user="user"))["command"]["devices"]
    assert refresh == {
        "deviceUUID": "device",
        "handleName": "user",
        "services": {"meteringRefresh": {"attributes": {"duration": "60"}, "instanceId": 0}},
    }
