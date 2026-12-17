"""Exercise the HA flow with mocked Qubo network calls."""

from unittest.mock import patch

import pytest
from homeassistant.data_entry_flow import FlowResultType
from qubopy import QuboAuth, QuboAuthError, QuboClient

from custom_components.qubo_smartplug.const import DOMAIN

PROFILE = {"uuid": "user", "token": "short"}


async def start(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["step_id"] == "user"
    flow = result["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow, {"phone": "123"})
    assert result["errors"] == {"phone": "invalid_phone"}
    with patch.object(QuboAuth, "request_phone_otp") as request:
        result = await hass.config_entries.flow.async_configure(flow, {"phone": "+91 9876543210"})
        request.assert_awaited_once()
    assert result["step_id"] == "otp"
    return flow


async def test_sign_in(hass, device):
    flow = await start(hass)
    with patch.object(QuboAuth, "get_phone_otp_profiles", side_effect=QuboAuthError()):
        result = await hass.config_entries.flow.async_configure(flow, {"otp": "wrong"})
    assert result["errors"] == {"base": "invalid_auth"}
    with patch.object(
        QuboAuth,
        "get_phone_otp_profiles",
        return_value=[{"uuid": "other", "token": "other"}, PROFILE],
    ):
        result = await hass.config_entries.flow.async_configure(flow, {"otp": "123456"})
    assert result["step_id"] == "profile"

    async def finalize(auth, profile, **kwargs):
        assert profile == PROFILE
        return auth.set_tokens("access", "refresh", "user")

    with (
        patch.object(QuboAuth, "finalize_phone_login", finalize),
        patch.object(QuboClient, "get_all_devices", return_value=[device]),
        patch("custom_components.qubo_smartplug.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_configure(flow, {"profile": "1"})
        await hass.async_block_till_done()
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "user"
    assert set(result["data"]) == {"device_id", "tokens"}
    assert result["data"]["tokens"]["refresh_token"] == "refresh"
    assert "9876543210" not in str(result["data"]) and "123456" not in str(result["data"])


@pytest.mark.parametrize("duplicate", [True, False])
async def test_abort(hass, entry, duplicate):
    if duplicate:
        entry.add_to_hass(hass)
    flow = await start(hass)
    with (
        patch.object(
            QuboAuth, "get_phone_otp_profiles", return_value=[dict(PROFILE, refreshToken="refresh")]
        ),
        patch.object(QuboClient, "get_all_devices", return_value=[object()]),
    ):
        result = await hass.config_entries.flow.async_configure(flow, {"otp": "123456"})
    assert result["reason"] == ("already_configured" if duplicate else "no_plugs")


async def test_reauth_different_account(hass, entry):
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    with patch.object(QuboAuth, "request_phone_otp"):
        await hass.config_entries.flow.async_configure(result["flow_id"], {"phone": "9876543210"})
    with patch.object(
        QuboAuth, "get_phone_otp_profiles", return_value=[{"uuid": "different", "token": "access"}]
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"otp": "123456"}
        )
    assert result["reason"] == "unique_id_mismatch"
    assert entry.unique_id == "user"
