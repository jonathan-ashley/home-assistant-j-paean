"""Tests for the protocol and transport-independent control logic.

Load only the dependency-free modules; Home Assistant is not installed here.
"""
import asyncio
import importlib.util
from pathlib import Path
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1] / "custom_components" / "j_paean"
pkg = types.ModuleType("j_paean")
pkg.__path__ = [str(ROOT)]
sys.modules["j_paean"] = pkg
from j_paean.controller import Controller, ControlError
from j_paean.protocol import encode_command, encode_level, OFF
from j_paean.const import WRITE_UUID


class FakeClient:
    def __init__(self, disconnected):
        self.is_connected = True
        self.disconnected = disconnected
        self.writes = []
        self.fail_write = False
        self.fail_disconnect = False

    async def write_gatt_char(self, characteristic, data, *, response):
        assert characteristic == WRITE_UUID and response is False
        if self.fail_write:
            raise RuntimeError("simulated write failure")
        self.writes.append(data)

    async def disconnect(self):
        if self.fail_disconnect:
            raise RuntimeError("simulated disconnect failure")
        self.is_connected = False
        self.disconnected(self)

    def lose_connection(self):
        self.is_connected = False
        self.disconnected(self)


class ProtocolTests(unittest.TestCase):
    def test_captured_boundaries(self):
        self.assertEqual(encode_command((0, 0, 0)).hex(), "a00300000000aa")
        self.assertEqual(encode_command((1, 0, 0)).hex(), "a00342000000aa")
        self.assertEqual(encode_command((100, 0, 0)).hex(), "a003ff000000aa")
        self.assertEqual(encode_command((0, 1, 100)).hex(), "a0030042ff00aa")

    def test_range_and_monotonicity(self):
        values = [encode_level(i) for i in range(101)]
        self.assertEqual((values[0], values[1], values[-1]), (0, 66, 255))
        self.assertTrue(all(a < b for a, b in zip(values, values[1:])))
        for invalid in [-1, 101, 2.5, float("nan"), float("inf"), True]:
            with self.assertRaises(ValueError):
                encode_level(invalid)


class ControllerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.clients = []
        self.changes = 0

        async def connect(cb):
            c = FakeClient(cb)
            self.clients.append(c)
            return c

        def changed():
            self.changes += 1

        self.controller = Controller(connect, changed)

    async def test_idle_and_full_state(self):
        c = self.controller
        await c.set_level(0, 0)
        self.assertEqual(self.clients, [])
        await c.set_level(0, 1)
        await c.set_level(1, 25)
        await c.set_level(2, 50)
        self.assertEqual(c.levels, (1, 25, 50))
        self.assertEqual(self.clients[0].writes, [
            encode_command(OFF), encode_command((1, 0, 0)),
            encode_command((1, 25, 0)), encode_command((1, 25, 50))
        ])
        await c.set_level(2, 50)
        self.assertEqual(len(self.clients[0].writes), 4)
        await c.stop_all()
        self.assertEqual(self.clients[0].writes[-1], encode_command(OFF))
        self.assertFalse(c.connected)
        self.assertEqual(c.levels, OFF)

    async def test_last_channel_off_releases_connection(self):
        c = self.controller
        await c.set_level(0, 1)
        await c.set_level(0, 0)
        self.assertFalse(c.connected)
        self.assertEqual(self.clients[0].writes[-1], encode_command(OFF))

    async def test_unexpected_disconnect_resets_and_no_replay(self):
        c = self.controller
        await c.set_level(0, 1)
        await c.set_level(1, 2)
        old = self.clients[0]
        old.lose_connection()
        self.assertEqual(c.levels, OFF)
        self.assertFalse(c.connected)
        await asyncio.sleep(0)
        self.assertEqual(len(self.clients), 1)
        await c.set_level(2, 1)
        self.assertEqual(self.clients[1].writes, [encode_command(OFF), encode_command((0, 0, 1))])
        old.disconnected(old)
        self.assertEqual(c.levels, (0, 0, 1))

    async def test_failed_write_disconnects_and_no_replay(self):
        c = self.controller
        await c.set_level(0, 1)
        self.clients[0].fail_write = True
        with self.assertRaises(ControlError):
            await c.set_level(1, 1)
        self.assertFalse(c.connected)
        self.assertEqual(c.levels, OFF)
        self.assertEqual(len(self.clients), 1)

    async def test_failed_stop_disconnect_blocks_nonzero_commands(self):
        c = self.controller
        await c.set_level(0, 1)
        self.clients[0].fail_write = True
        self.clients[0].fail_disconnect = True
        with self.assertRaises(ControlError):
            await c.stop_all()
        self.assertIsNone(c.levels)
        with self.assertRaises(ControlError):
            await c.set_level(1, 1)
        self.clients[0].fail_disconnect = False
        self.clients[0].fail_write = False
        await c.stop_all()
        self.assertEqual(c.levels, OFF)

    async def test_stop_invalidates_pending_connect(self):
        entered = asyncio.Event()
        release = asyncio.Event()
        clients = []

        async def delayed_connect(cb):
            entered.set()
            await release.wait()
            client = FakeClient(cb)
            clients.append(client)
            return client

        c = Controller(delayed_connect, lambda: None)
        set_task = asyncio.create_task(c.set_level(0, 1))
        await entered.wait()
        stop_task = asyncio.create_task(c.stop_all())
        await asyncio.sleep(0)
        release.set()
        with self.assertRaises(ControlError):
            await set_task
        await stop_task
        self.assertEqual(clients[0].writes, [])
        self.assertFalse(c.connected)
        self.assertEqual(c.levels, OFF)

    async def test_slider_changes_during_connect_use_latest_only(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def connect(cb):
            entered.set()
            await release.wait()
            client = FakeClient(cb)
            self.clients.append(client)
            return client

        c = Controller(connect, lambda: None)
        first = asyncio.create_task(c.set_level(0, 10))
        await entered.wait()
        second = asyncio.create_task(c.set_level(0, 30))
        third = asyncio.create_task(c.set_level(0, 45))
        other = asyncio.create_task(c.set_level(1, 5))
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, second, third, other)
        self.assertEqual(c.levels, (45, 5, 0))
        self.assertEqual(self.clients[0].writes, [
            encode_command(OFF), encode_command((45, 0, 0)),
            encode_command((45, 5, 0)),
        ])
        await c.close()

    async def test_zero_during_connect_prevents_activation_and_closes_unused(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def connect(cb):
            entered.set()
            await release.wait()
            client = FakeClient(cb)
            self.clients.append(client)
            return client

        c = Controller(connect, lambda: None)
        first = asyncio.create_task(c.set_level(0, 10))
        await entered.wait()
        zero = asyncio.create_task(c.set_level(0, 0))
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, zero)
        await asyncio.sleep(0)
        self.assertEqual(self.clients[0].writes, [encode_command(OFF)])
        self.assertFalse(c.connected)
        self.assertEqual(c.levels, OFF)

    async def test_connection_failure_invalidates_queued_levels_without_replay(self):
        entered, release = asyncio.Event(), asyncio.Event()
        attempts = 0

        async def connect(cb):
            nonlocal attempts
            attempts += 1
            entered.set()
            await release.wait()
            raise RuntimeError("simulated connection failure")

        c = Controller(connect, lambda: None)
        first = asyncio.create_task(c.set_level(0, 10))
        await entered.wait()
        second = asyncio.create_task(c.set_level(0, 30))
        third = asyncio.create_task(c.set_level(0, 45))
        await asyncio.sleep(0)
        release.set()
        with self.assertLogs("j_paean.controller", level="WARNING") as logs:
            results = await asyncio.gather(first, second, third, return_exceptions=True)
        self.assertIn("simulated connection failure", " ".join(logs.output))
        self.assertIsInstance(results[0], ControlError)
        self.assertIsNone(results[1])
        self.assertIsInstance(results[2], ControlError)
        self.assertEqual(attempts, 1)
        self.assertFalse(c.connected)
        self.assertEqual(c.levels, OFF)

    async def test_close_blocks_activation(self):
        c = self.controller
        await c.set_level(2, 1)
        await c.close()
        self.assertEqual(c.levels, OFF)
        self.assertFalse(c.connected)
        with self.assertRaises(ControlError):
            await c.set_level(0, 1)


if __name__ == "__main__":
    unittest.main()
