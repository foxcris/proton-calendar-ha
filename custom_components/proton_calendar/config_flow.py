"""Config-Flow für proton_calendar.

Verbindet sich mit dem proton-calendar-Add-on (REST-API auf dem HA-Host) und
legt eine Config-Entry mit Add-on-URL + API-Token an.
"""

from __future__ import annotations

import httpx
import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.core import HomeAssistant

from .const import CONF_ADDON_URL, CONF_API_TOKEN, DEFAULT_ADDON_URL, DOMAIN

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ADDON_URL, default=DEFAULT_ADDON_URL): str,
        vol.Required(CONF_API_TOKEN): str,
    }
)


async def _check_connection(hass: HomeAssistant, url: str, token: str) -> str | None:
    """Health-Check gegen das Add-on. None = ok, sonst Fehlermeldung."""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"{url.rstrip('/')}/api/health",
                headers={"Authorization": f"Bearer {token}"},
            )
        if resp.status_code == 401:
            return "invalid_auth"
        if resp.status_code != 200:
            return "cannot_connect"
        data = resp.json()
        if not data.get("ok") or not data.get("logged_in"):
            return "addon_not_ready"
        return None
    except httpx.HTTPError:
        return "cannot_connect"


class ProtonCalendarConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config-Flow: Add-on-URL + API-Token."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = user_input[CONF_ADDON_URL].rstrip("/")
            token = user_input[CONF_API_TOKEN]
            error = await _check_connection(self.hass, url, token)
            if error is None:
                await self.async_set_unique_id(url)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Proton Calendar",
                    data={CONF_ADDON_URL: url, CONF_API_TOKEN: token},
                )
            errors["base"] = error

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_SCHEMA, errors=errors
        )
