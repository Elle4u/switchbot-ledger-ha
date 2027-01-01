"""Synchronise a Lock Ultra Max via the existing encrypted SwitchBot client."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)


class LockClock:
    """One clock per Ultra Max. An acknowledgement is not a clock readback."""

    def __init__(self, watcher: Any) -> None:
        self.watcher = watcher
        self.last_success: datetime | None = None
        self.listeners: set[Callable[[], None]] = set()
        self._busy = False

    async def async_daily(self, now: datetime) -> None:
        """Retry only scheduled failures, stopping after any successful write."""
        previous = self.last_success
        for attempt in range(4):
            if attempt:
                await asyncio.sleep(15 * 60)
                if self.last_success != previous:
                    return
            if await self.async_sync():
                return
        _LOGGER.error("%s: daily clock sync failed after four attempts", self.watcher.title)

    async def async_sync(self) -> bool:
        """Never queue a second write or retry a stale timestamp."""
        if self._busy:
            _LOGGER.warning("%s: clock sync already running", self.watcher.title)
            return False
        self._busy = True
        try:
            async with asyncio.timeout(25):
                self.last_success = await self.watcher.async_set_utc()
        except Exception as exc:  # BLE failures must not stop scheduled runs.
            _LOGGER.warning(
                "%s: clock sync failed (%s)", self.watcher.title, type(exc).__name__
            )
            return False
        finally:
            self._busy = False
        for listener in tuple(self.listeners):
            listener()
        return True


async def async_write_utc(device: Any) -> datetime:
    """Send UTC seconds in the Lock 2 format documented by ha-switchbot-ble."""
    # https://github.com/KifKick/ha-switchbot-ble/blob/main/docs/locks.md
    now = datetime.now(UTC)
    command = "57000501" + int(now.timestamp()).to_bytes(8, "big").hex()
    reply = await device._send_command(command, retry=0)  # noqa: SLF001
    if not reply or reply[0] not in (0x01, 0x06, 0x0E):
        raise OSError("Missing or negative clock acknowledgement")
    return datetime.now(UTC)
