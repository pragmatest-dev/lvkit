"""A repeated unnamed type is defined once in ``types:`` (spec §10.2).

Each case is a tiny module whose connector pane (and a subVI's, verbose only) holds
the types; the text of both modes is asserted exactly, read back to an equal graph,
and the views that carry no names (JSON, describe-style type text) are checked.
"""

from __future__ import annotations

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_type_read import TypeTable
from lvkit.graph.lvnet_type_write import type_text
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_json import netlist_to_dict
from lvkit.graph.netlist_models import (
    ConnectorPane,
    ConnectorPaneTerminal,
    DependencyKind,
    NetlistDependency,
    NetlistModule,
    WiringRequirement,
)
from lvkit.models import (
    ClusterField,
    EnumValue,
    LVType,
    LVTypeKind,
    PaneSlot,
    TerminalDirection,
)


def _scalar(underlying: str) -> LVType:
    return LVType(LVTypeKind.PRIMITIVE, underlying_type=underlying)


I32 = _scalar("NumInt32")
STRING = _scalar("String")


def _cluster(*fields: tuple[str, LVType]) -> LVType:
    return LVType(
        LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        fields=[ClusterField(name=n, type=t, labelled=True) for n, t in fields],
    )


def _ring(*items: str) -> LVType:
    return LVType(
        LVTypeKind.RING,
        underlying_type="NumUInt16",
        values={name: EnumValue(i) for i, name in enumerate(items)},
    )


def _array(element: LVType) -> LVType:
    return LVType(
        LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=element,
        dimensions=1,
        dimension_sizes=(None,),
    )


def _terminal(index: int, lv_type: LVType) -> ConnectorPaneTerminal:
    return ConnectorPaneTerminal(
        name=f"t{index}",
        direction=TerminalDirection.INPUT,
        index=index,
        wiring_requirement=WiringRequirement.RECOMMENDED,
        default=None,
        lv_type=lv_type,
    )


def _module(
    types: list[LVType], dependency_types: list[LVType] | None = None
) -> NetlistModule:
    dependencies = []
    if dependency_types is not None:
        dependencies.append(
            NetlistDependency(
                kind=DependencyKind.SUBVI,
                qualified="Sub.vi",
                path="./Sub.vi",
                interface=[_terminal(i, t) for i, t in enumerate(dependency_types)],
            )
        )
    return NetlistModule(
        vi_name="Synthetic.vi",
        inputs=[],
        outputs=[],
        body=[],
        connector_pane=ConnectorPane(
            pattern_id=None,
            terminals=[_terminal(i, t) for i, t in enumerate(types)],
        ),
        dependencies=dependencies,
    )


def _text(module: NetlistModule, *, verbose: bool) -> str:
    return render_lvnet(module, display_name="Synthetic.vi", verbose=verbose)


def _lines(text: str, *needles: str) -> list[str]:
    return [
        line.strip().removesuffix(" ; default ?")
        for line in text.splitlines()
        if any(n in line for n in needles)
    ]


def _read_back(text: str) -> NetlistModule:
    return reconstruct_module(parse_lvnet(text))


def _types_section(text: str) -> list[str]:
    lines = text.splitlines()[text.splitlines().index("  types:") + 1 :]
    section = []
    for line in lines:
        if not line.startswith("    "):
            break
        section.append(line.strip())
    return section


POINT = _cluster(("x", I32), ("y", I32))
POINT_TEXT = "Cluster{'x' : I32, 'y' : I32}"


@pytest.mark.parametrize("verbose", [False, True])
def test_a_cluster_written_twice_is_defined_once_and_named_at_both_uses(
    verbose: bool,
) -> None:
    text = _text(_module([POINT, POINT]), verbose=verbose)
    assert _lines(text, "'t0'", "'t1'") == [
        "in 't0'@0 : 'Cluster 1'",
        "in 't1'@1 : 'Cluster 1'",
    ]
    assert _types_section(text) == [f"type 'Cluster 1' : {POINT_TEXT}"]


@pytest.mark.parametrize("verbose", [False, True])
def test_a_cluster_written_once_stays_inline(verbose: bool) -> None:
    text = _text(_module([POINT]), verbose=verbose)
    assert f"in 't0'@0 : {POINT_TEXT}" in text
    assert "types:" not in text


def test_the_text_reads_back_to_the_same_types_with_no_typedef_identity() -> None:
    module = _module([POINT, POINT])
    text = _text(module, verbose=True)
    rebuilt = _read_back(text)
    types = [t.lv_type for t in rebuilt.connector_pane.terminals]
    assert types == [POINT, POINT]
    assert all(t is not None and t.typedef_name is None for t in types)
    assert types[0] is not types[1]
    assert _text(rebuilt, verbose=True) == text


def test_an_array_of_a_repeated_cluster_names_the_element() -> None:
    text = _text(_module([_array(POINT), _array(POINT)]), verbose=True)
    assert _lines(text, "'t0'", "'t1'") == [
        "in 't0'@0 : Array{'Cluster 1'}",
        "in 't1'@1 : Array{'Cluster 1'}",
    ]
    assert _types_section(text) == [f"type 'Cluster 1' : {POINT_TEXT}"]
    assert [t.lv_type for t in _read_back(text).connector_pane.terminals] == [
        _array(POINT),
        _array(POINT),
    ]


def test_a_repeated_one_type_wrapper_is_not_named() -> None:
    text = _text(_module([_array(STRING), _array(STRING)]), verbose=True)
    assert _lines(text, "'t0'", "'t1'") == [
        "in 't0'@0 : Array{String}",
        "in 't1'@1 : Array{String}",
    ]
    assert "types:" not in text


def test_a_type_inside_a_repeated_outer_type_is_written_once_in_its_definition() -> (
    None
):
    ring = _ring("a", "b")
    outer = _cluster(("mode", ring), ("n", I32))
    text = _text(_module([outer, outer]), verbose=True)
    assert _types_section(text) == [
        "type 'Cluster 1' : Cluster{'mode' : Ring{U16, 'a'=0, 'b'=1}, 'n' : I32}"
    ]


def test_a_type_inside_a_repeated_outer_type_and_written_outside_is_named() -> None:
    ring = _ring("a", "b")
    outer = _cluster(("mode", ring), ("n", I32))
    text = _text(_module([outer, outer, ring]), verbose=True)
    assert _lines(text, "'t2'") == ["in 't2'@2 : 'Ring 1'"]
    assert _types_section(text) == [
        "type 'Cluster 1' : Cluster{'mode' : 'Ring 1', 'n' : I32}",
        "type 'Ring 1' : Ring{U16, 'a'=0, 'b'=1}",
    ]
    rebuilt = _read_back(text)
    assert [t.lv_type for t in rebuilt.connector_pane.terminals] == [outer, outer, ring]


def test_each_type_word_is_numbered_on_its_own() -> None:
    enum = LVType(
        LVTypeKind.ENUM,
        underlying_type="UnitUInt16",
        values={"a": EnumValue(0), "b": EnumValue(1)},
    )
    text = _text(_module([POINT, enum, POINT, enum]), verbose=True)
    assert _lines(text, "'t0'", "'t1'") == [
        "in 't0'@0 : 'Cluster 1'",
        "in 't1'@1 : 'Enum 1'",
    ]
    assert _types_section(text) == [
        f"type 'Cluster 1' : {POINT_TEXT}",
        "type 'Enum 1' : Enum{U16, 'a', 'b'}",
    ]


def test_the_entries_sort_by_word_and_by_number_as_a_number() -> None:
    clusters = [_cluster(("f", I32), (f"g{i}", I32)) for i in range(11)]
    text = _text(_module([c for c in clusters for _ in (0, 1)]), verbose=True)
    names = [line.split("'")[1] for line in _types_section(text)]
    assert names == [f"Cluster {n}" for n in range(1, 12)]


def test_terse_text_uses_the_numbers_of_the_verbose_text() -> None:
    other = _cluster(("p", STRING), ("q", STRING))
    module = _module([other, other], dependency_types=[POINT, POINT])
    verbose = _text(module, verbose=True)
    terse = _text(module, verbose=False)
    assert _types_section(verbose) == [
        f"type 'Cluster 1' : {POINT_TEXT}",
        "type 'Cluster 2' : Cluster{'p' : String, 'q' : String}",
    ]
    assert _lines(terse, "'t0'", "'t1'") == [
        "in 't0'@0 : 'Cluster 2'",
        "in 't1'@1 : 'Cluster 2'",
    ]
    assert _types_section(terse) == [
        "type 'Cluster 2' : Cluster{'p' : String, 'q' : String}"
    ]


def _vi_reference(pane: LVType) -> LVType:
    return LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type="LVObjCtl",
        server_class="VI",
        element_type=pane,
    )


def test_a_repeated_strict_reference_is_named_with_its_pane_inside_the_entry() -> None:
    pane = LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="Function",
        pane=(PaneSlot(0, True, I32, "count"),),
        pane_pattern=4815,
    )
    text = _text(_module([_vi_reference(pane), _vi_reference(pane)]), verbose=True)
    assert _lines(text, "'t0'", "'t1'") == [
        "in 't0'@0 : 'VIServerRefnum 1'",
        "in 't1'@1 : 'VIServerRefnum 1'",
    ]
    assert _types_section(text) == [
        "type 'VIServerRefnum 1' : VIServerRefnum{VI, connector-pane : "
        "ConnectorPane{pattern=4815, out 'count'@0 : I32}}"
    ]


def test_a_pane_repeated_in_two_different_references_is_named_by_its_own_word() -> None:
    pane = LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="Function",
        pane=(PaneSlot(0, True, I32, "count"),),
        pane_pattern=4815,
    )
    other = _vi_reference(pane)
    other.server_class = "Application"
    text = _text(_module([_vi_reference(pane), other]), verbose=True)
    assert _lines(text, "'t0'", "'t1'") == [
        "in 't0'@0 : VIServerRefnum{VI, connector-pane : 'ConnectorPane 1'}",
        "in 't1'@1 : VIServerRefnum{Application, connector-pane : 'ConnectorPane 1'}",
    ]
    assert _types_section(text) == [
        "type 'ConnectorPane 1' : ConnectorPane{pattern=4815, out 'count'@0 : I32}"
    ]
    rebuilt = _read_back(text)
    assert [t.lv_type for t in rebuilt.connector_pane.terminals] == [
        _vi_reference(pane),
        other,
    ]


def test_the_json_and_the_type_text_hold_the_types_in_full() -> None:
    module = _module([POINT, POINT])
    assert type_text(POINT) == POINT_TEXT
    dumped = str(netlist_to_dict(module))
    assert "Cluster 1" not in dumped


def test_a_bare_name_an_entry_defines_reads_as_its_definition_each_time() -> None:
    table = TypeTable({"Cluster 1": POINT_TEXT})
    assert table.read("'Cluster 1'") == POINT
    assert table.read("'Cluster 1'") is not table.read("'Cluster 1'")
    assert table.read("Array{'Cluster 1'}") == _array(POINT)
