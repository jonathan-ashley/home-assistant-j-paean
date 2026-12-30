"""Program validation, bounded execution, stop and connection races."""
import asyncio
import unittest
from unittest.mock import patch

from test_controller import FakeClient
from j_paean.controller import Controller, ControlError
from j_paean.programs import PRESETS, frame_at, validate_program
from j_paean.protocol import OFF, encode_command, encode_level


class PatternTests(unittest.TestCase):
    def test_presets_continuous_and_bounded(self):
        self.assertEqual(len(PRESETS), 4)
        for name, p in PRESETS.items():
            frames = p["frames"]
            self.assertEqual(frames[0][0], 0)
            self.assertEqual(frames[-1][0], p["cycle_seconds"])
            self.assertEqual(frames[0][1:], frames[-1][1:])
            self.assertTrue(all(a[0] < b[0] for a,b in zip(frames,frames[1:])))
            self.assertEqual(frame_at(name, 0, (20, 0, 35)), frame_at(name, p["cycle_seconds"], (20, 0, 35)))
            for k in range(250):
                result = frame_at(name, k / 10, (20, 0, 35))
                self.assertTrue(0 <= result[0] <= 20)
                self.assertEqual(result[1], 0)
                self.assertTrue(0 <= result[2] <= 35)

    def test_input_validation(self):
        self.assertEqual(validate_program("pulse", 15, (5, 10, 0)), (15, (5, 10, 0)))
        for preset, duration, caps in [
            ("missing", 60, (10, 10, 10)), ("pulse", 0, (10, 10, 10)),
            ("pulse", 901, (10, 10, 10)), ("pulse", 15.5, (10, 10, 10)),
            ("pulse", float("nan"), (10, 10, 10)), ("pulse", True, (10, 10, 10)),
            ("pulse", 60, (0, 0, 0)), ("pulse", 60, (101, 0, 0)),
            ("pulse", 60, (10, 10)), ("pulse", 60, (True, 10, 0)),
        ]:
            with self.subTest(preset=preset, duration=duration, caps=caps), self.assertRaises(ValueError):
                validate_program(preset, duration, caps)


class ProgramTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.clients = []
        self.changes = 0

        async def connect(cb):
            client = FakeClient(cb)
            self.clients.append(client)
            return client

        def changed():
            self.changes += 1

        self.c = Controller(connect, changed)

    async def asyncTearDown(self):
        for client in self.clients:
            client.fail_write = False
            client.fail_disconnect = False
        await self.c.close()
        tasks = list(self.c._program_tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def wait_for(self, predicate, timeout=1):
        async with asyncio.timeout(timeout):
            while not predicate():
                await asyncio.sleep(0.01)

    async def test_start_requires_connection_zero_and_valid_limits(self):
        with self.assertRaises(ValueError):
            await self.c.start_program("rolling", 60, OFF)
        with self.assertRaises(ControlError):
            await self.c.start_program("rolling", 60, (10, 10, 10))
        self.assertEqual(self.clients, [])
        await self.c.connect()
        await self.c.set_level(0, 5)
        with self.assertRaises(ControlError):
            await self.c.start_program("rolling", 60, (10, 10, 10))
        self.assertEqual(self.c.levels, (5, 0, 0))

    async def test_frames_respect_limits_and_stop_retains_link(self):
        await self.c.connect()
        await self.c.start_program("rolling", 15, (20, 0, 30))
        await self.wait_for(lambda: self.c.program_state == "running")
        await self.wait_for(lambda: len(self.clients[0].writes) >= 3)
        c = self.clients[0]
        self.assertEqual(c.writes[0], encode_command(OFF))
        for packet in c.writes:
            self.assertLessEqual(packet[2], encode_level(20))
            self.assertEqual(packet[3], 0)
            self.assertLessEqual(packet[4], encode_level(30))
        with self.assertRaises(ControlError):
            await self.c.start_program("pulse", 15, (5, 5, 5))
        await self.c.stop_all()
        await self.wait_for(lambda: not self.c._program_tasks)
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c.levels, OFF)
        self.assertEqual(c.writes[-1], encode_command(OFF))
        before = list(c.writes)
        await asyncio.sleep(0.3)
        self.assertEqual(c.writes, before)
        self.assertEqual(self.c.program_state, "idle")
        self.assertIsNotNone(self.c._idle_timer)
        # Another program uses the same connection.
        await self.c.start_program("pulse", 15, (5, 5, 5))
        await self.wait_for(lambda: self.c.program_state == "running")
        self.assertEqual(len(self.clients), 1)
        await self.c.stop_all()

    async def test_reuses_idle_manual_connection(self):
        await self.c.connect()
        await self.c.set_level(0, 1)
        await self.c.set_level(0, 0)
        timer = self.c._idle_timer
        await self.c.start_program("rolling", 15, (10, 10, 10))
        await self.wait_for(lambda: self.c.program_state == "running")
        self.assertTrue(timer.cancelled())
        self.assertEqual(len(self.clients), 1)
        await self.c.stop_all()

    async def test_natural_deadline_stops_then_waits_for_grace(self):
        self.c._idle_disconnect_seconds = 0.1
        await self.c.connect()
        with patch("j_paean.programs.MIN_DURATION_SECONDS", 1):
            await self.c.start_program("pulse", 1, (10, 10, 10))
        await self.wait_for(lambda: self.c.program_state == "running")
        await self.wait_for(lambda: self.c.program is None, timeout=2)
        self.assertEqual(self.c.levels, OFF)
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c.program_state, "idle")
        self.assertIsNotNone(self.c._idle_timer)
        self.assertEqual(self.clients[0].writes[-1], encode_command(OFF))
        await asyncio.wait_for(self.clients[0].closed.wait(), 1)
        self.assertFalse(self.c.connected)

    async def test_disconnect_during_program_does_not_reconnect_or_touch_new_session(self):
        await self.c.connect()
        await self.c.start_program("rolling", 15, (20, 20, 20))
        await self.wait_for(lambda: self.c.program_state == "running")
        old = self.clients[0]
        writes = list(old.writes)
        old.lose_connection()
        self.assertEqual(self.c.program_state, "error")
        with self.assertRaises(ControlError):
            await self.c.start_program("pulse", 15, (5, 5, 5))
        self.assertEqual(len(self.clients), 1)
        await self.c.connect()
        await self.c.set_level(2, 5)
        await self.wait_for(lambda: not self.c._program_tasks)
        self.assertEqual(self.c.levels, (0, 0, 5))
        self.assertEqual(len(self.clients), 2)
        self.assertEqual(old.writes, writes)
        self.assertEqual(self.clients[1].writes, [encode_command(OFF), encode_command((0, 0, 5))])

    async def test_manual_nonzero_rejected_and_manual_zero_uses_grace(self):
        await self.c.connect()
        await self.c.start_program("rolling", 15, (20, 20, 20))
        await self.wait_for(lambda: self.c.program_state == "running")
        with self.assertRaises(ControlError):
            await self.c.set_level(1, 20)
        await self.c.set_level(1, 0)
        self.assertTrue(self.c.connected)
        self.assertEqual(self.c.levels, OFF)
        self.assertIsNone(self.c.program)
        self.assertIsNotNone(self.c._idle_timer)

    async def test_explicit_disconnect_stops_program_immediately(self):
        await self.c.connect()
        await self.c.start_program("rolling", 15, (20, 20, 20))
        await self.wait_for(lambda: self.c.program_state == "running")
        await self.c.disconnect()
        await self.wait_for(lambda: not self.c._program_tasks)
        self.assertEqual(self.c.program_state, "idle")
        self.assertFalse(self.c.connected)
        self.assertIsNone(self.c._idle_timer)
        self.assertEqual(self.clients[0].writes[-1], encode_command(OFF))

    async def test_stop_during_inflight_frame_retains_connection(self):
        await self.c.connect()
        client = self.clients[0]
        entered, release = asyncio.Event(), asyncio.Event()
        write = client.write_gatt_char

        async def delayed_write(characteristic, data, *, response):
            if data != encode_command(OFF):
                entered.set()
                await release.wait()
            await write(characteristic, data, response=response)

        client.write_gatt_char = delayed_write
        await self.c.start_program("rolling", 15, (20, 20, 20))
        await asyncio.wait_for(entered.wait(), 1)
        stop = asyncio.create_task(self.c.stop_all())
        await asyncio.sleep(0)
        release.set()
        await stop
        await self.wait_for(lambda: not self.c._program_tasks)
        self.assertEqual(self.c.levels, OFF)
        self.assertTrue(self.c.connected)
        self.assertEqual(len(self.clients), 1)
        self.assertEqual(client.writes[-1], encode_command(OFF))
        writes = list(client.writes)
        await asyncio.sleep(0.3)
        self.assertEqual(client.writes, writes)

    async def test_program_write_failure_disconnects_without_replay(self):
        await self.c.connect()
        await self.c.start_program("rolling", 15, (20, 20, 20))
        await self.wait_for(lambda: self.c.program_state == "running")
        self.clients[0].fail_write = True
        with self.assertLogs("j_paean.controller", level="WARNING"):
            await self.wait_for(lambda: not self.c._program_tasks, timeout=2)
        self.assertFalse(self.c.connected)
        self.assertEqual(self.c.program_state, "error")
        self.assertEqual(len(self.clients), 1)
        self.assertEqual(self.c.levels, OFF)

    async def test_shutdown_cancels_program(self):
        await self.c.connect()
        await self.c.start_program("rolling", 15, (20, 20, 20))
        await self.wait_for(lambda: self.c.program_state == "running")
        await self.c.close()
        await self.wait_for(lambda: not self.c._program_tasks)
        self.assertFalse(self.c.connected)
        self.assertEqual(self.c.levels, OFF)
        with self.assertRaises(ControlError):
            await self.c.start_program("rolling", 15, (20, 20, 20))
