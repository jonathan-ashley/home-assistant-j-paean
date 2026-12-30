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
from j_paean.const import IDLE_DISCONNECT_SECONDS, WRITE_UUID


class FakeClient:
    def __init__(self, disconnected):
        self.is_connected = True
        self.disconnected = disconnected
        self.writes = []
        self.fail_write = False
        self.fail_disconnect = False
        self.closed = asyncio.Event()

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
        self.closed.set()

    def lose_connection(self):
        self.is_connected = False
        self.disconnected(self)
        self.closed.set()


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

    async def test_default_idle_timeout_is_60_seconds(self):
        c = self.controller
        self.assertEqual(IDLE_DISCONNECT_SECONDS, 60)
        await c.set_level(0, 1)
        await c.set_level(0, 0)
        self.assertTrue(c.connected)
        self.assertEqual(c.levels, OFF)
        timer = c._idle_timer
        self.assertIsNotNone(timer)
        self.assertAlmostEqual(
            timer.when() - asyncio.get_running_loop().time(), 60, delta=0.5
        )
        # Repeating an already-zero command does not prolong the timeout.
        await c.set_level(0, 0)
        self.assertIs(c._idle_timer, timer)
        await c.stop_all()
        self.assertFalse(c.connected)
        self.assertTrue(timer.cancelled())

    async def test_last_channel_off_writes_zero_and_releases_after_grace(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.02
        await c.set_level(0, 1)
        await c.set_level(0, 0)
        self.assertTrue(c.connected)
        client = self.clients[0]
        writes = list(client.writes)
        self.assertEqual(writes[-1], encode_command(OFF))
        await asyncio.wait_for(client.closed.wait(), 1)
        self.assertFalse(c.connected)
        self.assertEqual(c.levels, OFF)
        self.assertEqual(client.writes, writes)
        await c.set_level(1, 1)
        self.assertEqual(len(self.clients), 2)
        self.assertEqual(self.clients[1].writes, [
            encode_command(OFF), encode_command((0, 1, 0))
        ])
        await c.close()

    async def test_resume_within_grace_reuses_connection_and_cancels_timer(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.03
        await c.set_level(0, 1)
        await c.set_level(0, 0)
        old_timer = c._idle_timer
        await c.set_level(1, 2)
        self.assertTrue(old_timer.cancelled())
        self.assertIsNone(c._idle_timer)
        await asyncio.sleep(0.06)
        self.assertTrue(c.connected)
        self.assertEqual(len(self.clients), 1)
        self.assertEqual(c.levels, (0, 2, 0))
        self.assertEqual(self.clients[0].writes[-1], encode_command((0, 2, 0)))
        # A subsequent all-zero transition gets a new full grace period.
        await c.set_level(1, 0)
        self.assertIsNot(c._idle_timer, old_timer)
        await asyncio.wait_for(self.clients[0].closed.wait(), 1)
        self.assertFalse(c.connected)

    async def test_explicit_stop_and_close_do_not_wait_for_idle_timeout(self):
        c = self.controller
        await c.set_level(0, 1)
        await c.set_level(0, 0)
        timer = c._idle_timer
        await c.stop_all()
        self.assertTrue(timer.cancelled())
        self.assertFalse(c.connected)
        await c.set_level(0, 1)
        await c.set_level(0, 0)
        timer = c._idle_timer
        await c.close()
        self.assertTrue(timer.cancelled())
        self.assertFalse(c.connected)

    async def test_nonzero_other_channel_prevents_idle_timeout(self):
        c = self.controller
        await c.set_level(0, 1)
        await c.set_level(1, 1)
        await c.set_level(0, 0)
        self.assertIsNone(c._idle_timer)
        self.assertTrue(c.connected)
        self.assertEqual(c.levels, (0, 1, 0))
        await c.close()

    async def test_disconnect_during_grace_invalidates_timer_and_never_replays(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.03
        await c.set_level(0, 1)
        await c.set_level(0, 0)
        old_timer = c._idle_timer
        self.clients[0].lose_connection()
        self.assertTrue(old_timer.cancelled())
        self.assertFalse(c.connected)
        await c.set_level(2, 1)
        await asyncio.sleep(0.06)
        self.assertTrue(c.connected)
        self.assertEqual(c.levels, (0, 0, 1))
        self.assertEqual(len(self.clients), 2)
        await c.close()

    async def test_command_during_planned_idle_disconnect_starts_fresh_session(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.02
        await c.set_level(0, 1)
        client = self.clients[0]
        entered, release = asyncio.Event(), asyncio.Event()
        disconnect = client.disconnect

        async def delayed_disconnect():
            entered.set()
            await release.wait()
            await disconnect()

        client.disconnect = delayed_disconnect
        await c.set_level(0, 0)
        await asyncio.wait_for(entered.wait(), 1)
        fresh = asyncio.create_task(c.set_level(2, 2))
        await asyncio.sleep(0)
        release.set()
        await asyncio.wait_for(fresh, 1)
        self.assertTrue(client.closed.is_set())
        self.assertEqual(len(self.clients), 2)
        self.assertEqual(self.clients[1].writes, [
            encode_command(OFF), encode_command((0, 0, 2))
        ])
        await c.close()

    async def test_failed_idle_disconnect_blocks_activation_until_stop(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.01
        await c.set_level(0, 1)
        await c.set_level(0, 0)
        client = self.clients[0]
        client.fail_disconnect = True
        with self.assertLogs("j_paean.controller", level="WARNING"):
            await asyncio.sleep(0.06)
        self.assertIsNone(c.levels)
        self.assertTrue(c.connected)
        with self.assertRaises(ControlError):
            await c.set_level(2, 1)
        client.fail_disconnect = False
        await c.stop_all()
        self.assertFalse(c.connected)
        self.assertEqual(c.levels, OFF)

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

    async def test_zero_during_connect_prevents_activation_and_closes_after_grace(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def connect(cb):
            entered.set()
            await release.wait()
            client = FakeClient(cb)
            self.clients.append(client)
            return client

        c = Controller(connect, lambda: None, idle_disconnect_seconds=0.02)
        first = asyncio.create_task(c.set_level(0, 10))
        await entered.wait()
        zero = asyncio.create_task(c.set_level(0, 0))
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, zero)
        await asyncio.wait_for(self.clients[0].closed.wait(), 1)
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
