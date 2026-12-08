"""One todo entity per Radix list (spec §6.2, V1 §7.2): create, rename, check, delete. Description and due are read-only."""
from __future__ import annotations

from typing import Any

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import RadixApiError, RadixAuthError, RadixError
from . import fields
from .const import DOMAIN, MAX_TEXT, SOURCE_HA
from .text import truncate_utf16
from .coordinator import RadixCoordinator


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator: RadixCoordinator = entry.runtime_data.coordinator
    known: set[str] = set()

    @callback
    def sync_lists() -> None:
        registry = er.async_get(hass)
        for list_id in known - set(coordinator.data):
            # Deleted or unshared: drop the entity and its registry entry, or it lingers as `unavailable` for good.
            if entity_id := registry.async_get_entity_id(Platform.TODO, DOMAIN, f"{entry.unique_id}_{list_id}"):
                registry.async_remove(entity_id)
            known.discard(list_id)
        new = [RadixTodoList(coordinator, entry.unique_id, list_id) for list_id in coordinator.data if list_id not in known]
        known.update(e.list_id for e in new)
        if new:
            async_add_entities(new)

    sync_lists()
    entry.async_on_unload(coordinator.async_add_listener(sync_lists))


class RadixTodoList(CoordinatorEntity[RadixCoordinator], TodoListEntity):
    """No device: the friendly name is the list's own name, which is what Assist matches ("add milk to grocery")."""

    _attr_has_entity_name = True
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM | TodoListEntityFeature.SET_DESCRIPTION_ON_ITEM
    )

    def __init__(self, coordinator: RadixCoordinator, user_id: str | None, list_id: str) -> None:
        super().__init__(coordinator)
        self.list_id = list_id
        self._attr_unique_id = f"{user_id}_{list_id}"

    @property
    def _detail(self) -> dict[str, Any] | None:
        return self.coordinator.data.get(self.list_id) if self.coordinator.data else None

    @property
    def supported_features(self) -> TodoListEntityFeature:
        """list-share-links §3.2: a list shared read-only offers no edits (`access` is own, write or read)."""
        if (detail := self._detail) is not None and detail.get("access") == "read":
            return TodoListEntityFeature(0)
        return self._attr_supported_features

    @property
    def name(self) -> str | None:
        return self._detail["name"] if self._detail else None

    @property
    def available(self) -> bool:
        return super().available and self._detail is not None

    @property
    def todo_items(self) -> list[TodoItem] | None:
        if (detail := self._detail) is None:
            return None
        kind, people = detail["kind"], detail.get("people", [])
        return [
            TodoItem(uid=i["id"], summary=i["name"], description=fields.description(kind, i, people), due=fields.due(kind, i),
                     status=TodoItemStatus.COMPLETED if i["checked"] else TodoItemStatus.NEEDS_ACTION)
            for i in detail["items"]
        ]

    async def _call(self, awaitable):
        try:
            return await awaitable
        except RadixAuthError as err:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError("Radix refused the token") from err
        except RadixApiError as err:
            if err.status == 403 and err.code == "list-share-read-only":
                raise HomeAssistantError("You can only view this Radix list") from err
            raise HomeAssistantError(f"Radix: {err}") from err
        except RadixError as err:
            raise HomeAssistantError(f"Radix: {err}") from err

    async def _delete_if_present(self, uid: str) -> None:
        try:
            await self.coordinator.client.delete_item(uid)
        except RadixApiError as err:
            if err.status != 404:  # 404: already gone from Radix, which is what was asked for
                raise

    async def _update_if_present(self, uid: str, changes: dict[str, Any]) -> None:
        try:
            await self.coordinator.client.update_item(uid, **changes)
        except RadixApiError as err:
            # 404: the item is gone, e.g. a list that clears checked items already removed it. Checking it is then done;
            # any other change to it has nothing left to land on. The refresh after this drops it from HA.
            if err.status != 404:
                raise

    # Each write refreshes afterwards even when it fails partway (spec §6.2): HA must show what Radix now holds.
    async def async_create_todo_item(self, item: TodoItem) -> None:
        try:
            text = truncate_utf16((item.summary or "").strip(), MAX_TEXT)
            await self._call(self.coordinator.client.add_items(self.list_id, [text], SOURCE_HA))
        finally:
            await self.coordinator.async_request_refresh()

    async def async_update_todo_item(self, item: TodoItem) -> None:
        try:
            current = next((i for i in (self._detail or {}).get("items", []) if i["id"] == item.uid), None)
            changes: dict[str, Any] = {}
            # Spec §7.2: description and due are read-only in HA; only the name and the checked state are written back.
            if item.summary is not None and (current is None or item.summary != current["name"]):
                changes["name"] = truncate_utf16(item.summary.strip(), MAX_TEXT)
            if item.status is not None and (current is None or (item.status == TodoItemStatus.COMPLETED) != current["checked"]):
                changes["checked"] = item.status == TodoItemStatus.COMPLETED
            if changes:
                await self._call(self._update_if_present(item.uid, changes))
        finally:
            await self.coordinator.async_request_refresh()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        try:
            for uid in uids:
                await self._call(self._delete_if_present(uid))
        finally:
            await self.coordinator.async_request_refresh()
