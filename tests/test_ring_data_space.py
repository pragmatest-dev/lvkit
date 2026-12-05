"""A ring's item values kept in the VI's default data space.

A ring whose items are not numbered 0, 1, 2, ... keeps its values in the slot its
``ringTdOffset`` names (a Cluster of two arrays: one U32 per item, then the item
values), not in ``ringSparseValues``. Each case is a tiny diagram of ring constants
wired to Increment nodes (``structure_diagrams.py``): what describe, lvnet (terse and
verbose), JSON and generate print, and the neighbouring cases (a ring numbered 0, 1,
2, a ring with ``ringSparseValues``, an enum).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from lvkit.codegen.builder import build_module
from lvkit.parser.data_fill import read_default_data_space
from lvkit.parser.fp_heap_type import ring_item_values
from lvkit.parser.nodes.constant import extract_constants
from tests.helpers import exec_generated
from tests.structure_diagrams import (
    Views,
    fp_terminal,
    front_panel_xml,
    increment,
    load,
    ring_constant,
    ring_item_slots,
    root_diagram,
    srn,
    wire,
)

_ITEMS = ["Rising", "Falling", "Either"]


def _views(tmp_path: Path, ring: str, slots: dict[str, list[int]]) -> Views:
    """The ring constant (terminal 701) feeds an Increment read by ``result``."""
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({}, {30: "result"}, pane={0: 30}), encoding="utf-8"
    )
    xml = root_diagram(
        [increment(10)],
        [srn(800, [ring, fp_terminal(5030, 30)])],
        [wire(900, 701, 13), wire(901, 11, 5030)],
    )
    return load(tmp_path, xml, dataspace=ring_item_slots(slots))


def test_a_ring_with_values_in_its_slot_names_the_selected_item(
    tmp_path: Path,
) -> None:
    ring = ring_constant(701, 3, _ITEMS, td_offset="0E")
    views = _views(tmp_path, ring, {"0E": [2, 3, 4]})
    assert (
        "      in 'x' : I32 with (constant=#701, constant-type=Ring{I32, 'Rising'=2, 'Falling'=3, 'Either'=4}) = 3 'Falling'"  # noqa: E501
        in views.lvnet.splitlines()
    )
    assert "      in 'x' : I32 = 3 'Falling'" in views.terse.splitlines()
    assert "ring{Rising = 2, Falling = 3, Either = 4} = 3 (Falling)" in views.describe
    assert views.json["body"][0]["inputs"][0]["net"]["bare"] == "3 'Falling'"
    context = views.graph.get_vi_context(views.vi)
    source = build_module(context, views.vi, graph=views.graph)
    namespace: dict[str, object] = {}
    exec_generated(source, namespace, "T.py")
    assert namespace["t"]().result == 4  # type: ignore[operator, attr-defined]


def test_a_ring_with_an_empty_slot_is_numbered_from_zero(tmp_path: Path) -> None:
    ring = ring_constant(701, 1, ["a", "b", "c"], td_offset="0E")
    views = _views(tmp_path, ring, {"0E": []})
    assert (
        views.diagram.splitlines()[2]
        == "      in 'x' : I32 with (constant=#701, constant-type=Ring{I32, 'a'=0, 'b'=1, 'c'=2}) = 1 'b'"  # noqa: E501
    )
    assert "ring{a, b, c} = 1 (b)" in views.describe


def test_ring_sparse_values_win_over_the_slot(tmp_path: Path) -> None:
    ring = ring_constant(701, 3, _ITEMS, [2, 3, 4], td_offset="0E")
    views = _views(tmp_path, ring, {"0E": [7, 8, 9]})
    assert (
        views.diagram.splitlines()[2]
        == "      in 'x' : I32 with (constant=#701, constant-type=Ring{I32, 'Rising'=2, 'Falling'=3, 'Either'=4}) = 3 'Falling'"  # noqa: E501
    )


def test_a_ring_with_no_slot_in_the_data_space_is_numbered_from_zero(
    tmp_path: Path,
) -> None:
    ring = ring_constant(701, 1, ["a", "b", "c"], td_offset="0F")
    views = _views(tmp_path, ring, {"0E": [2, 3, 4]})
    assert (
        views.diagram.splitlines()[2]
        == "      in 'x' : I32 with (constant=#701, constant-type=Ring{I32, 'a'=0, 'b'=1, 'c'=2}) = 1 'b'"  # noqa: E501
    )


def _space(fill: str) -> object:
    return read_default_data_space(
        ET.fromstring(
            '<RSRC><TM80><Section Index="0" IndexShift="2"></Section></TM80>'
            f'<DFDS><Section><DataFill TypeID="16">{fill}</DataFill></Section></DFDS>'
            "</RSRC>"
        )
    )


def test_the_slot_values_are_read_in_item_order() -> None:
    ring = ET.fromstring('<ddo class="stdRing"><ringTdOffset>0E</ringTdOffset></ddo>')
    space = _space(
        "<Cluster><Array><dim>2</dim><U32>0</U32><U32>0</U32></Array>"
        "<Array><dim>2</dim><I32>-1</I32><U32>4000</U32></Array></Cluster>"
    )
    assert ring_item_values(ring, space) == [-1, 4000]  # type: ignore[arg-type]
    assert ring_item_values(ring, None) == []


def test_a_slot_that_is_not_two_arrays_gives_no_values() -> None:
    ring = ET.fromstring('<ddo class="stdRing"><ringTdOffset>0E</ringTdOffset></ddo>')
    assert ring_item_values(ring, _space("<U32>2</U32>")) == []  # type: ignore[arg-type]
    assert (
        ring_item_values(
            ring,
            _space(  # type: ignore[arg-type]
                "<Cluster><Array><dim>1</dim><U32>0</U32></Array>"
                "<Array><dim>1</dim><DBL>1.5</DBL></Array></Cluster>"
            ),
        )
        == []
    )


def test_an_enum_constant_has_no_ring_items() -> None:
    root = ET.fromstring(
        "<root><nodeList>"
        '<SL__arrayElement class="term" uid="50">'
        '<dco class="bDConstDCO" uid="51"><typeDesc>TypeID(1)</typeDesc>'
        '<ddo class="stdEnum" uid="52"><ringTdOffset>0E</ringTdOffset></ddo>'
        "<ConstValue>0001</ConstValue></dco></SL__arrayElement>"
        "</nodeList></root>"
    )
    space = _space(
        "<Cluster><Array><dim>1</dim><U32>0</U32></Array>"
        "<Array><dim>1</dim><I32>9</I32></Array></Cluster>"
    )
    (const,) = extract_constants(root, space)  # type: ignore[arg-type]
    assert const.ring_labels == []
    assert const.ring_values == []


def test_a_front_panel_ring_control_reads_its_values_from_the_slot(
    tmp_path: Path,
) -> None:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml(
            {20: "mode"},
            {30: "result"},
            pane={0: 20, 1: 30},
            rings={20: (3, _ITEMS, None)},
        ).replace("</ddo>", "<ringTdOffset>0E</ringTdOffset></ddo>", 1),
        encoding="utf-8",
    )
    xml = root_diagram(
        [increment(10)],
        [srn(800, [fp_terminal(5020, 20), fp_terminal(5030, 30)])],
        [wire(900, 5020, 13), wire(901, 11, 5030)],
    )
    views = load(tmp_path, xml, dataspace=ring_item_slots({"0E": [2, 3, 4]}))
    assert (
        "    in 'mode'@0 : Ring{I32, 'Rising'=2, 'Falling'=3, 'Either'=4}"
        " ? with (class=Ring, front-panel-uid=#20, block-diagram-uid=#5020)"
        " ; default 3 'Falling'\n"
    ) in views.lvnet


def test_a_ring_keeps_its_item_order_when_values_do_not_ascend(
    tmp_path: Path,
) -> None:
    ring = ring_constant(701, 1, ["A", "B", "C"], td_offset="0E")
    views = _views(tmp_path, ring, {"0E": [3, 1, 2]})
    text = "ring{A = 3, B = 1, C = 2} = 1 (B)"
    assert text in views.describe
    assert (
        "      in 'x' : I32 with (constant=#701, constant-type=Ring{I32, 'A'=3, 'B'=1, 'C'=2}) = 1 'B'"  # noqa: E501
        in views.lvnet.splitlines()
    )


def test_a_front_panel_ring_lists_its_items_in_item_order(tmp_path: Path) -> None:
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml(
            {20: "mode"},
            {30: "result"},
            pane={0: 20, 1: 30},
            rings={20: (1, ["A", "B", "C"], None)},
        ).replace("</ddo>", "<ringTdOffset>0E</ringTdOffset></ddo>", 1),
        encoding="utf-8",
    )
    xml = root_diagram(
        [increment(10)],
        [srn(800, [fp_terminal(5020, 20), fp_terminal(5030, 30)])],
        [wire(900, 5020, 13), wire(901, 11, 5030)],
    )
    views = load(tmp_path, xml, dataspace=ring_item_slots({"0E": [3, 1, 2]}))
    assert (
        "    in 'mode'@0 : Ring{I32, 'A'=3, 'B'=1, 'C'=2} ? "
        "with (class=Ring, front-panel-uid=#20, block-diagram-uid=#5020)"
        " ; default 1 'B'\n"
    ) in views.lvnet


def test_a_ring_with_ascending_custom_values_prints_as_before(
    tmp_path: Path,
) -> None:
    ring = ring_constant(701, 3, _ITEMS, td_offset="0E")
    views = _views(tmp_path, ring, {"0E": [2, 3, 4]})
    assert "ring{Rising = 2, Falling = 3, Either = 4} = 3 (Falling)" in views.describe
