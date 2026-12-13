# ruff: noqa: E501 -- the fixed corpus VI paths are long literals
"""An FPGA XNode's names, decoded from its ``<StateData>`` by field.

Synthetic blobs pin each field's reading; ``tests/data/fpga_xnode_state.json``
holds real ``<StateData>`` bytes of one node per kind (from the public sample
VIs the corpus tests name) with the names each must give, checked by hand
against NI's own terminal names (FIFO Write: Element, Timeout, Timed Out?,
FIFO In, FIFO Out) and the item records' bytes.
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
    _xnode_saved_values,
    _xnode_terminal_ids,
)
from lvkit.parser.xnode_state import (
    declared_name,
    decode_names,
    field_spans,
    first_unexplained,
    interface_descriptors,
    item_list,
    leading_name,
    method_item,
    read_labels,
    selected_method,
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


def _descriptor(xml: str) -> bytes:
    data = xml.encode()
    return struct.pack(">H", len(data)) + data


def test_label_record_is_read_whole():
    raw = b"\x00" * 8 + _label("Method", (18, 21, 33, 63), space=False) + b"\x00" * 8
    assert [(lab.text, lab.rect) for lab in read_labels(raw)] == [
        ("Method", (18, 21, 33, 63))
    ]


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


def test_leading_name_is_the_resource_and_its_guid_is_dropped():
    raw = _pack("Mod4.{305F45FE-A073-4761-80F9-BAED2D98EABE}") + b"\0" * 6
    assert leading_name(raw).startswith("Mod4.")
    assert decode_names(raw, []).resource_name == "Mod4"


def test_no_leading_text_means_no_resource():
    raw = b"\x00" * 8 + _pack("Element") + b"\x00" * 4 + _pack("Element")
    assert decode_names(raw, []).resource_name == ""
    assert leading_name(b"\x00\x00\x00\x03\xff\xfe\xfd") == ""
    assert leading_name(b"") == ""


def test_a_label_is_never_the_header():
    # A label records what the node last drew; it names nothing.
    raw = b"\x00" * 8 + _label("Header", (2, 31, 17, 90)) + _pack("Header")
    assert decode_names(raw, []).resource_name == ""


def test_item_name_followed_by_its_terminal_id():
    raw = b"\0" * 8 + _pack("Element") + _pack("Write") + b"\x18\x00\x80" + b"\0" * 4
    assert decode_names(raw, ["Write"]).terminal_names == ["Element"]


def test_item_name_with_a_u16_before_the_id():
    raw = b"\0" * 8 + _pack("DIO16.{A117026A-AD51-4C63-8341-085C842E9D22}") + b"\x00\x01" + _pack("0") + b"\x15\0\x80"
    assert decode_names(raw, ["0"]).terminal_names == ["DIO16"]


def test_a_terminal_with_no_record_has_no_name():
    raw = b"\0" * 8 + _pack("Element") + _pack("Write") + b"\x18\x00\x80"
    assert decode_names(raw, ["Write", "Timeout"]).terminal_names == ["Element", ""]


def test_a_name_is_not_taken_from_a_name_that_is_a_prefix():
    # DIO1 and DIO12 are two names; each is bound only by its own record.
    raw = (
        b"\0" * 8
        + _pack("DIO12")
        + b"\x00\x00"
        + _pack("0")
        + b"\x15"
        + _pack("DIO1")
        + b"\x00\x00"
        + _pack("1")
        + b"\x15"
    )
    assert decode_names(raw, ["0", "1"]).terminal_names == ["DIO12", "DIO1"]


def test_a_name_followed_by_a_name_that_is_also_an_id_is_not_its_record():
    # "Element", then the next terminal's own record "Timeout" -> id "Timeout".
    raw = (
        b"\0" * 8
        + _pack("Element")
        + _pack("Write")
        + b"\x18\x00\x80"
        + _pack("Element")
        + _pack("Timeout")
        + _pack("Timeout")
        + b"\x18\x00\x80"
    )
    assert decode_names(raw, ["Write", "Timeout"]).terminal_names == [
        "Element",
        "Timeout",
    ]


def test_two_different_names_for_one_id_bind_nothing():
    raw = (
        b"\0" * 8
        + _pack("Alpha")
        + b"\x00\x00"
        + _pack("0")
        + b"\x15"
        + _pack("Beta")
        + b"\x00\x00"
        + _pack("0")
        + b"\x15"
    )
    assert decode_names(raw, ["0"]).terminal_names == [""]


def test_the_method_is_the_terminal_id_the_interface_lists_as_a_method():
    xml = '<Interface><MethodSet><Method name="Write"/><Method name="Read"/></MethodSet></Interface>'
    raw = b"\0" * 4 + _descriptor(xml)
    assert selected_method(raw, ["Write", "Timeout", "ref in"]) == "Write"
    assert selected_method(raw, ["Timeout", "ref in"]) == ""
    assert selected_method(raw, ["Read", "Write"]) == ""  # not one terminal
    assert selected_method(b"\0" * 8, ["Write"]) == ""


def test_strip_guid():
    assert strip_guid("Mod4.{305F45FE-A073-4761-80F9-BAED2D98EABE}") == "Mod4"
    assert strip_guid("Antenna Status") == "Antenna Status"


def test_fields_account_for_their_bytes_and_first_unexplained_is_reported():
    xml = "<Interface></Interface>"
    raw = _pack("Res") + _label("L", (1, 1, 5, 5)) + _descriptor(xml)
    assert first_unexplained(raw, []) is None
    spans = field_spans(raw, [])
    assert [s.kind for s in spans] == ["leading name", "label", "interface"]
    assert first_unexplained(raw + b"\x00\x00", []) == len(raw)
    assert first_unexplained(b"\x00\x00\x00\x00" + raw, []) == 0


@pytest.mark.parametrize(
    "case", _REAL, ids=lambda c: f"{c['kind']}-{c['vi']}-{c['uid']}"
)
def test_real_state_data_names(case):
    names = decode_names(
        bytes.fromhex(case["state_data"]),
        case["terminal_ids"],
        [bytes.fromhex(v) for v in case["saved_values"]],
    )
    assert names.resource_name == case["resource_name"]
    assert names.method_name == case["method_name"]
    assert names.terminal_names == case["terminal_names"]


def _decode(kind: str, uid: str):
    """Run the reader on the real bytes of the fixture case of ``kind``/``uid``."""
    case = next(c for c in _REAL if c["kind"] == kind and c["uid"] == uid)
    return case, decode_names(
        bytes.fromhex(case["state_data"]),
        case["terminal_ids"],
        [bytes.fromhex(v) for v in case["saved_values"]],
    )


def test_register_read_has_no_header():
    # NI's Generate Signal.vi: a Register Read has no bound resource.
    assert _decode("Register Read", "2204")[1].resource_name == ""


def test_stale_label_does_not_name_a_resource_record():
    # The label reads "Replay Memory 0"; the resource record and the saved
    # value of the node's terminal both say "Directional Gen Memory".
    case, names = _decode("VI-Defined Memory", "2817")
    raw = bytes.fromhex(case["state_data"])
    assert [lab.text for lab in read_labels(raw)] == ["Replay Memory 0"]
    assert names.resource_name == "Directional Gen Memory"


def test_real_invoke_method_leading_string_is_the_method():
    for uid, method in (("1624", "Host Rx Stream.Read"), ("2540", "Run")):
        case, names = _decode("Invoke Method", uid)
        raw = bytes.fromhex(case["state_data"])
        assert not interface_descriptors(raw)
        assert leading_name(raw) == method
        assert (names.method_name, names.resource_name) == (method, "")


def test_real_item_list_agrees_with_the_terminals_own_names():
    for case in (c for c in _REAL if c["kind"] == "Read/Write Control"):
        _, names = _decode(case["kind"], case["uid"])
        bound = [
            (n, own)
            for n, own in zip(names.terminal_names, case["english_names"], strict=True)
            if n
        ]
        assert bound
        assert all(n == own for n, own in bound)


def test_real_fields_cover_the_resource_record_the_list_and_the_method_name():
    def kinds(kind: str, uid: str) -> set[str]:
        case = next(c for c in _REAL if c["kind"] == kind and c["uid"] == uid)
        return {
            s.kind
            for s in field_spans(
                bytes.fromhex(case["state_data"]),
                case["terminal_ids"],
                [bytes.fromhex(v) for v in case["saved_values"]],
            )
        }

    assert "resource record" in kinds("VI-Defined Memory", "2817")
    assert "item list" in kinds("Invoke Method", "1624")
    assert "item list" in kinds("FPGA I/O Property Node", "9856")
    assert {"method name", "interface"} <= kinds("FPGA I/O Method Node", "217")


def test_resource_record_is_read_after_its_marker_when_cross_checked():
    marker = bytes.fromhex("45ff45ff7dff01ff")
    raw = b"\0" * 8 + marker + _pack("Pat 1") + b"\x00\x00\x00\x16"
    saved = [_pack("Pat 1")]
    assert declared_name(raw, saved) == "Pat 1"
    assert declared_name(raw, []) == ""  # nothing else records the name
    assert declared_name(raw + _pack("Pat 1"), []) == "Pat 1"  # a second copy
    assert declared_name(raw, [_pack("Other")]) == ""
    assert declared_name(raw + marker, saved) == ""  # the marker is once only


def test_item_list_binds_items_to_the_terminals_by_ordinal():
    def item(name: str) -> bytes:
        return _pack(name) + b"\x00\x01" + b"\x15\x00\x80" + _pack(name)

    raw = b"\0" * 4 + b"\x00\x00\x00\x02" + item("Alpha") + item("Beta") + b"\0" * 4
    ids = ["ref in", "ref out", "0", "1"]
    assert item_list(raw, ids) == ["Alpha", "Beta"]
    assert decode_names(raw, ids).terminal_names == ["", "", "Alpha", "Beta"]
    assert item_list(raw, ["ref in", "ref out", "0"]) == []  # K is not the count


def test_invoke_method_leading_string_is_its_method_when_the_list_is_one_longer():
    def item(name: str) -> bytes:
        return _pack(name) + b"\x00\x01" + b"\x15\x00\x80" + _pack(name)

    ids = ["ref in", "ref out", "0"]
    raw = _pack("Run") + b"\x00\x00\x00\x02" + item("Run") + item("Wait") + b"\0" * 4
    names = decode_names(raw, ids)
    assert (names.method_name, names.resource_name) == ("Run", "")
    assert names.terminal_names == ["", "", ""]
    other = _pack("Other") + raw[len(_pack("Run")) :]
    assert decode_names(other, ids).method_name == ""
    assert decode_names(other, ids).resource_name == "Other"


def test_method_item_must_be_a_method_the_interface_lists():
    xml = '<Interface><MethodSet><Method name="Set Out"/></MethodSet></Interface>'
    name = b"Set Out"
    raw = bytes(8) + bytes([len(name)]) + name + _pack("Set Out") + _descriptor(xml)
    assert method_item(raw) == "Set Out"
    assert method_item(raw.replace(b"Set Out", b"Set Oxx", 1)) == ""
    assert method_item(b"\x01" + raw[1:]) == ""


def test_io_node_names_follow_the_terminal_ids():
    names = _decode("FPGA I/O Node", "25676")[1].terminal_names
    assert names[0] == "Connector0/DIO16"
    assert names[3] == "Connector0/DIO17"
    assert names[6] == "Connector0/DIO12"


def test_a_descriptor_in_the_blob_means_the_leading_string_is_not_a_method():
    xml = "<Interface></Interface>"
    ids = ["ref in", "0"]
    item = _pack("Run") + b"\x00\x01\x15\x00\x80" + _pack("Run")
    listed = _pack("Run") + b"\x00\x00\x00\x02" + item + item
    assert decode_names(listed, ids).method_name == "Run"
    assert decode_names(listed + _descriptor(xml), ids).method_name == ""


def test_strip_guid_cuts_exactly_the_last_39_characters():
    guid = "A117026A-AD51-4C63-8341-085C842E9D22"
    assert strip_guid(f"Name.{{{guid}}}") == "Name"
    assert strip_guid(f".{{{guid}}}") == ""
    assert strip_guid(f"Name.{{{guid[:-1]}}}") == f"Name.{{{guid[:-1]}}}"
    assert strip_guid(f"Name.{{{guid}0}}") == f"Name.{{{guid}0}}"
    assert strip_guid(f"Name.{{{guid.replace('-', '_')}}}") != "Name"
    assert strip_guid(f"Name.{{{guid.replace('A', 'G', 1)}}}") != "Name"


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
    "FPGA-Based-Radar-Back-End/Host/SubVIs/Fetch Rx Data (I16 multi).vi",
)


def _corpus_xnodes(vi: str):
    """Each xNode with a ``<StateData>`` of a corpus VI: element, bytes,
    terminal ids and saved values."""
    bd_xml = resolve_extracted(SAMPLES_ROOT / vi, roots=LibraryRoots())[0]
    assert bd_xml is not None
    for x in ET.parse(bd_xml).getroot().iter("SL__arrayElement"):
        text = x.findtext("StateData")
        if x.get("class") == "xNode" and text:
            yield x, bytes.fromhex(text.strip()), _xnode_terminal_ids(x), (
                _xnode_saved_values(x)
            )


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi", _CORPUS_VIS)
def test_corpus_fields_lie_inside_the_blob_and_do_not_overlap(vi: str):
    """Every field the reader accounts for starts where the previous ends or
    later, inside the blob."""
    seen = 0
    for x, raw, ids, saved in _corpus_xnodes(vi):
        end = 0
        for span in field_spans(raw, ids, saved):
            assert end <= span.offset < span.end <= len(raw)
            end = span.end
        unexplained = first_unexplained(raw, ids, saved)
        assert unexplained is None or 0 <= unexplained < len(raw)
        assert len(XNodeHandler().parse(x).state_terminal_names) == len(ids)
        seen += 1
    assert seen


@pytest.mark.needs_samples
@pytest.mark.parametrize("vi", _CORPUS_VIS)
def test_corpus_resource_record_is_the_terminals_saved_value(vi: str):
    """A blob holding the resource marker once, followed by a string, names
    its resource with that string, and the node's own terminal saved value
    (or, failing that, a second copy in the blob) records it too."""
    marker = bytes.fromhex("45ff45ff7dff01ff")
    for x, raw, _, saved in _corpus_xnodes(vi):
        if raw.count(marker) != 1:
            continue
        at = raw.index(marker) + len(marker)
        n = int.from_bytes(raw[at : at + 4], "big")
        name = raw[at + 4 : at + 4 + n]
        if not 2 <= n <= 200 or not all(32 <= c < 127 for c in name):
            continue
        node = XNodeHandler().parse(x)
        assert node.resource_name == strip_guid(name.decode())
        assert struct.pack(">I", n) + name in saved or raw.count(name) > 1


@pytest.mark.needs_samples
def test_corpus_invoke_method_leading_string_is_its_method():
    """FPGA-Based-Radar-Back-End's Fetch Rx Data: every node with no
    interface descriptor, a leading string and a method has that string as
    the method and no resource."""
    seen = 0
    vi = "FPGA-Based-Radar-Back-End/Host/SubVIs/Fetch Rx Data (I16 multi).vi"
    for x, raw, _, _ in _corpus_xnodes(vi):
        node = XNodeHandler().parse(x)
        if not node.method_name or interface_descriptors(raw):
            continue
        assert node.method_name == leading_name(raw)
        assert not node.resource_name
        seen += 1
    assert seen
