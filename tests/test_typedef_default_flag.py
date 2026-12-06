"""A type-defined control's or constant's ``kSLHDefaultValueMatchesCtlVI`` flag
(its default value matches the type definition's) reaches the graph."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import ConstantNode
from lvkit.parser.models import ParsedBlockDiagram
from lvkit.parser.nodes.constant import extract_constants
from lvkit.parser.vi import _parse_front_panel

TD = "<typeDesc>TypeID(1)</typeDesc>"

_FLAG = "<kSLHDefaultValueMatchesCtlVI>True</kSLHDefaultValueMatchesCtlVI>"
_EMPTY_FLAG = "<kSLHDefaultValueMatchesCtlVI />"


def _typedef_control(flag: str, inner_class: str = "stdBool", extra: str = "") -> str:
    """A type definition instance: the ``typeDef`` element's ``partsList`` holds the
    wrapped control, which has a ``<typeDesc>`` (its label and annex parts have
    none)."""
    return (
        '<SL__arrayElement class="fPDCO" uid="10">'
        '<ddo class="typeDef" uid="11"><objFlags>0</objFlags>'
        "<bounds>(0, 0, 20, 20)</bounds><partsList>"
        f'<ddo class="{inner_class}" uid="12"><typeDesc>TypeID(1)</typeDesc>'
        "<objFlags>0</objFlags>"
        "<bounds>(0, 0, 20, 20)</bounds></ddo></partsList>"
        f"{extra}{flag}</ddo></SL__arrayElement>"
    )


def _panel(tmp_path: Path, control: str):
    fp_xml = tmp_path / "Td_FPHb.xml"
    fp_xml.write_text(
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        '<ddoList><SL__arrayElement uid="10" /></ddoList>'
        '<paneHierarchy class="pane" uid="3"><zPlaneList>'
        f"{control}</zPlaneList></paneHierarchy></root></SL__rootObject>",
        encoding="utf-8",
    )
    return _parse_front_panel(
        fp_xml, ParsedBlockDiagram(nodes=[], constants=[], wires=[])
    )


def test_a_typedef_control_with_the_flag_keeps_it(tmp_path: Path) -> None:
    (control,) = _panel(tmp_path, _typedef_control(_FLAG)).controls
    assert control.default_matches_typedef is True


def test_a_typedef_control_with_an_empty_flag_is_false(tmp_path: Path) -> None:
    (control,) = _panel(tmp_path, _typedef_control(_EMPTY_FLAG)).controls
    assert control.default_matches_typedef is False


def test_a_typedef_control_without_the_flag_is_none(tmp_path: Path) -> None:
    (control,) = _panel(tmp_path, _typedef_control("")).controls
    assert control.default_matches_typedef is None


def test_a_control_that_is_not_a_typedef_is_none(tmp_path: Path) -> None:
    plain = (
        '<SL__arrayElement class="fPDCO" uid="10">'
        '<ddo class="stdBool" uid="12"><objFlags>0</objFlags>'
        f"<bounds>(0, 0, 20, 20)</bounds>{_FLAG}</ddo></SL__arrayElement>"
    )
    (control,) = _panel(tmp_path, plain).controls
    assert control.default_matches_typedef is None


def test_the_front_panel_terminal_carries_it(tmp_path: Path) -> None:
    graph = InMemoryVIGraph()
    for flag, expected in ((_FLAG, True), (_EMPTY_FLAG, False), ("", None)):
        control = _panel(tmp_path, _typedef_control(flag)).controls[0]
        terminal = graph._front_panel_only_terminal("v", control, None, None)  # noqa: SLF001
        assert terminal.default_matches_typedef is expected


def _constant_root(display: str) -> ET.Element:
    return ET.fromstring(
        "<root><nodeList>"
        '<SL__arrayElement class="term" uid="50">'
        '<dco class="bDConstDCO" uid="51"><typeDesc>TypeID(1)</typeDesc>'
        f"{display}<ConstValue>00</ConstValue>"
        "</dco></SL__arrayElement></nodeList></root>"
    )


def _td_constant(flag: str) -> str:
    return (
        '<ddo class="typeDef" uid="52"><partsList>'
        '<ddo class="stdBool" uid="53">' + TD + "</ddo>"
        f"</partsList>{flag}</ddo>"
    )


def test_a_typedef_constant_keeps_the_flag() -> None:
    flagged = _td_constant(_FLAG)
    unflagged = _td_constant("")
    plain = f'<ddo class="stdBool" uid="52">{_FLAG}</ddo>'
    empty = _td_constant(_EMPTY_FLAG)
    assert extract_constants(_constant_root(flagged))[0].default_matches_typedef is True
    assert extract_constants(_constant_root(empty))[0].default_matches_typedef is False
    assert (
        extract_constants(_constant_root(unflagged))[0].default_matches_typedef is None
    )
    assert extract_constants(_constant_root(plain))[0].default_matches_typedef is None


def test_an_array_constant_takes_its_typedef_elements_flag() -> None:
    array = (
        '<ddo class="indArr" uid="52">'
        '<ddo class="typeDef" uid="54"><partsList>'
        '<ddo class="stdBool" uid="53">' + TD + "</ddo>"
        f"</partsList>{_FLAG}</ddo></ddo>"
    )
    assert extract_constants(_constant_root(array))[0].default_matches_typedef


_BD = """<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <nodeList>
      <SL__arrayElement class="term" uid="50">
        <dco class="bDConstDCO" uid="51"><typeDesc>TypeID(1)</typeDesc>
          <ddo class="typeDef" uid="52"><partsList>
            <ddo class="stdBool" uid="53"><typeDesc>TypeID(1)</typeDesc></ddo>
          </partsList>{flag}</ddo>
          <ConstValue>00</ConstValue>
        </dco>
      </SL__arrayElement>
    </nodeList>
  </root>
</SL__rootObject>
"""


def test_the_constant_node_and_the_queried_constant_carry_it(tmp_path: Path) -> None:
    for flag, expected in ((_FLAG, True), (_EMPTY_FLAG, False), ("", None)):
        bd = tmp_path / f"C{expected}_BDHb.xml"
        bd.write_text(_BD.format(flag=flag), encoding="utf-8")
        graph = InMemoryVIGraph()
        graph.load_vi(bd)
        vi_name = graph.list_vis()[0]
        node = graph._graph.nodes[f"{vi_name}::50"]["node"]  # noqa: SLF001
        assert isinstance(node, ConstantNode)
        assert node.default_matches_typedef is expected
        (const,) = graph.get_constants(vi_name)
        assert const.default_matches_typedef is expected


_DESCRIPTION = (
    '<description class="cLStrObj" uid="9"><strings elements="2">'
    '<SL__arrayElement>"Pick one"</SL__arrayElement>'
    '<SL__arrayElement>"Tip text"</SL__arrayElement>'
    "</strings></description>"
)


def test_a_combo_box_typedef_instance_keeps_its_description_tip_and_flag(
    tmp_path: Path,
) -> None:
    """The wrapped control is the ``partsList`` child with a ``typeDesc``, a Combo
    Box or a class lvkit does not model as much as a Boolean."""
    for inner_class in ("stdComboBox", "Class0186"):
        control = _panel(
            tmp_path, _typedef_control(_FLAG, inner_class, extra=_DESCRIPTION)
        ).controls[0]
        assert control.control_type == inner_class
        assert control.description == "Pick one"
        assert control.starting_properties["tip_strip"] == "Tip text"
        assert control.default_matches_typedef is True
