"""pylabview patch (13): an extended-precision (EXT) number reads as the value it
stores, and the text pylabview writes for it reads back to the same 16 bytes
through lvkit's own DataFill reader."""

from __future__ import annotations

import io
from decimal import Decimal

import pytest
from pylabview import LVdatafill, LVdatatype, LVmisc  # type: ignore[import-untyped]

import lvkit.extractor  # noqa: F401  (installs the pylabview patches)
from lvkit.parser.data_fill import _extended_bytes

_EXT = LVdatatype.TD_FULL_TYPE.NumFloatExt


def _bits(sign: int, exponent: int, fraction: int) -> bytes:
    return ((sign << 127) | (exponent << 112) | fraction).to_bytes(16, "big")


_NAN_BITS = _bits(0, 0x7FFF, 1 << 111)
_NAN_PAYLOAD = _bits(1, 0x7FFF, (1 << 111) | 0x1234)

_CASES = {
    "+0": (bytes(16), Decimal("0"), "0"),
    "-0": (_bits(1, 0, 0), Decimal("-0"), "-0"),
    "+Inf": (_bits(0, 0x7FFF, 0), Decimal("Infinity"), "Infinity"),
    "-Inf": (_bits(1, 0x7FFF, 0), Decimal("-Infinity"), "-Infinity"),
    "1.0": (_bits(0, 0x3FFF, 0), Decimal("1"), None),
    "-1.5": (_bits(1, 0x3FFF, 1 << 111), Decimal("-1.5"), None),
    "subnormal": (_bits(0, 0, 5), None, None),
    "-subnormal": (_bits(1, 0, 1 << 100), None, None),
}


@pytest.mark.parametrize("name", _CASES)
def test_read_and_written_text_round_trip(name: str) -> None:
    raw, expected, text = _CASES[name]
    value = LVmisc.readQuadFloat(io.BytesIO(raw))
    if expected is not None:
        assert value == expected
        assert value.is_signed() == expected.is_signed()
    written = LVdatatype.numericToStringSimple(value, _EXT)
    if text is not None:
        assert written == text
    assert _extended_bytes(written) == raw
    unequivocal = LVdatatype.numericToStringUnequivocal(value, _EXT)
    assert _extended_bytes(unequivocal) == raw
    back = LVdatatype.stringUnequivocalToNumeric(unequivocal, _EXT)
    assert back == value


@pytest.mark.parametrize("raw", [_NAN_BITS, _NAN_PAYLOAD])
def test_nan_keeps_its_bits(raw: bytes) -> None:
    value = LVmisc.readQuadFloat(io.BytesIO(raw))
    assert value.is_nan()
    text = LVdatatype.numericToStringUnequivocal(value, _EXT)
    assert text.startswith("nan (0x")
    assert _extended_bytes(text) == raw
    back = LVdatatype.stringUnequivocalToNumeric(text, _EXT)
    assert back.is_nan()
    assert _extended_bytes(LVdatatype.numericToStringUnequivocal(back, _EXT)) == raw


def test_data_fill_writes_each_special_value() -> None:
    assert LVdatafill.readQuadFloat is LVmisc.readQuadFloat
    assert LVdatatype.readQuadFloat is LVmisc.readQuadFloat
    for raw in (bytes(16), _bits(1, 0, 0), _bits(0, 0x7FFF, 0), _NAN_PAYLOAD):
        value = LVdatafill.readQuadFloat(io.BytesIO(raw))
        text = (
            LVdatatype.numericToStringUnequivocal(value, _EXT)
            if value.is_nan()
            else LVdatatype.numericToStringSimple(value, _EXT)
        )
        assert _extended_bytes(text) == raw
