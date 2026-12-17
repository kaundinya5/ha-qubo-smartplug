"""Home Assistant fixtures with no external network."""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from qubopy import DeviceModelInfo, QuboPlug

from custom_components.qubo_smartplug.const import DOMAIN


@pytest.fixture(autouse=True)
def load_integration(enable_custom_integrations):
    """Let HA discover the local integration."""


@pytest.fixture
def entry():
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id="user",
        data={
            "device_id": "client",
            "tokens": {
                "user_uuid": "user",
                "access_token": "access",
                "refresh_token": "refresh",
                "expires_at": 4102444800.0,
            },
        },
    )


@pytest.fixture
def device():
    return QuboPlug(
        DeviceModelInfo(
            uuid="device", name="Lamp", model="HSP10A", unit_uuid="unit", entity_uuid="entity"
        ),
        None,
    )
