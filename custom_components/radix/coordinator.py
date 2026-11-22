"""Polls Radix every 30 s (spec §6.2): the caller's lists and each list's items."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import RadixApiError, RadixAuthError, RadixClient, RadixError
from .const import DOMAIN, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)


class RadixCoordinator(DataUpdateCoordinator[dict[str, dict[str, Any]]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: RadixClient) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=SCAN_INTERVAL)
        self.client = client

    async def _async_update_data(self) -> dict[str, dict[str, Any]]:
        try:
            summaries = await self.client.lists()
            results = await asyncio.gather(*(self.client.list_detail(s["id"]) for s in summaries), return_exceptions=True)
            details = {}
            for result in results:
                if isinstance(result, RadixApiError) and result.status == 404:
                    continue  # deleted or unshared between the two calls
                if isinstance(result, BaseException):
                    raise result
                details[result["id"]] = result
            return details
        except RadixAuthError as err:
            raise ConfigEntryAuthFailed from err
        except RadixError as err:
            raise UpdateFailed(str(err)) from err
