"""Watch a SwitchBot lock and turn new log records into callbacks."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from datetime import datetime

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .clock import async_write_utc
from .const import LOGGER, SWITCHBOT_MFR_ID
from .lock_log import LockLogEntry, async_read_log, collapse

# The lock bumps this advertisement byte on every event it records, including
# ones that leave the lock state unchanged (locking an already-locked door).
# Watching it catches operations a state-change trigger would miss.
SEQUENCE_BYTE = 6
# The bytes after it carry the lock's state (motor status, door, alarms). They
# only move when something really happened to the lock.
STATE_BYTES = slice(SEQUENCE_BYTE + 1, None)

# The counter also moves when Home Assistant itself talks to the lock: reading
# the log bumps it, and PySwitchbot answers every bump with a status poll of
# its own. Taken at face value, each read announced the next one, so a hunt
# ran around the clock for both locks and a real operation waited out its
# 30 s back-off - a fingerprint published after the entry delay had expired.
# A counter move seen while the lock is connected, or this soon after one of
# our reads, is our own echo. A state change is never treated as one.
ECHO_GRACE = 3

# The counter moves when the operation *starts*, but the record is only
# committed once the motor has finished, so a read fired straight off the
# advertisement usually still returns the previous operation. Villa 2 spent a
# whole day one record behind that way, twice letting the alarm trigger on a
# fingerprint that should have disarmed it. So keep reading until a record we
# have not seen shows up, and then once more to catch anything written behind
# it. Reads are backed off because each one is a BLE connection to a
# battery-powered lock.
READ_TIMEOUT = 120
# Tight at first, because the record normally lands within a few seconds of the
# motor stopping, then stretched out so a lock that never writes one does not
# cost 60 BLE connections. The last value repeats until the timeout.
RETRY_DELAYS = (2, 2, 3, 5, 8, 15, 30)
# Short, since by then the lock has demonstrably finished writing.
DRAIN_DELAY = 3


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
        self._last_state: bytes | None = None
        self._last_read_end = float("-inf")
        self._cancel: Callable[[], None] | None = None
        self._hunt: asyncio.Task | None = None
        self._pending = False
        self._wake = asyncio.Event()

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
        if self._hunt is not None and not self._hunt.done():
            self._hunt.cancel()
        self._hunt = None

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
        state = bytes(data[STATE_BYTES])
        if sequence == self._last_sequence and state == self._last_state:
            return
        first_seen = self._last_sequence is None
        state_moved = state != self._last_state
        self._last_sequence = sequence
        self._last_state = state
        if first_seen:
            return
        if not state_moved and self._is_echo():
            LOGGER.debug("%s: counter moved under our own BLE traffic", self.title)
            return
        # A real move during a hunt is never dropped: it wakes the running hunt
        # out of its back-off, which starts over with a fresh deadline.
        self._pending = True
        self._wake.set()
        if self._hunt is None or self._hunt.done():
            # Background, because a hunt runs for up to READ_TIMEOUT and a tracked
            # task that long blocks Home Assistant's start phase: a lock reporting
            # activity during startup held bootstrap open until it gave up waiting.
            self._hunt = self.entry.async_create_background_task(
                self.hass, self._async_hunt(), name=f"{self.title} log hunt"
            )

    def _is_echo(self) -> bool:
        """Return True when a counter move is explained by our own BLE traffic.

        The device object is shared with the core switchbot integration, so
        its client covers that integration's connections as well as ours.
        """
        if self._read_lock.locked():
            return True
        if self.hass.loop.time() - self._last_read_end < ECHO_GRACE:
            return True
        client = getattr(self.device, "_client", None)
        return client is not None and client.is_connected

    async def _async_hunt(self) -> None:
        """Read until the record behind the counter move appears, or give up."""
        while self._pending:
            self._pending = False
            self._wake.clear()
            deadline = self.hass.loop.time() + READ_TIMEOUT
            attempt = 0
            found = False
            while not self._pending:
                if await self._async_read():
                    found = True
                    # One more read: a lock/unlock and the door record that
                    # follows it are written a second or two apart.
                    wait = DRAIN_DELAY
                elif found:
                    # Nothing left behind the record we just took.
                    break
                else:
                    wait = RETRY_DELAYS[min(attempt, len(RETRY_DELAYS) - 1)]
                    attempt += 1
                remaining = deadline - self.hass.loop.time()
                if remaining <= 0:
                    break
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), min(wait, remaining))
            if not found and not self._pending:
                LOGGER.warning(
                    "%s: no new log record within %s s of the lock reporting activity",
                    self.title,
                    READ_TIMEOUT,
                )

    async def async_set_utc(self) -> datetime:
        """Serialise clock writes with log reads, leaving the log cursor intact."""
        async with self._read_lock:
            try:
                return await async_write_utc(self.device)
            finally:
                self._last_read_end = self.hass.loop.time()

    async def _async_read(self, announce: bool = True, limit: int = 20) -> bool:
        """Read records newer than the last one seen and fan them out.

        Returns True when the lock had something new, which is what tells a
        hunt it can stop waiting.
        """
        async with self._read_lock:
            try:
                entries = await async_read_log(
                    self.device, since=self._last_timestamp, limit=limit
                )
            except Exception:  # noqa: BLE001 - a BLE read must never kill the watcher
                LOGGER.exception("%s: failed to read the lock log", self.title)
                return False
            finally:
                self._last_read_end = self.hass.loop.time()

            if not entries:
                return False
            self._last_timestamp = max(entry.timestamp for entry in entries)
            if not (operations := collapse(entries)):
                # Door-sensor records are new, but nothing to announce.
                return True
            # Kept even when not announcing, so the sensors show the last known
            # operation straight after a restart instead of nothing.
            self.last_operation = operations[-1]
            if not announce:
                return True
            for entry in operations:
                LOGGER.debug("%s: %s %s", self.title, entry.source, entry.action)
                for listener in self._listeners:
                    listener(entry)
            return True
