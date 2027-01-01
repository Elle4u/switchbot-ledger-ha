"""Extended SwitchBot support: lock operation events and keypad battery.

This integration sits alongside the core ``switchbot`` integration rather than
replacing it. It adds two things core does not expose: the source of every lock
operation (read from the lock's own event log) and the battery level of a
SwitchBot keypad. One config entry per lock.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.event import async_track_time_change

from .clock import LockClock
from .const import CONF_KEYPAD_ADDRESS, CONF_LOCK_ENTRY_ID, DOMAIN, LOGGER
from .watcher import LockLogWatcher

PLATFORMS = [Platform.BUTTON, Platform.EVENT, Platform.SENSOR]

type SwitchbotLedgerConfigEntry = ConfigEntry[RuntimeData]


@dataclass
class RuntimeData:
    """Everything the platforms need."""

    watcher: LockLogWatcher
    clock: LockClock | None
    keypad_address: str | None
    device_info: DeviceInfo


def _device_info(
    hass: HomeAssistant, lock_entry: ConfigEntry, address: str
) -> DeviceInfo:
    """Describe this integration's own device for one lock.

    Everything this integration provides — the operation event, the
    last-operation sensors and the keypad battery — lives on a device we own,
    identified by the lock's Bluetooth address. Nothing is attached to the
    device the core switchbot integration created, so a change on that side
    cannot disturb these entities.

    The core device is read once, only to borrow its name, so the device reads
    as the lock it describes rather than as a factory model number.
    """
    name = lock_entry.title
    connection = (dr.CONNECTION_BLUETOOTH, address)
    for device in dr.async_entries_for_config_entry(
        dr.async_get(hass), lock_entry.entry_id
    ):
        if connection in device.connections:
            name = device.name_by_user or device.name or name
            break
    else:
        LOGGER.debug("No switchbot device found for %s; naming from the entry", address)

    return DeviceInfo(
        identifiers={(DOMAIN, address)},
        name=name,
        manufacturer="SwitchBot",
        model=lock_entry.data.get("sensor_type", "lock").replace("_", " ").title(),
    )


async def async_setup_entry(hass: HomeAssistant, entry: SwitchbotLedgerConfigEntry) -> bool:
    """Set up one lock from a config entry."""
    lock_entry = hass.config_entries.async_get_entry(entry.data[CONF_LOCK_ENTRY_ID])
    if lock_entry is None:
        raise ConfigEntryNotReady(
            "The SwitchBot lock this entry extends no longer exists"
        )
    # We borrow the core integration's live device object, so wait for it.
    if lock_entry.state is not ConfigEntryState.LOADED:
        raise ConfigEntryNotReady("Waiting for the switchbot integration to load")

    watcher = LockLogWatcher(hass, lock_entry)
    await watcher.async_start()
    entry.async_on_unload(watcher.async_stop)

    LOGGER.debug("Watching %s", watcher.title)
    clock = None
    if lock_entry.data.get("sensor_type") == "lock_ultra_max":
        clock = LockClock(watcher)

        @callback
        def start_clock_sync(now: datetime) -> None:
            """Bind the whole retry cycle to this entry's lifetime."""
            entry.async_create_background_task(
                hass, clock.async_daily(now), "switchbot_ledger_clock_sync"
            )

        entry.async_on_unload(
            async_track_time_change(
                hass, start_clock_sync, hour=12, minute=15, second=0
            )
        )
    entry.runtime_data = RuntimeData(
        clock=clock,
        watcher=watcher,
        # The keypad can be chosen or changed after setup, via the options flow.
        keypad_address=entry.options.get(
            CONF_KEYPAD_ADDRESS, entry.data.get(CONF_KEYPAD_ADDRESS)
        ),
        device_info=_device_info(hass, lock_entry, watcher.address),
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SwitchbotLedgerConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
