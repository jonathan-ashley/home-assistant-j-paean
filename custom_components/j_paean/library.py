"""Validated, device-scoped custom programs; never invokes Bluetooth."""
import asyncio
from copy import deepcopy
from math import isfinite
from uuid import uuid4

MAX_PROGRAMS = 24
MAX_FRAMES = 49
MAX_CYCLE_SECONDS = 120
MIN_CYCLE_SECONDS = 1


def _number(value, minimum, maximum, *, step=1):
    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not minimum <= value <= maximum or not isfinite(value)
        or round(value / step) * step != value
    ):
        raise ValueError(f"Expected a value from {minimum} to {maximum} in steps of {step}")
    return value


def validate_definition(definition):
    """Return an independent, bounded, canonical program definition."""
    if not isinstance(definition, dict) or set(definition) != {"name", "cycle_seconds", "frames"}:
        raise ValueError("Program must contain name, cycle_seconds and frames")
    name = definition["name"]
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError("Enter a program name of 1–60 characters")
    cycle = _number(definition["cycle_seconds"], MIN_CYCLE_SECONDS, MAX_CYCLE_SECONDS, step=0.25)
    frames = definition["frames"]
    if not isinstance(frames, list) or not 2 <= len(frames) <= MAX_FRAMES:
        raise ValueError(f"Enter 2–{MAX_FRAMES} time points")
    checked = []
    for row in frames:
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError("Every point needs a time and three channel levels")
        second = _number(row[0], 0, cycle, step=0.25)
        levels = [int(_number(n, 0, 100)) for n in row[1:]]
        if checked and second <= checked[-1][0]:
            raise ValueError("Time points must be strictly increasing")
        checked.append([second, *levels])
    if checked[0][0] != 0 or checked[-1][0] != cycle:
        raise ValueError("The first and last points must be at zero and the cycle end")
    if checked[0][1:] != checked[-1][1:]:
        raise ValueError("Start and end levels must match for continuous looping")
    return {"name": name.strip(), "cycle_seconds": cycle, "frames": checked}


def _revision(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("Expected a positive program revision")
    return value


class ProgramLibrary:
    """Serializes storage writes and detects stale updates from other dashboards."""

    def __init__(self, store, changed):
        self._store = store
        self._changed = changed
        self._lock = asyncio.Lock()
        self._items = {}

    @property
    def items(self):
        return deepcopy(self._items)

    async def load(self):
        data = await self._store.async_load()
        if data is None:
            return
        # Invalid persisted data fails setup rather than silently overwriting it.
        if not isinstance(data, dict) or set(data) != {"programs"}:
            raise ValueError("Invalid saved program library")
        records = data["programs"]
        if not isinstance(records, dict) or len(records) > MAX_PROGRAMS:
            raise ValueError("Invalid saved program library")
        checked = {}
        for key, record in records.items():
            if not isinstance(key, str) or len(key) != 39 or not key.startswith("custom_") or any(c not in "0123456789abcdef" for c in key[7:]):
                raise ValueError("Invalid saved program ID")
            if not isinstance(record, dict) or set(record) != {"name", "cycle_seconds", "frames", "revision"}:
                raise ValueError("Invalid saved program record")
            definition = validate_definition({k: v for k, v in record.items() if k != "revision"})
            checked[key] = {**definition, "revision": _revision(record["revision"])}
        self._items = checked

    async def save(self, definition, program_id=None, expected_revision=None):
        definition = validate_definition(definition)
        async with self._lock:
            if program_id is None:
                if expected_revision is not None:
                    raise ValueError("A new program must not specify a revision")
                if len(self._items) >= MAX_PROGRAMS:
                    raise ValueError(f"Save up to {MAX_PROGRAMS} custom programs")
                program_id = "custom_" + uuid4().hex
                revision = 1
            else:
                current = self._items.get(program_id)
                if current is None or _revision(expected_revision) != current["revision"]:
                    raise ValueError("Program changed or was deleted; reopen it before saving")
                revision = current["revision"] + 1
            next_items = {**self._items, program_id: {**definition, "revision": revision}}
            await self._store.async_save({"programs": deepcopy(next_items)})
            self._items = next_items
            self._changed()
            return program_id

    async def delete(self, program_id, expected_revision):
        async with self._lock:
            current = self._items.get(program_id)
            if current is None or _revision(expected_revision) != current["revision"]:
                raise ValueError("Program changed or was deleted; reopen it before deleting")
            next_items = {key: value for key, value in self._items.items() if key != program_id}
            await self._store.async_save({"programs": deepcopy(next_items)})
            self._items = next_items
            self._changed()
