"""Watch a SwitchBot lock and turn new log records into callbacks."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import LOGGER, SWITCHBOT_MFR_ID
from .lock_log import LockLogEntry, async_read_log, collapse

# The lock bumps this advertisement byte on every event it records, including
# ones that leave the lock state unchanged (locking an already-locked door).
# Watching it catches operations a state-change trigger would miss.
SEQUENCE_BYTE = 6


class LockLogWatcher:
    """Read new log records from one lock whenever it reports activity."""

    def __init__(self, hass: HomeAssistant, switchbot_entry: ConfigEntry) -> None:
        """Initialise the watcher for the lock behind a core switchbot entry."""
        self.hass = hass
        self.entry = switchbot_entry
        self.address: str = switchbot_entry.data["address"]
        self.title: str = switchbot_entry.title
        self._listeners: list[Callable[[LockLogEntry], None]] = []
        self._read_lock = asyncio.Lock()
        self._last_timestamp = 0
        self.last_operation: LockLogEntry | None = None
        self._last_sequence: int | None = None
        self._cancel: Callable[[], None] | None = None

    @property
    def device(self):
        """Return the live SwitchbotLock owned by the core integration.

        Reusing it rather than building our own means we never open a second
        BLE connection to a lock the switchbot integration may already be
        talking to.
        """
        return self.entry.runtime_data.device

    def add_listener(self, listener: Callable[[LockLogEntry], None]) -> Callable[[], None]:
        """Register a callback for each new operation; returns an unsubscribe."""
        self._listeners.append(listener)

        def _remove() -> None:
            self._listeners.remove(listener)

        return _remove

    async def async_start(self) -> None:
        """Establish the baseline and start watching advertisements."""
        # Read the newest record only, so existing history is not announced as
        # if it had just happened.
        await self._async_read(announce=False, limit=8)
        self._cancel = bluetooth.async_register_callback(
            self.hass,
            self._async_advertisement,
            bluetooth.BluetoothCallbackMatcher(address=self.address, connectable=False),
            bluetooth.BluetoothScanningMode.PASSIVE,
        )

    @callback
    def async_stop(self) -> None:
        """Stop watching."""
        if self._cancel is not None:
            self._cancel()
            self._cancel = None

    @callback
    def _async_advertisement(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Trigger a read when the lock's event counter moves."""
        data = service_info.manufacturer_data.get(SWITCHBOT_MFR_ID)
        if data is None or len(data) <= SEQUENCE_BYTE:
            return
        sequence = data[SEQUENCE_BYTE]
        if sequence == self._last_sequence:
            return
        first_seen = self._last_sequence is None
        self._last_sequence = sequence
        if not first_seen:
            self.hass.async_create_task(self._async_read())

    async def _async_read(self, announce: bool = True, limit: int = 20) -> None:
        """Read records newer than the last one seen and fan them out."""
        if self._read_lock.locked():
            return
        async with self._read_lock:
            try:
                entries = await async_read_log(
                    self.device, since=self._last_timestamp, limit=limit
                )
            except Exception:  # noqa: BLE001 - a BLE read must never kill the watcher
                LOGGER.exception("%s: failed to read the lock log", self.title)
                return

            if not entries:
                return
            self._last_timestamp = max(entry.timestamp for entry in entries)
            if not (operations := collapse(entries)):
                return
            # Kept even when not announcing, so the sensors show the last known
            # operation straight after a restart instead of nothing.
            self.last_operation = operations[-1]
            if not announce:
                return
            for entry in operations:
                LOGGER.debug("%s: %s %s", self.title, entry.source, entry.action)
                for listener in self._listeners:
                    listener(entry)
