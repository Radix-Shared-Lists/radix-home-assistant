"""The Radix integration (Plan 3, spec §6.2)."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import RadixClient
from .const import CONF_IMPORTS, CONF_TOKEN, CONF_URL
from .coordinator import RadixCoordinator
from .importer import RadixImporter

PLATFORMS = [Platform.TODO]


@dataclass
class RadixRuntime:
    client: RadixClient
    coordinator: RadixCoordinator
    importer: RadixImporter | None = None


type RadixConfigEntry = ConfigEntry[RadixRuntime]


async def async_setup_entry(hass: HomeAssistant, entry: RadixConfigEntry) -> bool:
    client = RadixClient(async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN])
    coordinator = RadixCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()  # 401 -> reauth, other failures -> retry later
    entry.runtime_data = RadixRuntime(client, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if imports := entry.options.get(CONF_IMPORTS):
        # After the platforms, so Radix's own entities are in the registry when the importer checks its sources.
        importer = entry.runtime_data.importer = RadixImporter(hass, entry, client, imports)
        entry.async_on_unload(importer.async_stop)  # before the start: it also runs when setup fails after the importer started
        await importer.async_start()
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: RadixConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: RadixConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
