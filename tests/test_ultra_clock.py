"""Offline checks. Run with python -m unittest discover -s tests."""
import asyncio
from datetime import UTC, datetime
from pathlib import Path
import runpy
import unittest
from unittest.mock import AsyncMock, Mock

module = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                            "custom_components/switchbot_ledger/clock.py"))
LockClock = module["LockClock"]
write = module["async_write_utc"]


class ClockTests(unittest.IsolatedAsyncioTestCase):
    async def test_wire_format(self):
        for code in (1, 6, 14):
            device = Mock()
            device._send_command = AsyncMock(return_value=bytes([code]))
            before = int(datetime.now(UTC).timestamp())
            ack = await write(device)
            args, kw = device._send_command.await_args
            self.assertEqual(kw, {"retry": 0})
            frame = bytes.fromhex(args[0])
            self.assertEqual(frame[:4].hex(), "57000501")
            self.assertEqual(len(frame), 12)
            stamp = int.from_bytes(frame[4:], "big")
            self.assertLessEqual(before, stamp)
            self.assertLessEqual(stamp, ack.timestamp())

    async def test_bad_reply(self):
        for reply in (None, b"", bytes([2]), bytes([255])):
            device = Mock()
            device._send_command = AsyncMock(return_value=reply)
            with self.assertRaises(OSError):
                await write(device)

    async def test_daily_and_failure(self):
        stamp = datetime.now(UTC)
        watcher = Mock(title="test")
        watcher.async_set_utc = AsyncMock(side_effect=[stamp, TimeoutError(), OSError()])
        clock = LockClock(watcher)
        listener = Mock()
        clock.listeners.add(listener)
        self.assertIsNone(clock.last_success)
        await clock.async_daily(stamp)
        self.assertEqual(clock.last_success, stamp)
        with self.assertLogs(level="WARNING"):
            for _ in range(2):
                self.assertFalse(await clock.async_sync())
                self.assertEqual(clock.last_success, stamp)
        listener.assert_called_once_with()

    async def test_overlap_cancel_recovery(self):
        watcher = Mock(title="test")
        gate = asyncio.Event()
        watcher.async_set_utc = gate.wait
        clock = LockClock(watcher)
        task = asyncio.create_task(clock.async_sync())
        await asyncio.sleep(0)
        with self.assertLogs(level="WARNING"):
            self.assertFalse(await clock.async_sync())
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        watcher.async_set_utc = AsyncMock(return_value=datetime.now(UTC))
        self.assertTrue(await clock.async_sync())
