"""J-Paean wire format; no Home Assistant dependencies."""
from math import isfinite

OFF = (0, 0, 0)
MIN_ACTIVE = 66
MAX_ACTIVE = 255


def validate_level(value: float) -> int:
    """Accept only whole-number percentages in the published range."""
    if isinstance(value, bool) or not isfinite(value) or not 0 <= value <= 100 or value != int(value):
        raise ValueError("Expected an integer percentage from 0 to 100")
    return int(value)


def encode_level(value: int) -> int:
    """Map 0 to off and 1–100 to 66–255 (provisional linear scale)."""
    value = validate_level(value)
    return 0 if value == 0 else MIN_ACTIVE + ((value - 1) * (MAX_ACTIVE - MIN_ACTIVE) + 49) // 99


def encode_command(levels: tuple[int, int, int]) -> bytes:
    """Encode a complete three-channel state."""
    if len(levels) != 3:
        raise ValueError("Exactly three channel levels are required")
    return bytes((0xA0, 0x03, *(encode_level(level) for level in levels), 0x00, 0xAA))
