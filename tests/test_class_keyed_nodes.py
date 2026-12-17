"""A node LabVIEW saves as a node class of its own, not as a primitive with a
primResID (the Python Node, ``Class0183``; Call MATLAB Function, ``Class0193``),
takes its terminal names from the catalog entry keyed by that class."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.catalogs import primitive_catalog_for
from lvkit.codegen.builder import build_module
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.op_walk import _terminal_display_name
from lvkit.parser.nodes.unhandled import is_unhandled_class

# (index, is_output) for each of the ten saved slots, as NI's examples save them.
_SLOTS = [(i, i % 2 == 1) for i in range(10)]


def _term(uid: str, index: int, is_output: bool) -> str:
    flags = 1 if is_output else 0
    return f"""
          <SL__arrayElement class="term" uid="{uid}">
            <dco class="parm" uid="{uid}0">
              <objFlags>{flags}</objFlags>
              <parmIndex>{index}</parmIndex>
            </dco>
          </SL__arrayElement>"""


def _bd_xml(node_class: str) -> str:
    terms = "".join(_term(f"5{i}", i, out) for i, out in _SLOTS)
    return f"""<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList elements="1">
      <SL__arrayElement class="{node_class}" uid="500">
        <termList elements="{len(_SLOTS)}">{terms}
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


def _load(tmp_path: Path, node_class: str) -> tuple[InMemoryVIGraph, str]:
    bd_xml = tmp_path / "Node_BDHb.xml"
    bd_xml.write_text(_bd_xml(node_class), encoding="utf-8")
    graph = InMemoryVIGraph()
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


@pytest.mark.parametrize(
    ("node_class", "name", "names"),
    [
        ("Class0183", "Python Node", _PYTHON_NAMES),
        ("Class0193", "Call MATLAB Function", _MATLAB_NAMES),
    ],
)
def test_a_class_keyed_node_names_its_terminals(
    tmp_path: Path, node_class: str, name: str, names: dict[int, str]
) -> None:
    catalog = primitive_catalog_for(None)
    entry = catalog.resolve_by_node_type(node_class)
    assert entry is not None
    assert entry.name == name
    assert not is_unhandled_class(node_class, catalog)

    graph, vi = _load(tmp_path, node_class)
    assert graph.problems() == []
    (node,) = [n for n in graph.iter_nodes(vi) if n.node_type == node_class]
    assert node.name == name
    got = {
        t.index: label
        for t in node.terminals
        if (label := _terminal_display_name(t))
    }
    assert got == names


def test_the_class_keyed_node_reads_by_name_in_lvnet(tmp_path: Path) -> None:
    graph, vi = _load(tmp_path, "Class0183")
    text = render_lvnet(build_netlist_from_graph(graph, vi), verbose=True)
    assert "'Python Node'" in text
    assert "stored-class" not in text
    assert "'module path'@2" in text


def test_generate_keeps_the_class_keyed_node_a_gap(tmp_path: Path) -> None:
    bd_xml = tmp_path / "Node_BDHb.xml"
    bd_xml.write_text(_bd_xml("Class0183"), encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.set_generating(True)
    graph.load_vi(bd_xml)
    vi = graph.list_vis()[0]
    source = build_module(graph.get_vi_context(vi), vi, graph=graph)
    assert source.count("raise NotImplementedError") == 1
