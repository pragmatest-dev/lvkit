"""A strict VI reference's connector pane (spec §10.2): `VIServerRefnum{VI,
connector-pane : ConnectorPane{pattern=<id>, <item>, …}}`, each item the `uses:`
connector-pane line's own form.

Each case is a tiny diagram of one Increment node whose input has the type
(``test_lvnet_driver_refnums`` helpers): the Function type is decoded by the parser,
then lvnet (terse and verbose), JSON and describe are asserted, and the text is read
back to the same graph, the pane included.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.models import PaneSlot
from tests.lvnet_names import inline_named_types
from tests.structure_diagrams import STR, TYPES
from tests.test_lvnet_driver_refnums import (
    Case,
    _control_ref,
    _round_trips,
    _views,
)

# Ids after TYPES (0 Boolean, 1 I32, 2 String): a Void, a labelled I32, a labelled
# String, a labelled Boolean.
_VOID_ID, _COUNT, _NAME, _FLAG = 3, 4, 5, 6
_PANE_TYPES = [
    '<TypeDesc Type="Void" />',
    '<TypeDesc Type="NumInt32" Label="count" />',
    '<TypeDesc Type="String" Label="name" />',
    '<TypeDesc Type="Boolean" Label="flag" />',
]


def _slot(type_id: int, flags: str, follows: str | None = None) -> str:
    inner = "" if follows is None else f"<ThrallSources>{follows}</ThrallSources>"
    return f'<TypeDesc TypeID="{type_id}" Flags="{flags}">{inner}</TypeDesc>'


def _void() -> str:
    return _slot(_VOID_ID, "0x0000")


def _pane_case(slots: list[str], text_pane: str, pattern: str = "0x78") -> Case:
    function = (
        f'<TypeDesc Type="Function" FuncFlags="0x300" Pattern="{pattern}" '
        f'HasThrall="0" Format="inline">{"".join(slots)}</TypeDesc>'
    )
    function_id = len(TYPES) + len(_PANE_TYPES)
    return Case(
        [*_PANE_TYPES, function, _control_ref("0x0002", function_id)],
        f"VIServerRefnum{{VI, connector-pane : {text_pane}}}",
        "VI refnum{Function}",
        {},
    )


def _twelve(slots: dict[int, str]) -> list[str]:
    return [slots.get(k, _void()) for k in range(12)]


_LABELLED = _pane_case(
    _twelve(
        {
            0: _slot(_COUNT, "0x0900"),
            3: _slot(_NAME, "0x1000"),
            8: _slot(_FLAG, "0x0000"),
        }
    ),
    "ConnectorPane{pattern=4815, in 'name'@3 : String required, "
    "in 'flag'@8 : Boolean optional, out 'count'@0 : I32}",
)
_UNLABELLED = _pane_case(
    _twelve({3: _slot(STR, "0x0800"), 11: _slot(1, "0x0800")}),
    "ConnectorPane{pattern=4815, in @11 : I32, in @3 : String}",
)
_FOLLOWS = _pane_case(
    _twelve({3: _slot(_COUNT, "0x0D0B", "11"), 11: _slot(_COUNT, "0x0800")}),
    "ConnectorPane{pattern=4815, in 'count'@11 : I32, "
    "out 'count'@3 : I32 with (follows=[@11])}",
)
_FOLLOWS_SEVERAL = _pane_case(
    _twelve(
        {
            3: _slot(_COUNT, "0x0D0B", "10 11"),
            10: _slot(_COUNT, "0x0800"),
            11: _slot(_COUNT, "0x0800"),
        }
    ),
    "ConnectorPane{pattern=4815, in 'count'@11 : I32, in 'count'@10 : I32, "
    "out 'count'@3 : I32 with (follows=[@10, @11])}",
)
_DYNAMIC_DISPATCH = _pane_case(
    _twelve({3: _slot(_NAME, "0x9000"), 0: _slot(_COUNT, "0x8900")}),
    "ConnectorPane{pattern=4815, in 'name'@3 : String dynamic-dispatch, "
    "out 'count'@0 : I32 dynamic-dispatch}",
)
_CASES = {
    "labelled inputs and outputs": _LABELLED,
    "unlabelled slots": _UNLABELLED,
    "a slot that follows another": _FOLLOWS,
    "a slot that follows several": _FOLLOWS_SEVERAL,
    "dynamic-dispatch terminals": _DYNAMIC_DISPATCH,
}


@pytest.mark.parametrize("name", sorted(_CASES))
def test_a_strict_vi_reference_writes_its_pane_and_reads_it_back(
    tmp_path: Path, name: str
) -> None:
    case = _CASES[name]
    views = _views(tmp_path, case)
    lvnet = inline_named_types(views.lvnet)
    assert f"      out 'x+1'@0 : {case.text}" in lvnet.splitlines()
    terse = inline_named_types(views.terse)
    assert f"      out 'x+1' : {case.text}" in terse.splitlines()
    _round_trips(views)


def test_the_pane_in_the_graph_keeps_every_slot(tmp_path: Path) -> None:
    views = _views(tmp_path, _FOLLOWS_SEVERAL)
    pane = _pane_of(views)
    assert pane == (
        PaneSlot(3, True, pane[0].type, "count", False, (10, 11), 2),
        PaneSlot(10, False, pane[1].type, "count", False, (), 2),
        PaneSlot(11, False, pane[2].type, "count", False, (), 2),
    )


def _pane_of(views):  # type: ignore[no-untyped-def]
    from lvkit.graph.netlist import build_netlist_from_graph

    module = build_netlist_from_graph(views.graph, views.vi)
    (node,) = module.body
    reference = node.inputs[0].lv_type
    assert reference is not None and reference.element_type is not None
    return reference.element_type.pane


def test_a_lost_slot_fails_the_graph_comparison(tmp_path: Path) -> None:
    from lvkit.graph.lvnet_parse import parse_lvnet
    from lvkit.graph.lvnet_reconstruct import reconstruct_module
    from lvkit.graph.netlist import build_netlist_from_graph
    from tests.test_lvnet_identity import _assert_graph_identity

    views = _views(tmp_path, _LABELLED)
    module = build_netlist_from_graph(views.graph, views.vi)
    damaged = views.lvnet.replace(", in 'flag'@8 : Boolean optional", "")
    assert damaged != views.lvnet
    rebuilt = reconstruct_module(parse_lvnet(damaged))
    with pytest.raises(AssertionError):
        _assert_graph_identity(module, rebuilt, "T.vi")


def test_a_non_strict_vi_reference_and_a_strict_control_reference_are_unchanged(
    tmp_path: Path,
) -> None:
    plain = Case([_control_ref("0x0002")], "VIServerRefnum{VI}", "VI refnum", {})
    strict = Case(
        [_control_ref("0x002E", 1)],
        "VIServerRefnum{MCListbox, value : I32}",
        "Control refnum{I32}",
        {},
    )
    for number, case in enumerate((plain, strict)):
        folder = tmp_path / str(number)
        folder.mkdir()
        views = _views(folder, case)
        lvnet = inline_named_types(views.lvnet)
        assert f"      out 'x+1'@0 : {case.text}" in lvnet.splitlines()
        _round_trips(views)
