"""Config flow: the Radix address and a personal token with the lists:rw scope (spec §6.2)."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import RadixAuthError, RadixClient, RadixError
from .const import CONF_IMPORTS, CONF_TOKEN, CONF_URL, DEFAULT_URL, DOMAIN

_TOKEN = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


def is_secure_url(url: str) -> bool:
    """https anywhere; http only to this machine, so a token never crosses a network in cleartext."""
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return True
    return parts.scheme == "http" and (parts.hostname or "") in _LOOPBACK


class RadixConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> "RadixOptionsFlow":
        return RadixOptionsFlow()

    async def _who(self, url: str, token: str, errors: dict[str, str]) -> dict[str, Any] | None:
        try:
            client = RadixClient(async_get_clientsession(self.hass), url, token)
            me = await client.me()
            # /api/me accepts any personal token; /api/lists needs lists:rw, so a token without it is refused here.
            await client.lists()
            return me
        except RadixAuthError:
            errors["base"] = "invalid_auth"
        except RadixError:
            errors["base"] = "cannot_connect"
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = user_input[CONF_URL].strip().rstrip("/")
            token = user_input[CONF_TOKEN].strip()
            if not is_secure_url(url):
                errors["base"] = "insecure_url"
            elif (me := await self._who(url, token, errors)) is not None:
                await self.async_set_unique_id(me["userId"])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=f"Radix ({me['displayName']})", data={CONF_URL: url, CONF_TOKEN: token})
        schema = vol.Schema({vol.Required(CONF_URL, default=DEFAULT_URL): str, vol.Required(CONF_TOKEN): _TOKEN})
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            if (me := await self._who(entry.data[CONF_URL], token, errors)) is not None:
                await self.async_set_unique_id(me["userId"])
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(entry, data_updates={CONF_TOKEN: token})
        return self.async_show_form(step_id="reauth_confirm", data_schema=vol.Schema({vol.Required(CONF_TOKEN): _TOKEN}), errors=errors)


class RadixOptionsFlow(OptionsFlow):
    """Import pairs: a source todo entity and the Radix list its new items move into (spec §6.2)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="init", menu_options=["add_import", "remove_import"])

    async def async_step_add_import(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        runtime = self.config_entry.runtime_data
        try:
            account = await runtime.client.account()
        except RadixError:
            return self.async_abort(reason="cannot_connect")
        if not account["entitlements"]["allowListImport"]:
            return self.async_abort(reason="import_not_entitled")

        own = [e.entity_id for e in er.async_entries_for_config_entry(er.async_get(self.hass), self.config_entry.entry_id)]
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input["source"] in own:
                errors["source"] = "own_entity"
            else:
                imports = [i for i in self.config_entry.options.get(CONF_IMPORTS, []) if i["source"] != user_input["source"]]
                imports.append({"source": user_input["source"], "list_id": user_input["list_id"]})
                return self.async_create_entry(data={**self.config_entry.options, CONF_IMPORTS: imports})

        lists = runtime.coordinator.data or {}
        schema = vol.Schema({
            vol.Required("source"): EntitySelector(EntitySelectorConfig(domain="todo", exclude_entities=own)),
            vol.Required("list_id"): SelectSelector(SelectSelectorConfig(
                options=[SelectOptionDict(value=list_id, label=d["name"]) for list_id, d in lists.items()])),
        })
        return self.async_show_form(step_id="add_import", data_schema=schema, errors=errors)

    async def async_step_remove_import(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        imports = self.config_entry.options.get(CONF_IMPORTS, [])
        if not imports:
            return self.async_abort(reason="no_imports")
        if user_input is not None:
            keep = [i for i in imports if i["source"] not in user_input["sources"]]
            return self.async_create_entry(data={**self.config_entry.options, CONF_IMPORTS: keep})
        schema = vol.Schema({vol.Required("sources"): cv.multi_select({i["source"]: i["source"] for i in imports})})
        return self.async_show_form(step_id="remove_import", data_schema=schema)
