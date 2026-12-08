"""Spec §6.2 import option: move new items from any todo entity into a Radix list (decision D9)."""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any

from homeassistant.components.todo import DOMAIN as TODO, TodoItemStatus
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store

from .api import RadixApiError, RadixAuthError, RadixClient, RadixError
from .const import DOMAIN, IMPORT_INTERVAL, MAX_BATCH, SOURCE_HA_IMPORT
from .text import truncate_utf16

_LOGGER = logging.getLogger(__name__)

# Namespace of the client ids sent with imported items. Never change it: a new namespace turns every replay into an add.
_ID_NAMESPACE = uuid.UUID("5f0c2a54-93b9-4a52-9c0e-6d8b1f7e2a10")
_INVALID_TEXT = "item-text-invalid"
_ID_CONFLICT = "item-id-conflict"
# A list set to clear checked items removed this item after it was added and checked: it must never come back.
_CLEARED = "item-cleared"
# Uids kept per source whose removal from the source was confirmed, each with the generation its item was added under.
MAX_REMOVED = 2000


class _ImportStore(Store[dict[str, Any]]):
    """Version 1 held `{source: [uid, ...]}` (the pending uids). Version 2 holds `{"pending": {source: {uid: generation}},
    "removed": {source: {uid: generation}}}`; a version 1 uid loads as generation 0."""

    async def _async_migrate_func(self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]) -> dict[str, Any]:
        if old_major_version == 1:
            return {"pending": {source: {uid: 0 for uid in uids} for source, uids in old_data.items()}, "removed": {}}
        raise NotImplementedError


class RadixImporter:
    """Item text is data: nothing in this module logs it, and error messages are reduced to a code or a type."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: RadixClient, imports: list[dict[str, str]]) -> None:
        self._hass = hass
        self._entry = entry
        self._client = client
        self._lists = {i["source"]: i["list_id"] for i in imports}
        self._locks = {source: asyncio.Lock() for source in self._lists}
        # Uids already added to Radix whose removal from the source has not been confirmed, each with the generation it was
        # added under. Persisted, so a restart between the add and the removal does not add them twice.
        self._store = _ImportStore(hass, 2, f"{DOMAIN}.import.{entry.entry_id}")
        self._pending: dict[str, dict[str, int]] = {}
        # Uids whose removal was confirmed, oldest first, with the generation they were added under. A source that hands the
        # uid out again for a new item gets the next generation, so Radix does not answer the new item as a replay.
        self._removed: dict[str, dict[str, int]] = {}
        self._unsubs: list = []

    async def async_start(self) -> None:
        self._drop_own_entities()
        stored = await self._store.async_load() or {}
        self._pending = stored.get("pending", {})
        self._removed = stored.get("removed", {})
        if not self._lists:
            return
        self._unsubs.append(async_track_state_change_event(self._hass, list(self._lists), self._on_change))
        self._unsubs.append(async_track_time_interval(self._hass, self._on_tick, IMPORT_INTERVAL))
        self._entry.async_create_background_task(self._hass, self._run_all(), "radix import start")

    def _drop_own_entities(self) -> None:
        """Options edited by hand can name one of Radix's own to-do entities; importing it would loop its items."""
        registry = er.async_get(self._hass)
        for source in list(self._lists):
            reg = registry.async_get(source)
            if reg is not None and (reg.config_entry_id == self._entry.entry_id or reg.platform == DOMAIN):
                _LOGGER.warning("Not importing from %s: it is one of Radix's own to-do lists", source)
                del self._lists[source]
                del self._locks[source]

    @callback
    def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    @callback
    def _on_change(self, event: Event[EventStateChangedData]) -> None:
        source = event.data["entity_id"]
        self._entry.async_create_background_task(self._hass, self.async_run(source), f"radix import {source}")

    @callback
    def _on_tick(self, _now: datetime) -> None:
        # An entry task, so unloading the entry (a reauth reload, say) cancels a tick still holding the old token.
        self._entry.async_create_background_task(self._hass, self._run_all(), "radix import tick")

    async def _run_all(self) -> None:
        for source in self._lists:
            await self.async_run(source)

    async def async_run(self, source: str) -> None:
        if source not in self._lists:
            return
        async with self._locks[source]:
            try:
                await self._run(source, self._lists[source])
            except RadixAuthError:
                _LOGGER.warning("Radix refused the token; import from %s waits for a new one", source)
                self._entry.async_start_reauth(self._hass)
            except RadixApiError as err:
                _LOGGER.warning("Radix refused an import from %s: %s", source, err.code or err.status)
            except RadixError:
                _LOGGER.debug("Import from %s will retry: Radix could not be reached", source)
            except HomeAssistantError:
                _LOGGER.debug("Import from %s will retry: the source to-do list refused a call", source)

    async def _run(self, source: str, list_id: str) -> None:
        state = self._hass.states.get(source)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        response = await self._hass.services.async_call(
            TODO, "get_items", {"status": [TodoItemStatus.NEEDS_ACTION]}, target={"entity_id": source},
            blocking=True, return_response=True)
        items = response[source]["items"]
        pending = self._pending.setdefault(source, {})
        removed = self._removed.setdefault(source, {})

        fresh = [i for i in items if i["uid"] not in pending and (i.get("summary") or "").strip()]
        for start in range(0, len(fresh), MAX_BATCH):
            batch = fresh[start:start + MAX_BATCH]
            # A uid seen again after its removal was confirmed is a new item: the next generation gives it a new id.
            gens = [removed[i["uid"]] + 1 if i["uid"] in removed else 0 for i in batch]
            await self._add_batch(source, list_id, batch, gens)
            for i, gen in zip(batch, gens):
                pending[i["uid"]] = gen
                removed.pop(i["uid"], None)
            await self._save()

        live = {i["uid"] for i in items}
        for uid in sorted(pending.keys() & live):
            await self._remove(source, uid)
            removed[uid] = pending.pop(uid)
            while len(removed) > MAX_REMOVED:
                del removed[next(iter(removed))]
            await self._save()
        gone = pending.keys() - live
        if gone:  # removed or completed at the source by someone else: nothing left to remove
            for uid in gone:
                del pending[uid]
            await self._save()

    def _item_id(self, source: str, uid: str, gen: int) -> str:
        """The same id for the same source item on every run: if a POST commits and its reply is lost, the repeat is a replay.
        Generation 0 keeps the format used before generations existed, so a retry begun before an upgrade is still a replay."""
        key = f"{self._entry.entry_id}:{source}:{uid}" + (f":{gen}" if gen else "")
        return str(uuid.uuid5(_ID_NAMESPACE, key))

    @staticmethod
    def _text(item: dict) -> str:
        """The summary, with the description in brackets: removing the item from the source would otherwise lose it, and
        Radix's cleanup reads quantities out of the text."""
        text = item["summary"].strip()
        if description := (item.get("description") or "").strip():
            text = f"{text} ({description})"
        return truncate_utf16(text)

    async def _add(self, source: str, list_id: str, batch: list[dict], gens: list[int]) -> None:
        await self._client.add_items(
            list_id, [self._text(i) for i in batch], SOURCE_HA_IMPORT,
            [self._item_id(source, i["uid"], gen) for i, gen in zip(batch, gens)])

    async def _add_single(self, source: str, list_id: str, one: dict, gen: int) -> None:
        """A refusal of one item counts as done (it is removed from the source); only its uid is logged, never its text."""
        try:
            await self._add(source, list_id, [one], [gen])
        except RadixApiError as err:
            if err.code == _INVALID_TEXT:
                _LOGGER.warning("Radix refused the text of item %s from %s; it is dropped from the source", one["uid"], source)
            elif err.status == 409 and err.code == _ID_CONFLICT:
                # The id is ours alone (uuid5 of this entry, source, uid and generation), so Radix already holds this item.
                _LOGGER.warning("Radix already holds item %s from %s under its id; it is removed from the source", one["uid"], source)
            elif err.status == 409 and err.code == _CLEARED:
                _LOGGER.info("Radix already got and cleared item %s from %s; it is removed from the source", one["uid"], source)
            else:
                raise

    async def _add_batch(self, source: str, list_id: str, batch: list[dict], gens: list[int]) -> None:
        """Add the batch. Radix checks the whole batch before it stores any of it, so one bad text or one taken id refuses
        all of it: then go item by item, so the others still arrive."""
        if len(batch) == 1:
            await self._add_single(source, list_id, batch[0], gens[0])
            return
        try:
            await self._add(source, list_id, batch, gens)
            return
        except RadixApiError as err:
            if err.code not in (_INVALID_TEXT, _ID_CONFLICT, _CLEARED):
                raise
        for one, gen in zip(batch, gens):
            await self._add_single(source, list_id, one, gen)

    async def _remove(self, source: str, uid: str) -> None:
        await self._hass.services.async_call(TODO, "remove_item", {"item": [uid]}, target={"entity_id": source}, blocking=True)

    async def _save(self) -> None:
        await self._store.async_save({"pending": self._pending, "removed": self._removed})
