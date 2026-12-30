"""Storage, import validation and snapshot regression tests; no BLE hardware."""
import asyncio
from copy import deepcopy
import unittest

from test_controller import FakeClient
from j_paean.controller import Controller, ControlError
from j_paean.library import ProgramLibrary, validate_definition, MAX_PROGRAMS, MAX_FRAMES
from j_paean.programs import frame_at
from j_paean.protocol import OFF, encode_command, encode_level

DEFINITION = {"name":"Custom","cycle_seconds":2,"frames":[[0,0,0,0],[1,100,70,40],[2,0,0,0]]}


class Store:
    def __init__(self):
        self.data = None
        self.fail = False

    async def async_load(self):
        return deepcopy(self.data)

    async def async_save(self, data):
        await asyncio.sleep(0)
        if self.fail:
            raise OSError("Save failed")
        self.data = deepcopy(data)


class ValidationTests(unittest.TestCase):
    def test_validation_and_canonical_copy(self):
        source = deepcopy(DEFINITION)
        source["name"] = " Custom "
        result = validate_definition(source)
        self.assertEqual(result, DEFINITION)
        source["frames"][1][1] = 0
        self.assertEqual(result, DEFINITION)

    def test_invalid_definitions(self):
        invalid = [
            {**DEFINITION, "name":""}, {**DEFINITION,"name":"a"*61},
            {**DEFINITION,"name":"a\nb"}, {**DEFINITION,"cycle_seconds":float("inf")},
            {**DEFINITION,"cycle_seconds":True}, {**DEFINITION,"cycle_seconds":121},
            {**DEFINITION,"frames":[[0,0,0,0],[1,20,0,0],[2,1,0,0]]},
            {**DEFINITION,"frames":[[0,0,0,0],[1,101,0,0],[2,0,0,0]]},
            {**DEFINITION,"frames":[[0,0,0,0],[1,False,0,0],[2,0,0,0]]},
            {**DEFINITION,"frames":[[0,0,0,0],[.1,20,0,0],[2,0,0,0]]},
            {**DEFINITION,"frames":[[0,0,0,0],[1,20,0,0],[1,0,0,0]]},
            {**DEFINITION,"frames":[[0,0,0,0],[2,0,0,0]]*(MAX_FRAMES+1)},
            {**DEFINITION,"limits":[100,100,100]}, {"name":"x"},
        ]
        for p in invalid:
            with self.subTest(p=p), self.assertRaises(ValueError):
                validate_definition(p)

    def test_interpolation(self):
        self.assertEqual(frame_at("custom",.5,(30,10,0), DEFINITION),(15,4,0))
        self.assertEqual(frame_at("custom",2.5,(30,10,0),DEFINITION),(15,4,0))


class LibraryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store=Store()
        self.events=[]
        self.lib=ProgramLibrary(self.store, lambda:self.events.append("changed"))
        await self.lib.load()

    async def test_persistence_duplicate_edit_delete(self):
        id1=await self.lib.save(DEFINITION)
        id2=await self.lib.save(DEFINITION)
        self.assertNotEqual(id1,id2)
        await self.lib.save({**DEFINITION,"name":"Edited"}, id1,1)
        restored=ProgramLibrary(self.store,lambda:None)
        await restored.load()
        self.assertEqual(restored.items[id1]["name"],"Edited")
        self.assertEqual(restored.items[id1]["revision"],2)
        self.assertEqual(restored.items[id2]["revision"],1)
        await restored.delete(id1,2)
        await self.lib.load()
        self.assertEqual(set(self.lib.items),{id2})

    async def test_concurrent_revision_conflict(self):
        id1=await self.lib.save(DEFINITION)
        results=await asyncio.gather(
            self.lib.save({**DEFINITION,"name":"A"},id1,1),
            self.lib.save({**DEFINITION,"name":"B"},id1,1),
            return_exceptions=True
        )
        self.assertEqual(sum(isinstance(r,ValueError) for r in results),1)
        self.assertEqual(self.lib.items[id1]["revision"],2)
        with self.assertRaises(ValueError):
            await self.lib.delete(id1,1)

    async def test_failed_save_leaves_state(self):
        id1=await self.lib.save(DEFINITION)
        before=self.lib.items
        self.store.fail=True
        with self.assertRaises(OSError):
            await self.lib.save({**DEFINITION,"name":"X"},id1,1)
        self.assertEqual(self.lib.items,before)
        self.assertEqual(len(self.events),1)

    async def test_limits_and_immutable_builtins(self):
        for _ in range(MAX_PROGRAMS):
            await self.lib.save(DEFINITION)
        with self.assertRaises(ValueError):
            await self.lib.save(DEFINITION)
        with self.assertRaises(ValueError):
            await self.lib.save(DEFINITION,"rolling",1)
        with self.assertRaises(ValueError):
            await self.lib.delete("pulse",1)

    async def test_snapshot_and_explicit_start_only(self):
        clients=[]
        async def connect(cb):
            client=FakeClient(cb);clients.append(client);return client
        controller=Controller(connect,lambda:None)
        try:
            key=await self.lib.save(DEFINITION)
            self.assertEqual(clients,[])
            with self.assertRaises(ControlError):
                await controller.start_program(key,15,(10,0,20),custom_patterns=self.lib.items)
            await controller.connect()
            self.assertIsNotNone(controller.idle_disconnect_at)
            await controller.start_program(key,15,(10,0,20),custom_patterns=self.lib.items)
            self.assertIsNone(controller.idle_disconnect_at)
            snapshot=deepcopy(controller.program.pattern)
            await self.lib.save({**DEFINITION,"frames":[[0,100,100,100],[2,100,100,100]]},key,1)
            await self.lib.delete(key,2)
            self.assertEqual(controller.program.pattern,snapshot)
            await asyncio.sleep(.3)
            self.assertTrue(all(p[2]<=encode_level(10) and p[3]==0 and p[4]<=encode_level(20) for p in clients[0].writes))
            await controller.stop_all()
            self.assertTrue(controller.connected)
            self.assertEqual(controller.levels,OFF)
            self.assertIsNotNone(controller.idle_disconnect_at)
            await controller.set_level(0,1)
            self.assertIsNone(controller.idle_disconnect_at)
            await controller.set_level(0,0)
            self.assertIsNotNone(controller.idle_disconnect_at)
        finally:
            await controller.close()
            self.assertIsNone(controller.idle_disconnect_at)
            if controller._program_tasks:
                await asyncio.gather(*controller._program_tasks,return_exceptions=True)
