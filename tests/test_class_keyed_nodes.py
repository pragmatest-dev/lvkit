"""A node LabVIEW saves as a node class of its own, not as a primitive with a
primResID (the Python Node, ``Class0183``; Call MATLAB Function, ``Class0193``),
takes its terminal names from the catalog entry keyed by that class."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lvkit.catalogs import primitive_catalog_for
from lvkit.codegen.builder import build_module
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_json import netlist_to_dict
from lvkit.graph.op_walk import _terminal_display_name
from lvkit.parser.nodes.unhandled import is_unhandled_class
from lvkit.render import render_vi

# (index, is_output) for each saved slot, as NI's examples save them: ten fixed
# slots, then two per input parameter.
_Slots = list[tuple[int, bool]]
_FIXED: _Slots = [(i, i % 2 == 1) for i in range(10)]
_TWO_PARAMETERS: _Slots = [*_FIXED, *((i, False) for i in range(10, 14))]
_PARAMETER_COMES_BACK: _Slots = [*_FIXED, (10, False), (11, True)]
# A function that returns nothing: slot 9 is saved as an input.
_NO_RETURN_VALUE: _Slots = [*_FIXED[:9], (9, False), (10, False), (11, True)]
_SHAPES = [_FIXED, _TWO_PARAMETERS, _PARAMETER_COMES_BACK, _NO_RETURN_VALUE]
_SHAPE_IDS = ["fixed", "two-parameters", "parameter-comes-back", "no-return-value"]


def _term(uid: str, index: int, is_output: bool) -> str:
    flags = 1 if is_output else 0
    return f"""
          <SL__arrayElement class="term" uid="{uid}">
            <dco class="parm" uid="{uid}0">
              <objFlags>{flags}</objFlags>
              <parmIndex>{index}</parmIndex>
            </dco>
          </SL__arrayElement>"""


def _bd_xml(node_class: str, slots: _Slots) -> str:
    terms = "".join(_term(f"5{i}", i, out) for i, out in slots)
    return f"""<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList elements="1">
      <SL__arrayElement class="{node_class}" uid="500">
        <termList elements="{len(slots)}">{terms}
        </termList>
        <bounds>(20, 20, 80, 120)</bounds>
      </SL__arrayElement>
    </zPlaneList>
    <nodeList>
      <SL__arrayElement uid="500" />
    </nodeList>
    <signalList elements="0" />
  </root>
</SL__rootObject>
"""


def _load(
    tmp_path: Path, node_class: str, slots: _Slots, generating: bool = False
) -> tuple[InMemoryVIGraph, str]:
    bd_xml = tmp_path / "Node_BDHb.xml"
    bd_xml.write_text(_bd_xml(node_class, slots), encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.set_generating(generating)
    graph.load_vi(bd_xml)
    return graph, graph.list_vis()[0]


_PYTHON_NAMES = {
    0: "session in",
    1: "session out",
    2: "module path",
    4: "function name",
    6: "error in (no error)",
    7: "error out",
    8: "return type",
    9: "return value",
}
_MATLAB_NAMES = {
    0: "session in",
    1: "session out",
    2: "source file path",
    6: "error in (no error)",
    7: "error out",
    8: "return type",
    9: "return value",
}


@pytest.mark.parametrize("slots", _SHAPES, ids=_SHAPE_IDS)
@pytest.mark.parametrize(
    ("node_class", "name", "names"),
    [
        ("Class0183", "Python Node", _PYTHON_NAMES),
        ("Class0193", "Call MATLAB Function", _MATLAB_NAMES),
    ],
)
def test_a_class_keyed_node_names_its_terminals(
    tmp_path: Path,
    node_class: str,
    name: str,
    names: dict[int, str],
    slots: _Slots,
) -> None:
    catalog = primitive_catalog_for(None)
    entry = catalog.resolve_by_node_type(node_class)
    assert entry is not None
    assert entry.name == name
    assert not is_unhandled_class(node_class, catalog)

    graph, vi = _load(tmp_path, node_class, slots)
    assert graph.problems() == []
    (node,) = [n for n in graph.iter_nodes(vi) if n.node_type == node_class]
    assert node.name == name
    assert [(t.index, t.direction == "output") for t in node.terminals] == slots
    got = {
        t.index: label
        for t in node.terminals
        if (label := _terminal_display_name(t))
    }
    assert got == names


@pytest.mark.parametrize("slots", _SHAPES, ids=_SHAPE_IDS)
def test_every_view_names_the_node_and_its_terminals(
    tmp_path: Path, slots: _Slots
) -> None:
    graph, vi = _load(tmp_path, "Class0183", slots)
    netlist = build_netlist_from_graph(graph, vi)
    text = render_lvnet(netlist, verbose=True)
    assert "function 'Python Node'#500" in text
    assert "stored-class" not in text
    for index, is_output in slots:
        name = _PYTHON_NAMES.get(index)
        shown = f"'{name}'@{index}" if name else f"@{index}"
        assert f"{'out' if is_output else 'in'} {shown} : " in text
    assert "Python Node" in describe_vi(graph, vi)
    assert "module path" in json.dumps(netlist_to_dict(netlist))
    svg = render_vi(graph, vi)
    assert svg is not None
    assert "Python Node" in svg


@pytest.mark.parametrize("slots", _SHAPES, ids=_SHAPE_IDS)
def test_generate_keeps_the_class_keyed_node_a_gap(
    tmp_path: Path, slots: _Slots
) -> None:
    graph, vi = _load(tmp_path, "Class0183", slots, generating=True)
    source = build_module(graph.get_vi_context(vi), vi, graph=graph)
    assert source.count("raise NotImplementedError") == 1
