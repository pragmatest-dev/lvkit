"""The ``BDHc`` / ``FPHc`` ("binary format 3") heap decoder, on real and
synthetic blocks (no corpus)."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from pylabview.LVblock import HeapVerc  # type: ignore[import-untyped]
from pylabview.LVheap import OBJ_FIELD_TAGS  # type: ignore[import-untyped]

import lvkit._pylabview_patches  # noqa: F401  (imports pylabview quietly first)
from lvkit._pylabview_heap_format3 import (
    decode_heap_format3,
    heap_format3_to_format2,
    install_heap_format3,
)

# Inflated BDHc and FPHc of labview_book/code/Style_and_Optimization/项目浏览器/
# 自定义普通控件.ctl (the smallest corpus file; each data block is 28 / 56 bytes).
_BDHC = bytes.fromhex(
    "00000070101802fe007efd10f502fe001bf8114e01fb0000094e10c301fb0001101902fe00"
    "1dfd112b01fb0000092b042d250601081908c3110801fb00000908842800ffffff24720108"
    "f504d6044c249a1f0818000100030000000000000000000000000000000000000000000000"
    "000000001c"
)
_FPHC = bytes.fromhex(
    "00000205101802fe007ef810f502fe004cfd64cb010000042d105501fb0000085510db02fe"
    "011cfd64cb260834448900f0042d10e101fb0006101902fe000afd64cb17114a24df1024af"
    "1c248905042d108d01fe0258241ff7088d846f01000000842801000000112d01fe00014421"
    "04048422b4b0b8f1842401000000092d0819101902fe0009f844cb0d7624df2724af1c4489"
    "00c2042d108d01fe0258241f00088d842800b3b3b30819101902fe0009f844cb0d7624df26"
    "24af1c248938042d108d01fe0258241f00088d842800b3b3b30819101902fe0009f844cb1d"
    "7724df2c24af1c24890a042d108d01fe0258441ffe93088d846f00b3b3b3842800b3b3b308"
    "19101902fe0009f844cb107324df1c248978042d108d01fe0258441ffd40088d846f00b3b3"
    "b3842800b3b3b30819101902fe0068f824df42081908e164da050d5184b700010001045f11"
    "4e01fb0000094e108d01fe0258241f00088d08db104502fe007ff8444312c0050d251c0710"
    "4901fb0001101901fe01f40422081908490845109d02fe0101f8089d08f504d6044c84d000"
    "94013a249a1f0818000800000000000000000001002e000001ba026a000200000000000f00"
    "1b0000025901a9001101a900000011025901a90259001100110000000001a9025900000000"
    "01a9025900000000002000200000000000200020002e000001ba026a000000000000000000"
    "000066"
)

# The same tree as a format 2 stream: every uid inline, every rect as
# (top, left, bottom, right).
_BDHB_STREAM = bytes.fromhex(
    "00000071101802fe007efd000210f502fe001bfd0003114e01fb0000094e10c301fb000110"
    "1902fe001dfd0007112b01fb0000092bc42d080000000000000000250601081908c3110801"
    "fb00000908842800ffffff24720108f5c4d6080000000000000000c44c0800000000000000"
    "00249a1f0818"
)


def test_bdhc_uids() -> None:
    nodes = decode_heap_format3(_BDHC)
    assert len(nodes) == 21
    assert [n.uid for n in nodes if n.uid is not None] == [2, 3, 7]
    assert [n.tag_id for n in nodes[:3]] == [-7, 214, 303]


def test_bdhc_reencodes_as_format2() -> None:
    assert heap_format3_to_format2(_BDHC) == _BDHB_STREAM


def test_fphc_uids_and_rects() -> None:
    nodes = decode_heap_format3(_FPHC)
    assert len(nodes) == 104
    assert [n.uid for n in nodes if n.uid is not None] == [
        1, 10, 12, 15, 16, 17, 18, 19, 20, 21, 22,
    ]  # fmt: skip
    rects = [n.content.hex() for n in nodes if n.size == 6]
    assert rects[:4] == [
        "0000000000000000",
        "002e000001e8026a",  # (top, left, height, width) 0,46,488,618 -> b form
        "00000000000f001b",
        "0000025901a9026a",
    ]
    assert len(rects) == 12


def _block(tree: bytes, data: bytes) -> bytes:
    content_len = 4 + len(tree) + len(data)
    return (
        content_len.to_bytes(4, "big")
        + tree
        + data
        + len(data).to_bytes(4, "big")
    )


# A container (tag 5) with a uid attribute and a null reference attribute (-7,
# stored inline as 0), then its closing tag.
_ESCAPE_TREE = bytes.fromhex("1024" "02" "fd" "f9" "0000" "0824")


def test_uid_s32_escape() -> None:
    data = bytes.fromhex("8000" "00011170")  # delta 70000 after the 0x8000 escape
    block = _block(_ESCAPE_TREE, data)
    assert decode_heap_format3(block)[0].uid == 70001
    assert heap_format3_to_format2(block) == bytes.fromhex(
        "0000000f" "1024" "02" "fd" "8000" "00011171" "f9" "0000" "0824"
    )


def test_null_reference_stays_zero() -> None:
    data = bytes.fromhex("0000")  # delta 0 -> uid 1
    nodes = decode_heap_format3(_block(_ESCAPE_TREE, data))
    assert nodes[0].uid == 1
    assert nodes[0].attributes[-7] == 0


def _type_id_leaf(delta: bytes) -> bytes:
    raw_tag = OBJ_FIELD_TAGS.OF__typeDesc.value + 31
    first = (len(delta) << 5) | (1 << 2) | (raw_tag >> 8)
    return bytes([first, raw_tag & 255]) + delta


def test_type_ids_are_deltas_on_one_chain() -> None:
    tree = b"".join(
        _type_id_leaf(delta)
        for delta in (b"\x00", b"\x00", b"\x04", bytes.fromhex("008b"))
    )
    nodes = decode_heap_format3(_block(tree, b""))
    assert [int.from_bytes(n.content, "big", signed=True) for n in nodes] == [
        1,
        2,
        7,
        147,
    ]
    # 147 needs two bytes: one signed byte would read -109.
    assert nodes[3].content == bytes.fromhex("0093")
    assert nodes[3].size == 2


def test_a_corrupt_block_warns_and_is_stored_raw(
    capsys: pytest.CaptureFixture[str],
) -> None:
    install_heap_format3()
    section = SimpleNamespace(storage_format="xml", content=None, objects=[])
    block = SimpleNamespace(
        vi=SimpleNamespace(src_fname="bad.vi"),
        ident=b"BDHc",
        sections={0: section},
    )
    corrupt = b"\x00\x00\x00\x70\xff\xff\xff"
    HeapVerc.parseRSRCSectionData(block, 0, io.BytesIO(corrupt))
    err = capsys.readouterr().err
    assert "bad.vi: Warning: Block b'BDHc' section 0 could not be decoded" in err
    assert section.storage_format == "raw"
