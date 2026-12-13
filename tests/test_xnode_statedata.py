# ruff: noqa: E501 -- the fixed corpus VI paths are long literals
"""An FPGA XNode's names, decoded from its ``<StateData>`` by field.

Synthetic blobs pin each field's reading; ``tests/data/fpga_xnode_state.json``
holds real ``<StateData>`` bytes of one node per kind (from the public sample
VIs the corpus tests name) with the names each must give.
"""

from __future__ import annotations

import json
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from lvkit.cache_paths import LibraryRoots
from lvkit.extractor import resolve_extracted
from lvkit.parser.node_types import (
    XNodeHandler,
    _xnode_class_method_name,
    _xnode_state_method_name,
)
from lvkit.parser.utils import decode_hex_ascii
from lvkit.parser.xnode_state import (
    decode_names,
    filtered_texts,
    header_label,
    read_labels,
    read_texts,
    strip_guid,
)
from tests.conftest import SAMPLES_ROOT

_REAL = json.loads(
    (Path(__file__).parent / "data" / "fpga_xnode_state.json").read_text()
)


def _pack(s: str) -> bytes:
    data = s.encode("utf-8")
    return struct.pack(">I", len(data)) + data


def _label(text: str, rect: tuple[int, int, int, int], space: bool = True) -> bytes:
    """A label record: length, rect, kind 2, text, ff ff ff fe."""
    return (
        struct.pack(">I", len(text))
        + struct.pack(">4H", *rect)
        + struct.pack(">I", 2)
        + text.encode()
        + (b"\x20" if space else b"")
        + b"\xff\xff\xff\xfe"
    )


def _hex(*parts: bytes) -> str:
    return b"".join(parts).hex()


def test_method_name_is_the_first_string():
    blob = _hex(_pack("Run"), b"\x00\x01\x02\x03", _pack("Configure FIFO"))
    assert _xnode_state_method_name(blob) == "Run"


def test_method_name_absent_or_not_text_is_empty():
    assert _xnode_state_method_name(None) == ""
    assert _xnode_state_method_name("") == ""
    assert _xnode_state_method_name(_hex(b"\x00\x00\x00\x03\xff\xfe\xfd")) == ""


def test_label_record_is_read_whole():
    # The label's own `2` followed by "Me" must not read as a 2-byte string.
    raw = b"\x00" * 8 + _label("Method", (18, 21, 33, 63), space=False) + b"\x00" * 8
    labels = read_labels(raw)
    assert [(lab.text, lab.rect) for lab in labels] == [("Method", (18, 21, 33, 63))]
    assert read_texts(raw, labels) == []


def test_label_with_trailing_space_byte():
    raw = _label("FIFO In", (2, 31, 17, 90)) + b"\x00" * 4
    assert [lab.text for lab in read_labels(raw)] == ["FIFO In"]


def test_not_a_label_without_the_tail():
    raw = (
        struct.pack(">I", 3)
        + struct.pack(">4H", 1, 2, 3, 4)
        + b"\0\0\0\2abc"
        + b"\0" * 8
    )
    assert read_labels(raw) == []


def test_header_label_is_the_one_in_the_reference_band():
    raw = _label("Header", (2, 31, 17, 90)) + _label("Method", (18, 21, 33, 63))
    labels = read_labels(raw)
    assert header_label(labels, 9).text == "Header"  # type: ignore[union-attr]
    assert header_label(labels[1:], 9) is None
    assert header_label(labels, None) is None


def test_texts_are_read_left_to_right_without_overlap():
    raw = _pack("Element") + b"\x00\x00\x00\x02" + _pack("Timeout")
    assert [t.text for t in read_texts(raw, [])] == ["Element", "Timeout"]


def test_leading_name_is_the_resource_and_its_guid_is_dropped():
    raw = _pack("Mod4.{305F45FE-A073-4761-80F9-BAED2D98EABE}") + b"\0" * 6
    assert decode_names(raw, 9, [], []).resource_name == "Mod4"


def test_no_leading_text_means_no_resource():
    raw = b"\x00" * 8 + _pack("Element") + b"\x00" * 4 + _pack("Element")
    assert decode_names(raw, 9, [], []).resource_name == ""


def test_names_recorded_twice_are_rows_once_each():
    raw = (
        b"\x00" * 8
        + _pack("Antenna Status")
        + b"\xff" * 6
        + _pack("Antenna Status")
        + b"\x00" * 4
        + _pack("Longitude")
        + b"\x00" * 4
        + _pack("Longitude (°)")
    )
    assert decode_names(raw, 9, ["0"], ["0"]).row_names == [
        "Antenna Status",
        "Longitude (°)",
    ]


def test_a_guid_name_recorded_once_is_a_row():
    raw = b"\x00" * 8 + _pack("TTL-out2.{A117026A-AD51-4C63-8341-085C842E9D22}")
    assert decode_names(raw, 24, ["0"], ["0"]).row_names == ["TTL-out2"]


def test_rows_follow_the_terminal_ids_after_each_second_copy():
    # Two items listed DIO12, DIO13; the second copies carry the terminal ids
    # '0' and '1' (u32 length, id) and list them DIO13 first.
    def item(name: str, tail: bytes) -> bytes:
        return _pack(name + ".{AB-12}") + tail

    raw = (
        b"\0" * 8
        + item("DIO12", b"\0\0\0\1" + b"6")
        + item("DIO13", b"\0\0\0\1" + b"7")
        + item("DIO13", b"\0\0\0\0" + b"\0\0\0\1" + b"0" + b"\x15")
        + item("DIO12", b"\0\0\0\0" + b"\0\0\0\1" + b"1" + b"\x15")
    )
    assert decode_names(raw, 24, ["0", "1"], ["0", "1"]).row_names == ["DIO13", "DIO12"]


def test_strip_guid():
    assert strip_guid("Mod4.{305F45FE-A073-4761-80F9-BAED2D98EABE}") == "Mod4"
    assert strip_guid("Antenna Status") == "Antenna Status"


def test_class_method_name_is_the_class_names_last_word_when_recorded():
    assert _xnode_class_method_name("FIFO Write", ["Element", "Write"]) == "Write"
    assert _xnode_class_method_name("FIFO Write", ["Element"]) == ""
    assert _xnode_class_method_name("Open FPGA VI Reference", ["RIO0"]) == ""
    assert _xnode_class_method_name("xNode", []) == ""


@pytest.mark.parametrize(
    "case", _REAL, ids=lambda c: f"{c['kind']}-{c['vi']}-{c['uid']}"
)
def test_real_state_data_names(case):
    raw = bytes.fromhex(case["state_data"])
    names = decode_names(
        raw,
        case["reference_band_bottom"],
        case["unnamed_terminal_ids"],
        case["terminal_ids"],
    )
    assert names.resource_name == case["resource_name"]
    assert names.row_names == case["state_row_names"]
    assert _xnode_class_method_name(case["kind"], names.texts) == case["method_name"]


def _real(kind: str, uid: str, vi: str | None = None) -> dict:
    return next(
        c
        for c in _REAL
        if c["kind"] == kind and c["uid"] == uid and (vi is None or c["vi"] == vi)
    )


def test_register_read_has_no_header():
    # NI's Generate Signal.vi: the Register Read that used to draw "Me".
    assert _real("Register Read", "2204")["resource_name"] == ""


def test_fifo_clear_rows_have_no_fragment():
    assert "Ti" not in _real("FIFO Clear", "5836")["state_row_names"]


def test_stale_header_label_is_not_shown():
    # The label reads "Replay Memory 0" but the node's recorded name is another.
    assert _real("VI-Defined Memory", "2817")["resource_name"] == ""


def test_ellipsised_header_label_reads_the_recorded_name():
    assert (
        _real("VI-Defined Memory", "51613")["resource_name"]
        == "Directional Speed Memory 1"
    )


def test_io_node_rows_follow_the_terminal_ids():
    rows = _real("FPGA I/O Node", "25676")["state_row_names"]
    assert rows[:2] == ["Connector0/DIO16", "Connector0/DIO17"]


@pytest.mark.parametrize("case", _REAL, ids=lambda c: f"{c['kind']}-{c['uid']}")
def test_real_names_have_no_two_letter_fragment(case):
    for name in [case["resource_name"], *case["state_row_names"]]:
        assert len(name) != 2


_CORPUS_VIS = (
    "niveristand-engine-simulation-toolkit-fpga-ip/IP Source/Knock Sensor/Generate Signal.vi",
    "FPGA-Based-Radar-Back-End/FPGA/RADAR (NI 5791 FPGA).vi",
    "FPGA-Based-Radar-Back-End/FPGA/SubVIs/Read FIFO.vi",
    "PLL-on-FPGA/USB7856/FPGA_Main.vi",
    "niveristand-engine-simulation-toolkit-fpga-ip/IP Source/Analog Replay/Analog Replay.vi",
    "niveristand-engine-simulation-toolkit-fpga-ip/IP Source/Analog Replay/Load Analog Replay.vi",
    "niveristand-engine-simulation-toolkit-fpga-ip/IP Source/APU/Create APU Register Bus - Multi FPGA.vi",
    "niveristand-engine-simulation-toolkit-fpga-ip/Testing/Compile Tests/old APU + 4 CAMs.vi",
    "niveristand-engine-simulation-toolkit-fpga-ip/Testing/Compile Tests/old APU + 2 old Data Replay.vi",
    "niveristand-engine-simulation-toolkit-fpga-ip/IP Source/Example/Everything.vi",
)


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi", _CORPUS_VIS)
def test_corpus_fpga_node_names_have_no_fragments(vi: str):
    bd_xml = resolve_extracted(SAMPLES_ROOT / vi, roots=LibraryRoots())[0]
    assert bd_xml is not None
    seen = 0
    for x in ET.parse(bd_xml).getroot().iter("SL__arrayElement"):
        if x.get("class") != "xNode":
            continue
        node = XNodeHandler().parse(x)
        seen += 1
        assert len(node.resource_name) != 2, (node.class_name, node.resource_name)
        for name in node.state_row_names:
            assert len(name) != 2, (node.class_name, name)
        terminal_names = {
            decode_hex_ascii(t.findtext("englishName"))
            for t in x.iter("dco")
            if t.get("class") == "xTunnel"
        }
        assert not node.resource_name or node.resource_name not in terminal_names
    assert seen


def _descriptor(xml: str) -> bytes:
    data = xml.encode()
    return struct.pack(">H", len(data)) + data


def test_reference_record_is_found_by_its_descriptor_not_by_its_words():
    # id, protocol name, u16-counted descriptor, type name: the protocol name
    # and type name are arbitrary here; the id is dropped as a terminal's id.
    raw = (
        _pack("Element")
        + b"\0" * 4
        + _pack("link a")
        + _pack("proto x")
        + _descriptor("<Interface></Interface>")
        + _pack("kind y")
        + _pack("Timeout")
    )
    texts = read_texts(raw, [])
    assert filtered_texts(texts, ["link a"]) == ["Element", "Timeout"]
    # not a terminal's id: it is a name and stays
    assert filtered_texts(texts, []) == ["Element", "link a", "Timeout"]


def test_a_name_that_reads_ref_in_stays_when_no_descriptor_follows():
    raw = _pack("ref in") + b"\0" * 4 + _pack("Element")
    assert filtered_texts(read_texts(raw, []), ["ref in"]) == ["ref in", "Element"]
