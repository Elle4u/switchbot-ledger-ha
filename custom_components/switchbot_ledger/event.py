"""Lock operation events, sourced from the lock's on-device log."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RuntimeData, SwitchbotLedgerConfigEntry
from .const import EVENT_LOCK, EVENT_UNLOCK
from .lock_log import LockLogEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwitchbotLedgerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the operation event entity for this lock."""
    async_add_entities([LockOperationEvent(entry.runtime_data)])


class LockOperationEvent(EventEntity):
    """Fires whenever the lock records a completed lock or unlock."""

    _attr_has_entity_name = True
    _attr_name = "Operation"
    _attr_event_types = [EVENT_LOCK, EVENT_UNLOCK]

    def __init__(self, data: RuntimeData) -> None:
        """Initialise the entity for one lock."""
        self._watcher = data.watcher
        self._attr_unique_id = f"{data.watcher.address}-operation"
        self._attr_device_info = data.device_info

    async def async_added_to_hass(self) -> None:
        """Subscribe to the watcher."""
        await super().async_added_to_hass()
        self.async_on_remove(self._watcher.add_listener(self._async_handle))

    @callback
    def _async_handle(self, entry: LockLogEntry) -> None:
        """Publish one operation."""
        if entry.action not in self._attr_event_types:
            return
        self._trigger_event(entry.action, entry.as_event_data())
        self.async_write_ha_state()
