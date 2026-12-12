"""The function written into generated code to read a flattened extended-precision
number (``flat_tables.EXTENDED_UNFLATTEN``) agrees with ``extended_float``."""

from __future__ import annotations

import math
import struct
from typing import Any

import pytest

from lvkit.codegen.flat_tables import EXTENDED_UNFLATTEN
from lvkit.parser.extended_float import (
    binary128_magnitude,
    binary128_parts,
    format_extended,
)


def _bits(sign: int, exponent: int, fraction: int) -> bytes:
    return ((sign << 127) | (exponent << 112) | fraction).to_bytes(16, "big")


@pytest.fixture(scope="module")
def generated_reader() -> Any:
    namespace: dict[str, Any] = {"struct": struct, "math": math}
    exec(EXTENDED_UNFLATTEN.format(name="read"), namespace)
    return namespace["read"]


_CASES = {
    "+0": _bits(0, 0, 0),
    "-0": _bits(1, 0, 0),
    "1.0": _bits(0, 0x3FFF, 0),
    "-1.5": _bits(1, 0x3FFF, 1 << 111),
    "smallest subnormal": _bits(0, 0, 1),
    "+Inf": _bits(0, 0x7FFF, 0),
    "-Inf": _bits(1, 0x7FFF, 0),
    "NaN": _bits(0, 0x7FFF, 1 << 111),
    "largest": _bits(0, 0x7FFE, (1 << 112) - 1),
    "smallest normal": _bits(0, 1, 0),
}


@pytest.mark.parametrize("name", _CASES)
def test_generated_reader_agrees_with_extended_float(
    generated_reader: Any, name: str
) -> None:
    raw = _CASES[name]
    value, pos = generated_reader(b"\x00" + raw, 1)
    expected = float(format_extended(raw))
    assert pos == 17
    if math.isnan(expected):
        assert math.isnan(value)
    else:
        assert value == expected
        assert math.copysign(1.0, value) == math.copysign(1.0, expected)


def test_generated_reader_rounds_a_double_subnormal_once(
    generated_reader: Any,
) -> None:
    # A size in the range of double subnormals: rounding to a 53-bit double
    # first and again to the subnormal spacing gives a neighbouring double.
    raw = bytes.fromhex("3bffc386cd613e30d8f16adf91b70000")
    negative, exponent, fraction = binary128_parts(int.from_bytes(raw, "big"))
    assert not negative
    value, _ = generated_reader(raw, 0)
    assert value == float(binary128_magnitude(exponent, fraction))
