"""A Function descriptor (a connector pane) and the pointer-like descriptors of a
pre-LV9 type pool decode to the types LabVIEW 9+ files give them."""

from __future__ import annotations

import struct

import pytest

from lvkit.models import LVTypeKind
from lvkit.parser.function_type import read_function_body
from lvkit.parser.pool_reader import PoolError
from lvkit.parser.td_pool import RawTD, TdPool

# PicoStatus2.vi (picosdk-ni-labview-examples/shared), DTHP descriptor 21: eight
# slots, the used ones 0 (an output), 4, 5, 6 and 7 (inputs), no thrall lists.
_PICO_STATUS2_FUNCTION = bytes.fromhex(
    "0008 0006 000f 000f 000f 0011 0012 0013 0014"
    " 0600 0060"
    " 0d07 0000 0000 0000 0a00 0800 0800 0a00"
    " 0000"
)

# Queue TestCase/setUp.vi (JKI-VI-Tester/source/Examples), CONP descriptor 8:
# twelve slots, slot 3 following slot 11.
_SETUP_FUNCTION = bytes.fromhex(
    "000c 0003 0004 0004 0005 0004 0004 0004 0004 0006 0004 0004 0007"
    " 0300 0078"
    " 0d08 0000 0000 0d0b 0000 0000 0000 0000 0a00 0000 0000 0a00"
    " 000d"
    " 00 00 00 0c 00 00 00 00 00 00 00 00 00"
)


def _td(type_code: int, body: bytes, label: str | None = None) -> RawTD:
    if label is None:
        return RawTD(type_code, 0x00, body)
    return RawTD(type_code, 0x40, body + bytes([len(label)]) + label.encode())


def _void() -> RawTD:
    return RawTD(0x00, 0x00, b"")


def _pico_pool(function: bytes) -> TdPool:
    tds = [_void() for _ in range(0x15)]
    tds[0x06] = _td(0x21, b"", "error out")
    tds[0x11] = _td(0x03, b"", "error array in")
    tds[0x12] = _td(0x03, b"", "error in 3 (no error)")
    tds[0x13] = _td(0x03, b"", "error in 2 (no error)")
    tds[0x14] = _td(0x03, b"", "error in 1 (no error)")
    tds.append(RawTD(0xF0, 0x00, function))
    return TdPool(tds)


def test_function_decodes_to_its_pane() -> None:
    pool = _pico_pool(_PICO_STATUS2_FUNCTION)
    pane = pool.lvtypes[0x15]
    assert pool.failures == {}
    assert pane.underlying_type == "Function"
    assert pane.pane_pattern == 4800 + (0x0060 >> 3)
    assert pane.pane is not None
    assert [
        (s.index, s.is_output, s.name, s.type.underlying_type, s.wiring_rule)
        for s in pane.pane
    ] == [
        (0, True, "error out", "Boolean", 2),
        (4, False, "error array in", "NumInt32", 2),
        (5, False, "error in 3 (no error)", "NumInt32", 2),
        (6, False, "error in 2 (no error)", "NumInt32", 2),
        (7, False, "error in 1 (no error)", "NumInt32", 2),
    ]


def test_function_reads_thrall_lists() -> None:
    tds = [_void() for _ in range(8)]
    tds[3] = _td(0x21, b"", "reference in")
    tds[5] = _td(0x21, b"", "reference out")
    tds[6] = _td(0x21, b"", "status")
    tds[7] = _td(0x21, b"", "done")
    tds.append(RawTD(0xF0, 0x00, _SETUP_FUNCTION))
    pool = TdPool(tds)
    pane = pool.lvtypes[8].pane
    assert pool.failures == {}
    assert pane is not None
    assert [(s.index, s.is_output, s.name, s.follows, s.wiring_rule) for s in pane] == [
        (0, True, "reference in", (), 2),
        (3, True, "reference out", (11,), 2),
        (8, False, "status", (), 2),
        (11, False, "done", (), 2),
    ]


def test_function_one_byte_short_is_unreadable() -> None:
    pool = _pico_pool(_PICO_STATUS2_FUNCTION[:-1])
    assert 0x15 in pool.failures
    assert pool.lvtypes[0x15].unreadable is not None
    with pytest.raises(PoolError):
        read_function_body(_PICO_STATUS2_FUNCTION[:-1])


def test_function_with_a_byte_too_many_is_unreadable() -> None:
    pool = _pico_pool(_PICO_STATUS2_FUNCTION + b"\x00")
    assert 0x15 in pool.failures


def test_function_ended_inside_a_thrall_list_is_unreadable() -> None:
    with pytest.raises(PoolError):
        read_function_body(_SETUP_FUNCTION[:-1])


def test_pointer_to_reads_as_its_plain_kind() -> None:
    # PicoScope5000ExampleETSBlock.vi (picosdk-ni-labview-examples/ps5000/
    # 64-bit-examples), DTHP descriptor 54: a pointer to descriptor 4.
    tds = [_void() for _ in range(5)]
    tds.append(RawTD(0x83, 0x00, struct.pack(">H", 4)))
    pool = TdPool(tds)
    assert pool.failures == {}
    assert pool.lvtypes[5].kind == LVTypeKind.PRIMITIVE
    assert pool.lvtypes[5].underlying_type == "PtrTo"


def test_pointer_to_an_unlisted_descriptor_is_unreadable() -> None:
    pool = TdPool([RawTD(0x83, 0x00, struct.pack(">H", 4))])
    assert 0 in pool.failures


def test_other_pointer_like_kinds_read_as_their_plain_kind() -> None:
    array_body = struct.pack(">HIH", 1, 0xFFFFFFFF, 0)
    tds = [
        _void(),
        RawTD(0x62, 0x00, struct.pack(">H", 0)),  # VoidBlock
        RawTD(0xF2, 0x00, struct.pack(">I", 8)),  # PolyVI
        RawTD(0x41, 0x00, array_body),  # ArrayDataPtr
        RawTD(0x4F, 0x00, array_body),  # SubArray
    ]
    pool = TdPool(tds)
    assert pool.failures == {}
    assert [lv.underlying_type for lv in pool.lvtypes[1:]] == [
        "VoidBlock",
        "PolyVI",
        "ArrayDataPtr",
        "SubArray",
    ]
    assert pool.lvtypes[4].kind == LVTypeKind.ARRAY
    assert pool.lvtypes[3].kind == LVTypeKind.PRIMITIVE
