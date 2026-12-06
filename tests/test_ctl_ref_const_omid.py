"""A Control Reference constant's stored ``oMId`` (the object-model class id of the
control) reaches its graph node; an Invoke Node's own ``oMId`` is unchanged."""

from __future__ import annotations

from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import LocalVariableNode
from lvkit.parser import parse_vi
from lvkit.parser.node_types import CtlRefConstNode

_BD = """<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList>
      <SL__arrayElement class="ctlRefConst" uid="287">
        <termList elements="1">
          <SL__arrayElement class="term" uid="288">
            <objFlags>0</objFlags>
            <dco class="ctlRefConstDCO" uid="289"><typeDesc>TypeID(1)</typeDesc></dco>
          </SL__arrayElement>
        </termList>
        {omid}
      </SL__arrayElement>
    </zPlaneList>
  </root>
</SL__rootObject>
"""


def _write(tmp_path: Path, omid: str) -> Path:
    path = tmp_path / "Ctl_BDHb.xml"
    path.write_text(_BD.format(omid=omid), encoding="utf-8")
    return path


def _constant(graph: InMemoryVIGraph) -> LocalVariableNode:
    vi_name = graph.list_vis()[0]
    node = graph._graph.nodes[f"{vi_name}::287"]["node"]  # noqa: SLF001
    assert isinstance(node, LocalVariableNode)
    return node


def test_the_parser_keeps_the_stored_oMId(tmp_path: Path) -> None:
    vi = parse_vi(bd_xml=_write(tmp_path, "<oMId>0046</oMId>"))
    node = next(n for n in vi.block_diagram.nodes if n.uid == "287")
    assert isinstance(node, CtlRefConstNode)
    assert node.object_method_id == "0046"


def test_the_graph_node_carries_it(tmp_path: Path) -> None:
    graph = InMemoryVIGraph()
    graph.load_vi(_write(tmp_path, "<oMId>061F</oMId>"))
    node = _constant(graph)
    assert node.object_method_id == "061F"


def test_a_constant_with_no_oMId_has_none(tmp_path: Path) -> None:
    graph = InMemoryVIGraph()
    graph.load_vi(_write(tmp_path, ""))
    node = _constant(graph)
    assert node.object_method_id is None


def test_an_invoke_node_keeps_its_own_oMId(tmp_path: Path) -> None:
    from lvkit.parser.node_types import InvokeNode

    xml = """<?xml version="1.0"?>
<root>
    <node class="invokeNode" uid="982">
        <termList elements="0" />
        <methName>"Reinit All To Default"</methName>
        <methCode>1234</methCode>
        <oMId>0048</oMId>
    </node>
    <signalList></signalList>
</root>"""
    path = tmp_path / "Inv_BDHb.xml"
    path.write_text(xml, encoding="utf-8")
    vi = parse_vi(bd_xml=path)
    node = next(n for n in vi.block_diagram.nodes if n.uid == "982")
    assert isinstance(node, InvokeNode)
    assert node.object_method_id == "0048"
