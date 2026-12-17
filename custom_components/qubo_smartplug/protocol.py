"""Qubo HSP service attributes, shared between cloud shadows and MQTT."""

from __future__ import annotations

import json
import math
import re
from typing import Any

SWITCH = "lcSwitchControl"
METER = "plugMetering"
REFRESH = "meteringRefresh"
HEARTBEAT = "heartbeat"
METER_INTERVAL = 60

type Readings = dict[str, float | bool]


def command(device_id: str, service: str, **fields: str) -> str:
    """Build a non-retained attribute write using the plug's wire format."""
    if service == REFRESH:
        identity = {"handleName": fields["user"]}
        attributes = {"duration": str(METER_INTERVAL)}
    elif service == SWITCH and fields["power"] in ("on", "off"):
        identity = {"entityUUID": fields["entity"]}
        attributes = {"power": fields["power"]}
    else:
        raise ValueError("Unsupported plug command")
    return json.dumps(
        {
            "command": {
                "devices": {
                    "deviceUUID": device_id,
                    **identity,
                    "services": {service: {"attributes": attributes, "instanceId": 0}},
                }
            }
        }
    )


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def readings(service: str, values: Any) -> Readings:
    """Never interpret missing or malformed measurements as zero or off."""
    values = _mapping(values)
    if service == SWITCH:
        power = str(values.get("power")).lower()
        return {"on": power == "on"} if power in ("on", "off") else {}
    result: Readings = {}
    if service == METER:
        for key in ("voltage", "current", "power", "consumption"):
            raw = values.get(key)
            if raw is None or isinstance(raw, bool):
                continue
            try:
                number = float(raw)
            except ValueError, TypeError, OverflowError:
                continue
            if math.isfinite(number) and number >= 0:
                result[key] = number / 1000 if key == "current" else number
    return result


def parse_report(payload: bytes, device_id: str, service: str) -> Readings:
    """Parse one report for a previously matched unit and device topic."""
    try:
        # Some firmware emits an invalid JSON number such as 0001.
        data = json.loads(
            re.sub(rb'("(?:msgSequenceId|timestamp)"\s*:\s*)0+(?=\d)', rb"\1", payload)
        )
    except ValueError, RecursionError:
        return {}
    device = _mapping(_mapping(data).get("devices"))
    if device.get("deviceUUID", device_id) != device_id:
        return {}
    if service == HEARTBEAT:
        source = str(device.get("srcDeviceId", ""))
        state = device.get("operationState")
        if source.startswith("HSP_") and state in ("online", "offline"):
            return {"online": state == "online"}
        return {}
    entry = _mapping(_mapping(device.get("services")).get(service))
    changed = _mapping(_mapping(entry.get("events")).get("stateChanged"))
    return readings(service, changed or entry.get("attributes"))
