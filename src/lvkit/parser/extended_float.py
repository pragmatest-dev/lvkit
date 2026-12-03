"""A flattened extended-precision number as decimal text.

NI's "Flattened Data" page: LabVIEW "stores flattened extended-precision,
floating-point numbers as 16-byte quantities" -- an IEEE 754 binary128 (1 sign bit,
15 exponent bits, 112 fraction bits, big-endian). The text is the shortest decimal
that reads back to the stored 16 bytes, so the file's own digits are kept.
"""

from __future__ import annotations

import math
from fractions import Fraction

from .shortest_decimal import round_to_grid, shortest_decimal

_FRACTION_BITS = 112
_EXPONENT_BIAS = 16383
_LOWEST_STEP_EXPONENT = -16494
# 36 significant digits always read back to a binary128.
_MAX_DIGITS = 36


def _snap_to_binary128(value: Fraction) -> Fraction:
    """``value`` rounded to the nearest binary128 number (a subnormal's spacing
    is the smallest one)."""
    exponent = value.numerator.bit_length() - value.denominator.bit_length()
    if Fraction(2) ** exponent > value:
        exponent -= 1
    step_exponent = max(exponent - _FRACTION_BITS, _LOWEST_STEP_EXPONENT)
    return round_to_grid(value, Fraction(2) ** step_exponent)


def format_extended(raw: bytes | memoryview) -> str:
    """The 16 flattened bytes ``raw`` as decimal text: ``inf``, ``-inf``, ``nan``
    (a NaN's payload is not kept), ``0.0``, ``-0.0``, else the shortest decimal
    that reads back to the stored number, written as Python writes a float."""
    bits = int.from_bytes(raw, "big")
    negative = bool(bits >> 127)
    exponent = (bits >> _FRACTION_BITS) & 0x7FFF
    fraction = bits & ((1 << _FRACTION_BITS) - 1)
    if exponent == 0x7FFF:
        if fraction:
            return str(math.nan)
        return "-inf" if negative else "inf"
    if exponent == 0:
        magnitude = Fraction(fraction, 1 << _FRACTION_BITS) * Fraction(2) ** (
            1 - _EXPONENT_BIAS
        )
    else:
        magnitude = (1 + Fraction(fraction, 1 << _FRACTION_BITS)) * Fraction(2) ** (
            exponent - _EXPONENT_BIAS
        )
    text = shortest_decimal(magnitude, _snap_to_binary128, _MAX_DIGITS)
    return f"-{text}" if negative else text
