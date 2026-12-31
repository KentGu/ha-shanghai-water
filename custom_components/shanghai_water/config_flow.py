import hashlib
import re

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import BillError, Client
from .coordinator import DOMAIN


class WaterFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return Options()

    async def validate_account(self, account):
        try:
            await Client(async_get_clientsession(self.hass), account).fetch()
        except BillError as exc:
            return {"base": exc.reason}
        return {}

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            account = user_input["account"].strip()
            if not re.fullmatch("[0-9]{1,32}", account):
                errors["account"] = "invalid_account"
            elif not user_input.get("confirmed"):
                errors["base"] = "ownership"
            else:
                uid = hashlib.sha256(account.encode()).hexdigest()
                await self.async_set_unique_id(uid)
                self._abort_if_unique_id_configured()
                errors = await self.validate_account(account)
                if not errors:
                    return self.async_create_entry(
                        title=f"上海水务 {uid[:6]}", data={"account": account}
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required("account"): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                    vol.Required("confirmed", default=False): bool,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            entry = self._get_reauth_entry()
            errors = await self.validate_account(entry.data["account"])
            if not errors:
                return self.async_update_reload_and_abort(entry)
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=vol.Schema({}), errors=errors
        )


class Options(config_entries.OptionsFlowWithReload):
    async def async_step_init(self, user_input=None):
        schema = vol.Schema(
            {
                vol.Required(
                    "hours", default=self.config_entry.options.get("hours", 24)
                ): vol.All(vol.Coerce(int), vol.Range(min=24, max=168))
            }
        )
        if user_input is not None:
            return self.async_create_entry(data=schema(user_input))
        return self.async_show_form(step_id="init", data_schema=schema)
