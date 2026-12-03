"""Fixed-point numbers: the type a descriptor stores and the value it flattens to.

A fixed-point descriptor stores its encoding (signed or unsigned), its word length in
bits and its integer word length, then three ranges (the minimum, the maximum and
the delta). A value is flattened as one 8-byte big-endian integer ``n`` for a word of
up to 64 bits; the number is ``n * 2**-(word length - integer word length)``.
"""

from __future__ import annotations

from dataclasses import replace
from fractions import Fraction

from lvkit.models import FixedPointFormat, LVType, LVTypeKind, UnreadFixedPoint

from .shortest_decimal import round_to_grid, shortest_decimal

FIXED_POINT_TYPE_NAME = "FixedPoint"
_VALUE_BYTES = 8
_MAX_WORD_BITS = 8 * _VALUE_BYTES
_MAX_DIGITS = 100
_SIGNED_ENCODING = 1


def fixed_point_type(
    *,
    encoding: int,
    word_bits: int,
    integer_bits_stored: int,
    minimum_sign: int | None,
) -> LVType:
    """The type of a fixed-point descriptor. ``encoding`` is its data encoding bit
    (1 for signed), ``integer_bits_stored`` its integer word length as the file
    stores it (a 32-bit two's complement), and ``minimum_sign`` the sign property of
    its stored minimum range (1 when the minimum is negative), None when the
    descriptor stores no range properties. A descriptor whose encoding contradicts
    its minimum is an unreadable type that says so."""
    base = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=FIXED_POINT_TYPE_NAME)
    signed = encoding == _SIGNED_ENCODING
    if minimum_sign is not None and bool(minimum_sign) != signed:
        return replace(
            base,
            unreadable=(
                "its fixed-point encoding is "
                f"{'signed' if signed else 'unsigned'} but its stored minimum is "
                f"{'negative' if minimum_sign else 'not negative'}"
            ),
        )
    integer_bits = (
        integer_bits_stored - (1 << 32)
        if integer_bits_stored >= 1 << 31
        else integer_bits_stored
    )
    return replace(base, fixed_point=FixedPointFormat(signed, word_bits, integer_bits))


def decode_fixed_point(
    data: bytes | memoryview, fixed_point: FixedPointFormat
) -> tuple[str | None, int, object]:
    """The fixed-point number at the start of ``data`` as ``(text, bytes read,
    value)``: the shortest decimal that reads back to the stored integer. A word
    wider than 64 bits has no known extent (nothing is read). An integer outside
    the range the word holds is read past as an ``UnreadFixedPoint``: the file
    stores no example of a value stored word-masked rather than sign-extended, so
    the bytes cannot say which number it is."""
    if fixed_point.word_bits > _MAX_WORD_BITS or len(data) < _VALUE_BYTES:
        return None, 0, None
    word = fixed_point.word_bits
    number = int.from_bytes(data[:_VALUE_BYTES], "big", signed=fixed_point.signed)
    low = -(1 << (word - 1)) if fixed_point.signed else 0
    high = (1 << (word - 1)) - 1 if fixed_point.signed else (1 << word) - 1
    if not low <= number <= high:
        unread = UnreadFixedPoint(
            f"the stored integer {number} is outside the {word}-bit range of its type"
        )
        return str(unread), _VALUE_BYTES, unread
    step = Fraction(2) ** -fixed_point.fraction_bits
    magnitude = abs(number) * step
    text = shortest_decimal(
        magnitude, lambda value: round_to_grid(value, step), _MAX_DIGITS
    )
    if number < 0:
        text = f"-{text}"
    return text, _VALUE_BYTES, text
