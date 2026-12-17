"""Qubo sign-in using a phone number and a one-time SMS code."""

import re
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

import probatio as vol
from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from qubopy import QuboAuth, QuboAuthError, QuboError

from .account import credentials, discover
from .const import DOMAIN, SESSION_NAME


class QuboFlow(ConfigFlow, domain=DOMAIN):
    """Authenticate in memory. Never save a phone number or SMS code."""

    VERSION = 1
    auth: QuboAuth
    phone: str
    profiles: list[dict[str, Any]]

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_user()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            self.phone = re.sub(r"^\+91", "", user_input["phone"].replace(" ", ""))
            if not re.fullmatch("[0-9]{10}", self.phone):
                errors["phone"] = "invalid_phone"
            else:
                device_id = (
                    self._get_reauth_entry().data["device_id"]
                    if self.source == SOURCE_REAUTH
                    else uuid4().hex
                )
                self.auth = QuboAuth(
                    device_id=device_id, session=async_get_clientsession(self.hass)
                )
                try:
                    await self.auth.request_phone_otp(self.phone, device_attribute=SESSION_NAME)
                except QuboError, OSError, ValueError:
                    errors["base"] = "sms_failed"
                else:
                    return await self.async_step_otp()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required("phone"): TextSelector(TextSelectorConfig(type=TextSelectorType.TEL))}
            ),
            errors=errors,
        )

    async def async_step_otp(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            try:
                self.profiles = await self.auth.get_phone_otp_profiles(
                    self.phone, user_input["otp"].strip(), device_attribute=SESSION_NAME
                )
            except QuboAuthError:
                errors["base"] = "invalid_auth"
            except QuboError, OSError, ValueError:
                errors["base"] = "cannot_connect"
            else:
                if not self.profiles:
                    return self.async_abort(reason="no_profiles")
                if len(self.profiles) == 1:
                    return await self._finish(0)
                return await self.async_step_profile()
        return self.async_show_form(
            step_id="otp",
            data_schema=vol.Schema(
                {
                    vol.Required("otp"): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_profile(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return await self._finish(int(user_input["profile"]))
        choices = {
            str(i): p.get("email") or p.get("name") or f"Profile {i + 1}"
            for i, p in enumerate(self.profiles)
        }
        return self.async_show_form(
            step_id="profile", data_schema=vol.Schema({vol.Required("profile"): vol.In(choices)})
        )

    async def _finish(self, index: int) -> ConfigFlowResult:
        try:
            tokens = self.auth.select_profile(self.profiles, profile_index=index)
            await self.async_set_unique_id(tokens.user_uuid)
            if self.source == SOURCE_REAUTH:
                self._abort_if_unique_id_mismatch()
            else:
                self._abort_if_unique_id_configured()
            if not tokens.refresh_token:
                tokens = await self.auth.finalize_phone_login(
                    self.profiles[index], device_attribute=SESSION_NAME
                )
            if not tokens.refresh_token:
                return self.async_abort(reason="no_refresh")
            if not await discover(self.hass, self.auth):
                return self.async_abort(reason="no_plugs")
        except QuboAuthError:
            return self.async_abort(reason="invalid_auth")
        except QuboError, OSError, ValueError:
            return self.async_abort(reason="cannot_connect")

        data = credentials(self.auth)
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)
        return self.async_create_entry(title="Qubo Smart Plug", data=data)
