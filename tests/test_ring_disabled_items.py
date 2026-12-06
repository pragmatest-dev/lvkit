"""A ring's ``ringDisabledIndicies``: the items it shows disabled reach the ring's
type (``EnumValue.disabled``), for a front-panel control, a ring constant and an
array of rings; a polymorphic VI call keeps its instance selector's list."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from lvkit.graph.construction import _control_ring_type, _ring_type
from lvkit.models import EnumValue, LVType, LVTypeKind, enum_values_from_labels
from lvkit.parser.fp_heap_type import ring_disabled_items
from lvkit.parser.models import ParsedBlockDiagram
from lvkit.parser.nodes.constant import extract_constants
from lvkit.parser.vi import _parse_front_panel
from tests.test_ring_items import _ITEMS, _SPARSE, _u16

_DISABLED = (
    '<ringDisabledIndicies elements="2">'
    "<SL__arrayElement>01</SL__arrayElement>"
    "<SL__arrayElement>02</SL__arrayElement>"
    "</ringDisabledIndicies>"
)


def _ring(uid: str, items: str, disabled: str = "", sparse: str = "") -> str:
    return (
        f'<ddo class="stdRing" uid="{uid}"><partsList>'
        f'<SL__arrayElement class="multiLabel" uid="{uid}2">'
        f"<partID>12</partID><buf>{items}</buf></SL__arrayElement>"
        f"</partsList>{sparse}{disabled}</ddo>"
    )


def test_disabled_items_are_read_in_file_order() -> None:
    assert ring_disabled_items(ET.fromstring(f"<ddo>{_DISABLED}</ddo>")) == [1, 2]


def test_an_item_number_over_127_is_a_two_byte_heap_integer() -> None:
    ring = ET.fromstring(
        '<ddo><ringDisabledIndicies elements="2">'
        "<SL__arrayElement>0080</SL__arrayElement>"
        "<SL__arrayElement>0100</SL__arrayElement>"
        "</ringDisabledIndicies></ddo>"
    )
    assert ring_disabled_items(ring) == [128, 256]


def test_no_list_and_an_empty_list_are_no_disabled_items() -> None:
    assert ring_disabled_items(ET.fromstring("<ddo />")) == []
    empty = '<ddo><ringDisabledIndicies elements="0" /></ddo>'
    assert ring_disabled_items(ET.fromstring(empty)) == []


def test_an_unreadable_element_drops_the_list() -> None:
    ring = ET.fromstring(
        '<ddo><ringDisabledIndicies elements="2">'
        "<SL__arrayElement>01</SL__arrayElement>"
        "<SL__arrayElement>zz</SL__arrayElement>"
        "</ringDisabledIndicies></ddo>"
    )
    assert ring_disabled_items(ring) == []


def test_item_numbers_are_positions_not_values() -> None:
    values = enum_values_from_labels(["a", "b", "c"], [0, 1024, 8192], [1, 2])
    assert [(k, v.value, v.disabled) for k, v in values.items()] == [
        ("a", 0, False),
        ("b", 1024, True),
        ("c", 8192, True),
    ]


def test_an_enum_has_no_disabled_item() -> None:
    assert all(not v.disabled for v in enum_values_from_labels(["a", "b"]).values())
    assert EnumValue(value=3).disabled is False


def test_front_panel_ring_control_carries_its_disabled_items(tmp_path: Path) -> None:
    fp_xml = tmp_path / "Ring_FPHb.xml"
    fp_xml.write_text(
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        '<ddoList><SL__arrayElement uid="10" /></ddoList>'
        '<paneHierarchy class="pane" uid="3"><zPlaneList>'
        '<SL__arrayElement class="fPDCO" uid="10">'
        + _ring("11", _ITEMS, _DISABLED, _SPARSE)
        + "</SL__arrayElement>"
        "</zPlaneList></paneHierarchy></root></SL__rootObject>",
        encoding="utf-8",
    )
    fp = _parse_front_panel(
        fp_xml, ParsedBlockDiagram(nodes=[], constants=[], wires=[])
    )
    (ring,) = fp.controls
    assert ring.ring_disabled == [1, 2]
    typed = _control_ring_type(_u16(), ring)
    assert typed is not None and typed.kind == LVTypeKind.RING
    assert typed.values is not None
    assert [(k, v.disabled) for k, v in typed.values.items()] == [
        ("Filter", False),
        ("No filter", True),
        ("Wait for new data", True),
    ]


def test_a_ring_without_the_element_has_none_disabled(tmp_path: Path) -> None:
    fp_xml = tmp_path / "Ring2_FPHb.xml"
    fp_xml.write_text(
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        '<ddoList><SL__arrayElement uid="10" /></ddoList>'
        '<paneHierarchy class="pane" uid="3"><zPlaneList>'
        '<SL__arrayElement class="fPDCO" uid="10">'
        + _ring("11", _ITEMS)
        + "</SL__arrayElement>"
        "</zPlaneList></paneHierarchy></root></SL__rootObject>",
        encoding="utf-8",
    )
    fp = _parse_front_panel(
        fp_xml, ParsedBlockDiagram(nodes=[], constants=[], wires=[])
    )
    (ring,) = fp.controls
    assert ring.ring_disabled == []


def test_ring_constant_carries_its_disabled_items() -> None:
    root = ET.fromstring(
        "<root><nodeList>"
        '<SL__arrayElement class="term" uid="50">'
        '<dco class="bDConstDCO" uid="51"><typeDesc>TypeID(1)</typeDesc>'
        + _ring("52", '(4)"Usb""Bluetooth""Ethernet""Any"', _DISABLED)
        + "<ConstValue>00000004</ConstValue>"
        "</dco></SL__arrayElement>"
        "</nodeList></root>"
    )
    (const,) = extract_constants(root)
    assert const.ring_disabled == [1, 2]
    ring = _ring_type(_u16(), const.ring_labels, const.ring_values, const.ring_disabled)
    assert ring is not None and ring.values is not None
    assert [v.disabled for v in ring.values.values()] == [False, True, True, False]


def test_an_array_of_rings_marks_its_element_items() -> None:
    arr = LVType(kind=LVTypeKind.ARRAY, element_type=_u16())
    out = _ring_type(arr, ["Off", "On"], [], [1])
    assert out is not None and out.element_type is not None
    assert out.element_type.values is not None
    assert [v.disabled for v in out.element_type.values.values()] == [False, True]


def test_a_ring_without_disabled_items_is_unchanged() -> None:
    ring = _ring_type(_u16(), ["Off", "On"], [])
    assert ring is not None and ring.values is not None
    assert [v.disabled for v in ring.values.values()] == [False, False]


_POLY_BD = """<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList>
      <SL__arrayElement class="polyIUse" uid="100">
        <termList elements="0" />
        <instanceSelector class="polySelector" uid="9">
          <partsList elements="1">
            <SL__arrayElement class="multiLabel" uid="213">
              <partID>12</partID>
              <buf>(4)"Automatic""-""String""String Array"</buf>
            </SL__arrayElement>
          </partsList>
          <menuInstanceUsed>02</menuInstanceUsed>
          {disabled}
        </instanceSelector>
      </SL__arrayElement>
    </zPlaneList>
  </root>
</SL__rootObject>
"""


def _poly_node(tmp_path: Path, disabled: str):
    from lvkit.graph import InMemoryVIGraph
    from lvkit.graph.models import VINode

    bd = tmp_path / "Poly_BDHb.xml"
    bd.write_text(_POLY_BD.format(disabled=disabled), encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(bd)
    vi_name = graph.list_vis()[0]
    node = next(n for n in graph.top_level_nodes(vi_name) if isinstance(n, VINode))
    return node


def test_a_polymorphic_call_keeps_its_instance_selector_disabled_items(
    tmp_path: Path,
) -> None:
    node = _poly_node(tmp_path, _DISABLED)
    assert node.poly_selector_disabled == (1, 2)
    assert node.poly_variant_name == "String"


def test_a_polymorphic_call_with_no_list_has_no_disabled_items(
    tmp_path: Path,
) -> None:
    node = _poly_node(tmp_path, "")
    assert node.poly_selector_disabled == ()
