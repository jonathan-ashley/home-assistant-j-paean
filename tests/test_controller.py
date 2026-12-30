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

    async def asyncTearDown(self):
        for client in self.clients:
            client.fail_write = False
            client.fail_disconnect = False
        await self.controller.close()
        tasks = list(self.controller._cleanup_tasks) + list(self.controller._program_tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def test_only_explicit_connect_acquires_transport(self):
        c = self.controller
        self.assertEqual(c.connection_state, "disconnected")
        for action in (c.set_level(0, 1), c.set_level(0, 0), c.start_program("pulse", 30, (5, 0, 0)), c.stop_all()):
            with self.assertRaises(ControlError):
                await action
        self.assertEqual(self.clients, [])
        await c.connect()
        self.assertTrue(c.ready)
        self.assertEqual(c.connection_state, "connected")
        self.assertEqual(self.clients[0].writes, [encode_command(OFF)])
        await c.connect()
        self.assertEqual(len(self.clients), 1)
        self.assertEqual(self.clients[0].writes, [encode_command(OFF)])

    async def test_idle_on_initial_connect_and_full_state(self):
        c = self.controller
        await c.connect()
        self.assertIsNotNone(c._idle_timer)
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
        self.assertTrue(c.connected)
        self.assertEqual(c.levels, OFF)
        self.assertIsNotNone(c._idle_timer)

    async def test_default_idle_timeout_is_60_seconds(self):
        c = self.controller
        self.assertEqual(IDLE_DISCONNECT_SECONDS, 60)
        await c.connect()
        initial_timer = c._idle_timer
        self.assertAlmostEqual(initial_timer.when() - asyncio.get_running_loop().time(), 60, delta=0.5)
        await c.set_level(0, 1)
        self.assertTrue(initial_timer.cancelled())
        await c.set_level(0, 0)
        timer = c._idle_timer
        self.assertAlmostEqual(timer.when() - asyncio.get_running_loop().time(), 60, delta=0.5)
        await c.set_level(0, 0)
        self.assertIs(c._idle_timer, timer)
        await c.stop_all()
        self.assertTrue(c.connected)
        self.assertTrue(timer.cancelled())
        self.assertAlmostEqual(c._idle_timer.when() - asyncio.get_running_loop().time(), 60, delta=0.5)

    async def test_initial_connection_times_out_if_unused(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.02
        await c.connect()
        client = self.clients[0]
        await asyncio.wait_for(client.closed.wait(), 1)
        self.assertFalse(c.connected)
        self.assertEqual(client.writes, [encode_command(OFF)])
        with self.assertRaises(ControlError):
            await c.set_level(0, 1)
        self.assertEqual(len(self.clients), 1)

    async def test_last_channel_off_releases_only_after_grace(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.02
        await c.connect()
        await c.set_level(0, 1)
        await c.set_level(0, 0)
        self.assertTrue(c.connected)
        client = self.clients[0]
        writes = list(client.writes)
        await asyncio.wait_for(client.closed.wait(), 1)
        self.assertFalse(c.connected)
        self.assertEqual(c.levels, OFF)
        self.assertEqual(client.writes, writes)
        with self.assertRaises(ControlError):
            await c.set_level(1, 1)
        await c.connect()
        await c.set_level(1, 1)
        self.assertEqual(len(self.clients), 2)
        self.assertEqual(self.clients[1].writes, [encode_command(OFF), encode_command((0, 1, 0))])

    async def test_stop_grace_reuses_same_connection_for_next_command(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.03
        await c.connect()
        await c.set_level(0, 1)
        await c.stop_all()
        old_timer = c._idle_timer
        self.assertTrue(c.connected)
        await c.set_level(1, 2)
        self.assertTrue(old_timer.cancelled())
        self.assertIsNone(c._idle_timer)
        await asyncio.sleep(0.06)
        self.assertTrue(c.connected)
        self.assertEqual(len(self.clients), 1)
        self.assertEqual(c.levels, (0, 2, 0))
        await c.stop_all()
        self.assertIsNot(c._idle_timer, old_timer)
        await asyncio.wait_for(self.clients[0].closed.wait(), 1)

    async def test_explicit_disconnect_and_close_are_immediate(self):
        c = self.controller
        await c.connect()
        await c.set_level(0, 1)
        await c.disconnect()
        self.assertFalse(c.connected)
        self.assertEqual(self.clients[0].writes[-1], encode_command(OFF))
        await c.connect()
        timer = c._idle_timer
        await c.close()
        self.assertTrue(timer.cancelled())
        self.assertFalse(c.connected)
        with self.assertRaises(ControlError):
            await c.connect()

    async def test_nonzero_other_channel_prevents_idle_timeout(self):
        c = self.controller
        await c.connect()
        await c.set_level(0, 1)
        await c.set_level(1, 1)
        await c.set_level(0, 0)
        self.assertIsNone(c._idle_timer)
        self.assertTrue(c.connected)
        self.assertEqual(c.levels, (0, 1, 0))

    async def test_unexpected_disconnect_invalidates_timer_and_requires_connect(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.03
        await c.connect()
        timer = c._idle_timer
        old = self.clients[0]
        old.lose_connection()
        self.assertTrue(timer.cancelled())
        self.assertFalse(c.connected)
        with self.assertRaises(ControlError):
            await c.set_level(2, 1)
        with self.assertRaises(ControlError):
            await c.start_program("pulse", 30, (0, 0, 5))
        self.assertEqual(len(self.clients), 1)
        await c.connect()
        await c.set_level(2, 1)
        old.disconnected(old)
        await asyncio.sleep(0.06)
        self.assertTrue(c.connected)
        self.assertEqual(c.levels, (0, 0, 1))
        self.assertEqual(len(self.clients), 2)

    async def test_command_during_idle_disconnect_is_rejected(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.02
        await c.connect()
        client = self.clients[0]
        entered, release = asyncio.Event(), asyncio.Event()
        disconnect = client.disconnect

        async def delayed_disconnect():
            entered.set()
            await release.wait()
            await disconnect()

        client.disconnect = delayed_disconnect
        await asyncio.wait_for(entered.wait(), 1)
        self.assertEqual(c.connection_state, "disconnecting")
        try:
            with self.assertRaises(ControlError):
                await c.set_level(2, 2)
            with self.assertRaises(ControlError):
                await c.connect()
        finally:
            release.set()
        await asyncio.wait_for(client.closed.wait(), 1)
        self.assertEqual(len(self.clients), 1)
        self.assertEqual(c.levels, OFF)

    async def test_failed_idle_disconnect_blocks_activation_until_explicit_disconnect(self):
        c = self.controller
        c._idle_disconnect_seconds = 0.01
        await c.connect()
        self.clients[0].fail_disconnect = True
        with self.assertLogs("j_paean.controller", level="WARNING"):
            await asyncio.sleep(0.06)
        self.assertIsNone(c.levels)
        self.assertEqual(c.connection_state, "error")
        with self.assertRaises(ControlError):
            await c.set_level(2, 1)
        with self.assertRaises(ControlError):
            await c.connect()
        self.clients[0].fail_disconnect = False
        await c.disconnect()
        self.assertFalse(c.connected)

    async def test_failed_write_disconnects_without_replay(self):
        c = self.controller
        await c.connect()
        await c.set_level(0, 1)
        self.clients[0].fail_write = True
        with self.assertRaises(ControlError):
            await c.set_level(1, 1)
        self.assertFalse(c.connected)
        self.assertEqual(c.levels, OFF)
        self.assertEqual(len(self.clients), 1)

    async def test_failed_stop_write_is_fault_not_grace(self):
        c = self.controller
        await c.connect()
        await c.set_level(0, 1)
        self.clients[0].fail_write = True
        with self.assertRaises(ControlError):
            await c.stop_all()
        self.assertFalse(c.connected)
        self.assertIsNone(c._idle_timer)

    async def test_failed_stop_and_disconnect_blocks_until_explicit_disconnect(self):
        c = self.controller
        await c.connect()
        await c.set_level(0, 1)
        self.clients[0].fail_write = True
        self.clients[0].fail_disconnect = True
        with self.assertRaises(ControlError):
            await c.stop_all()
        self.assertIsNone(c.levels)
        self.assertEqual(c.connection_state, "error")
        with self.assertRaises(ControlError):
            await c.set_level(1, 1)
        self.clients[0].fail_disconnect = False
        self.clients[0].fail_write = False
        await c.disconnect()
        self.assertEqual(c.levels, OFF)
        self.assertFalse(c.connected)

    async def test_disconnect_during_pending_connect_disables_commands(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def delayed_connect(cb):
            entered.set()
            await release.wait()
            client = FakeClient(cb)
            self.clients.append(client)
            return client

        c = self.controller = Controller(delayed_connect, lambda: None)
        connect = asyncio.create_task(c.connect())
        await entered.wait()
        self.assertEqual(c.connection_state, "connecting")
        with self.assertRaises(ControlError):
            await c.set_level(0, 50)
        with self.assertRaises(ControlError):
            await c.start_program("pulse", 30, (10, 0, 0))
        disconnect = asyncio.create_task(c.disconnect())
        await asyncio.sleep(0)
        self.assertEqual(c.connection_state, "disconnecting")
        release.set()
        await asyncio.gather(connect, disconnect)
        self.assertTrue(all(p == encode_command(OFF) for p in self.clients[0].writes))
        self.assertFalse(c.connected)

    async def test_connect_failure_never_replays_rejected_commands(self):
        attempts = 0

        async def failed_connect(cb):
            nonlocal attempts
            attempts += 1
            raise RuntimeError("simulated connection failure")

        c = self.controller = Controller(failed_connect, lambda: None)
        with self.assertRaises(ControlError):
            await c.connect()
        with self.assertRaises(ControlError):
            await c.set_level(0, 50)
        self.assertEqual(attempts, 1)
        self.assertEqual(c.connection_state, "disconnected")

    async def test_normal_stop_during_inflight_manual_write_keeps_link(self):
        c = self.controller
        await c.connect()
        client = self.clients[0]
        entered, release = asyncio.Event(), asyncio.Event()
        write = client.write_gatt_char

        async def delayed_write(characteristic, data, *, response):
            if data != encode_command(OFF):
                entered.set()
                await release.wait()
            await write(characteristic, data, response=response)

        client.write_gatt_char = delayed_write
        command = asyncio.create_task(c.set_level(0, 10))
        await entered.wait()
        stop = asyncio.create_task(c.stop_all())
        await asyncio.sleep(0)
        self.assertEqual(c.connection_state, "stopping")
        release.set()
        await asyncio.gather(command, stop)
        self.assertTrue(c.connected)
        self.assertEqual(c.levels, OFF)
        self.assertEqual(client.writes[-1], encode_command(OFF))
        self.assertIsNotNone(c._idle_timer)

    async def test_stale_slider_requests_are_coalesced_within_connected_session(self):
        c = self.controller
        await c.connect()
        client = self.clients[0]
        entered, release = asyncio.Event(), asyncio.Event()
        write = client.write_gatt_char

        async def delayed_write(characteristic, data, *, response):
            if data == encode_command((10, 0, 0)):
                entered.set()
                await release.wait()
            await write(characteristic, data, response=response)

        client.write_gatt_char = delayed_write
        first = asyncio.create_task(c.set_level(0, 10))
        await entered.wait()
        second = asyncio.create_task(c.set_level(0, 30))
        third = asyncio.create_task(c.set_level(0, 45))
        other = asyncio.create_task(c.set_level(1, 5))
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, second, third, other)
        self.assertEqual(c.levels, (45, 5, 0))
        self.assertEqual(client.writes, [
            encode_command(OFF), encode_command((10, 0, 0)),
            encode_command((45, 0, 0)), encode_command((45, 5, 0))
        ])

    async def test_cancelled_stop_caller_does_not_cancel_zero_request(self):
        c = self.controller
        await c.connect()
        await c.set_level(0, 5)
        async with c._lock:
            stop = asyncio.create_task(c.stop_all())
            await asyncio.sleep(0)
            stop.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await stop
        async with asyncio.timeout(1):
            while c.connection_state == "stopping":
                await asyncio.sleep(0.01)
        self.assertEqual(c.levels, OFF)
        self.assertTrue(c.connected)
        self.assertEqual(self.clients[0].writes[-1], encode_command(OFF))


if __name__ == "__main__":
    unittest.main()
