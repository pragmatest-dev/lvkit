"""The two pieces every TypeDesc body reader shares: the variable-size integer
and the error a descriptor that does not follow its layout raises."""

from __future__ import annotations


def read_var_size(data: bytes | memoryview, pos: int) -> tuple[int, int] | None:
    """A 16-bit value, or a 32-bit one when the first bit is set (the high bit is
    not part of the value). Returns ``(value, next position)``."""
    if pos + 2 > len(data):
        return None
    value = int.from_bytes(data[pos : pos + 2], "big")
    if value & 0x8000:
        if pos + 4 > len(data):
            return None
        return ((value & 0x7FFF) << 16) | int.from_bytes(
            data[pos + 2 : pos + 4], "big"
        ), pos + 4
    return value, pos + 2


class PoolError(Exception):
    """A descriptor that does not follow its type's layout; the message says how."""
