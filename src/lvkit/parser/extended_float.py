"""A flattened extended-precision number as decimal text.

NI's "Flattened Data" page: LabVIEW "stores flattened extended-precision,
floating-point numbers as 16-byte quantities" -- an IEEE 754 binary128 (1 sign bit,
15 exponent bits, 112 fraction bits, big-endian). The text is the shortest decimal
that reads back to the stored 16 bytes, so the file's own digits are kept.
"""

from __future__ import annotations

import math
from decimal import Decimal
from fractions import Fraction

from .shortest_decimal import round_to_grid, shortest_decimal

FRACTION_BITS = 112
EXPONENT_BIAS = 16383
EXPONENT_MASK = 0x7FFF
FRACTION_MASK = (1 << FRACTION_BITS) - 1
_MAX_EXPONENT = 16383
_MIN_EXPONENT = -16382
_LOWEST_STEP_EXPONENT = -16494
# 36 significant digits always read back to a binary128.
_MAX_DIGITS = 36


def _snap_to_binary128(value: Fraction) -> Fraction:
    """``value`` rounded to the nearest binary128 number (a subnormal's spacing
    is the smallest one)."""
    exponent = value.numerator.bit_length() - value.denominator.bit_length()
    if Fraction(2) ** exponent > value:
        exponent -= 1
    step_exponent = max(exponent - FRACTION_BITS, _LOWEST_STEP_EXPONENT)
    return round_to_grid(value, Fraction(2) ** step_exponent)


def binary128_parts(bits: int) -> tuple[bool, int, int]:
    """The sign (True for negative), the biased exponent field and the fraction
    field of the binary128 number ``bits``."""
    return (
        bool(bits >> 127),
        (bits >> FRACTION_BITS) & EXPONENT_MASK,
        bits & FRACTION_MASK,
    )


def binary128_significand(exponent: int, fraction: int) -> tuple[int, int]:
    """A finite binary128 number's whole significand and the power of two it is
    scaled by (``significand * 2 ** scale``), from its exponent and fraction
    fields: a subnormal (exponent field 0) has no leading 1."""
    if exponent == 0:
        return fraction, 1 - EXPONENT_BIAS - FRACTION_BITS
    return fraction | (1 << FRACTION_BITS), exponent - EXPONENT_BIAS - FRACTION_BITS


def binary128_magnitude(exponent: int, fraction: int) -> Fraction:
    """The exact size of a finite binary128 number with these exponent and
    fraction fields."""
    significand, scale = binary128_significand(exponent, fraction)
    return Fraction(significand) * Fraction(2) ** scale


def binary128_bits(value: Decimal) -> int:
    """The 128 bits of the binary128 number nearest ``value`` (a NaN is the quiet
    NaN; a size too large is infinity)."""
    sign = 1 if value.is_signed() else 0
    if value.is_nan():
        return (EXPONENT_MASK << FRACTION_BITS) | (1 << (FRACTION_BITS - 1))
    if value.is_infinite():
        return (sign << 127) | (EXPONENT_MASK << FRACTION_BITS)
    if value == 0:
        return sign << 127
    exact = abs(Fraction(value))
    exponent = exact.numerator.bit_length() - exact.denominator.bit_length()
    if exact < Fraction(2) ** exponent:
        exponent -= 1
    exponent = max(exponent, _MIN_EXPONENT)
    scaled = exact / Fraction(2) ** (exponent - FRACTION_BITS)
    significand = round(scaled)
    if significand >= 1 << (FRACTION_BITS + 1):
        significand >>= 1
        exponent += 1
    if exponent > _MAX_EXPONENT:
        return (sign << 127) | (EXPONENT_MASK << FRACTION_BITS)
    if significand < 1 << FRACTION_BITS:
        biased = 0
    else:
        biased = exponent + EXPONENT_BIAS
    fraction = significand & FRACTION_MASK
    return (sign << 127) | (biased << FRACTION_BITS) | fraction


def format_extended(raw: bytes | memoryview) -> str:
    """The 16 flattened bytes ``raw`` as decimal text: ``inf``, ``-inf``, ``nan``
    (a NaN's payload is not kept), ``0.0``, ``-0.0``, else the shortest decimal
    that reads back to the stored number, written as Python writes a float."""
    negative, exponent, fraction = binary128_parts(int.from_bytes(raw, "big"))
    if exponent == EXPONENT_MASK:
        if fraction:
            return str(math.nan)
        return "-inf" if negative else "inf"
    magnitude = binary128_magnitude(exponent, fraction)
    text = shortest_decimal(magnitude, _snap_to_binary128, _MAX_DIGITS)
    return f"-{text}" if negative else text
