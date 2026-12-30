"""Original looping patterns; values are percentages of user-selected limits."""
import asyncio
from dataclasses import dataclass, field
from math import isfinite

from .protocol import OFF, validate_level

FRAME_INTERVAL = 0.25
MIN_DURATION_SECONDS = 15
MAX_DURATION_SECONDS = 900

# Each frame contains seconds from the start of a cycle, then three relative
# levels. The last frame matches the first for continuous looping.
PRESETS = {
    "rolling": {
        "name": "Rolling wave", "cycle_seconds": 12,
        "frames": [
            [0, 20, 55, 90], [2, 55, 90, 55], [4, 90, 55, 20],
            [6, 55, 20, 55], [8, 20, 55, 90], [10, 5, 85, 55],
            [12, 20, 55, 90],
        ],
    },
    "alternating": {
        "name": "Alternating", "cycle_seconds": 9,
        "frames": [
            [0, 0, 0, 0], [1.5, 100, 0, 0], [3, 0, 0, 0],
            [4.5, 0, 100, 0], [6, 0, 0, 0], [7.5, 0, 0, 100],
            [9, 0, 0, 0],
        ],
    },
    "pulse": {
        "name": "Pulse", "cycle_seconds": 4,
        "frames": [
            [0, 0, 10, 0], [0.75, 90, 100, 65], [1.5, 25, 35, 10],
            [2.25, 80, 60, 100], [3, 20, 10, 25], [4, 0, 10, 0],
        ],
    },
    "build": {
        "name": "Build and release", "cycle_seconds": 16,
        "frames": [
            [0, 0, 0, 0], [3, 25, 15, 10], [6, 50, 40, 30],
            [9, 75, 65, 60], [12, 100, 90, 100], [14, 45, 35, 50],
            [16, 0, 0, 0],
        ],
    },
}


def validate_program(preset: str, duration_seconds: int, limits: tuple[int, int, int], patterns=None):
    if preset not in (PRESETS if patterns is None else patterns):
        raise ValueError("Unknown J-Paean program")
    if (
        isinstance(duration_seconds, bool)
        or not isinstance(duration_seconds, (int, float))
        or not isfinite(duration_seconds)
        or int(duration_seconds) != duration_seconds
        or not MIN_DURATION_SECONDS <= duration_seconds <= MAX_DURATION_SECONDS
    ):
        raise ValueError("Duration must be 15–900 seconds")
    if len(limits) != 3:
        raise ValueError("Exactly three channel limits are required")
    checked = tuple(validate_level(level) for level in limits)
    if checked == OFF:
        raise ValueError("Set at least one nonzero channel limit")
    return int(duration_seconds), checked


def frame_at(preset: str, elapsed: float, limits: tuple[int, int, int], pattern=None):
    """Sample all three channels in one atomic, limit-clamped command."""
    pattern = PRESETS[preset] if pattern is None else pattern
    phase = elapsed % pattern["cycle_seconds"]
    frames = pattern["frames"]
    for left, right in zip(frames, frames[1:]):
        if phase < right[0]:
            fraction = (phase - left[0]) / (right[0] - left[0])
            return tuple(
                min(cap, max(0, round(cap * (left[i] + fraction * (right[i] - left[i])) / 100)))
                for i, cap in enumerate(limits, 1)
            )
    raise RuntimeError("Invalid preset cycle")


@dataclass
class ProgramRun:
    preset: str
    duration_seconds: int
    limits: tuple[int, int, int]
    epoch: int
    pattern: dict
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    started_at: float | None = None
