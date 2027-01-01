"""Manual clock synchronisation for the Ultra Max."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import RuntimeData, SwitchbotLedgerConfigEntry

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwitchbotLedgerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Expose the button only for supported locks."""
    if entry.runtime_data.clock is not None:
        async_add_entities([ClockButton(entry.runtime_data)])


class ClockButton(ButtonEntity):
    """Send the current UTC time on demand."""

    _attr_has_entity_name = True
    _attr_translation_key = "sync_clock"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:clock-sync-outline"

    def __init__(self, data: RuntimeData) -> None:
        self._attr_device_info = data.device_info
        self._attr_unique_id = f"{data.watcher.address}_sync_clock"
        assert data.clock is not None
        self._clock = data.clock

    async def async_press(self) -> None:
        """Report a failed write to the caller."""
        if not await self._clock.async_sync():
            raise HomeAssistantError("Lock clock sync failed. Check the log.")
