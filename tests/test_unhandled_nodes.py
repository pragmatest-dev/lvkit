"""A node of a class lvkit has no handler for (a Timed Loop) is one load problem
per class in the views, with the nodes on its diagrams shown beside it, and one
gap of its own where code is generated; a node beside it is a node of its own and
a gap of its own."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lvkit.catalogs import primitive_catalog_for
from lvkit.codegen.builder import build_module
from lvkit.codegen.nodes import _PRIM_CODEGEN
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_json import netlist_to_dict
from lvkit.parser.nodes.unhandled import is_unhandled_class
from lvkit.pipeline import generate_python
from lvkit.project_store import init_project_store
from lvkit.render import render_vi
from lvkit.run_report import (
    EXIT_COMPLETE,
    EXIT_PARTIAL,
    UNSUPPORTED_NODE,
    Outcome,
    ProblemKind,
    ProblemStage,
    RunReport,
    RunSettings,
)
from tests.lvnet_lossless import assert_lossless

_KNOWN = "300"
_LOOP = "600"
_INSIDE = "700"
_OUTER = "800"


def _prim(uid: str, prim_id: int) -> str:
    return f"""
      <SL__arrayElement class="prim" uid="{uid}">
        <primResID>{prim_id}</primResID>
        <termList elements="1">
          <SL__arrayElement class="term" uid="{uid}1">
            <dco class="parm" uid="{uid}10"><objFlags>1</objFlags></dco>
          </SL__arrayElement>
        </termList>
        <bounds>(20, 20, 52, 52)</bounds>
      </SL__arrayElement>"""


def _node(node_class: str, uid: str, diagram: str = "") -> str:
    return f"""
      <SL__arrayElement class="{node_class}" uid="{uid}">
        <termList elements="0" />
        <bounds>(60, 100, 140, 240)</bounds>{diagram}
      </SL__arrayElement>"""


def _bd_xml(node_class: str | None, beside: str | None = None) -> str:
    """A Random Number node, ``node_class`` (none: no such node) holding another
    Random Number node on its diagram, and ``beside`` (none: no such node), a
    node of its own outside the diagram."""
    diagram = f"""
        <diagramList elements="1">
          <SL__arrayElement class="diag" uid="610">
            <zPlaneList elements="0" />
            <nodeList>{_prim(_INSIDE, 1070)}
            </nodeList>
            <signalList elements="0" />
          </SL__arrayElement>
        </diagramList>"""
    held = _node(node_class, _LOOP, diagram) if node_class else ""
    outer = _node(beside, _OUTER) if beside else ""
    return f"""<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList elements="1">{held}{outer}
    </zPlaneList>
    <nodeList>{_prim(_KNOWN, 1070)}
      <SL__arrayElement uid="{_LOOP}" />
      <SL__arrayElement uid="{_OUTER}" />
    </nodeList>
    <signalList elements="0" />
  </root>
</SL__rootObject>
"""


def _bd_file(tmp_path: Path, node_class: str | None, beside: str | None) -> Path:
    bd_xml = tmp_path / "Timed_BDHb.xml"
    bd_xml.write_text(_bd_xml(node_class, beside), encoding="utf-8")
    return bd_xml


def _load(
    tmp_path: Path,
    node_class: str | None,
    beside: str | None = None,
    generating: bool = False,
) -> tuple[InMemoryVIGraph, str]:
    bd_xml = _bd_file(tmp_path, node_class, beside)
    graph = InMemoryVIGraph()
    graph.set_generating(generating)
    graph.load_vi(bd_xml)
    return graph, graph.list_vis()[0]


_TIMED_LOOP = "Timed Loop (`timeLoop`)"
_DATA_NODE = "Timed Loop or Timed Sequence data node (`xDataNode`)"


def test_an_unhandled_class_is_one_load_problem(tmp_path: Path) -> None:
    graph, _ = _load(tmp_path, "timeLoop")
    (problem,) = graph.problems()
    reason = f"{_TIMED_LOOP} is not supported yet (node 600)"
    assert (problem.stage, problem.kind, problem.code, problem.reason) == (
        ProblemStage.LOAD,
        ProblemKind.NODE_NOT_READ,
        UNSUPPORTED_NODE,
        reason,
    )
    assert problem.line == (
        f"warning: {graph.vi_label(tmp_path / 'Timed_BDHb.xml')}: load: "
        f"{reason} [unsupported_node]"
    )
    report = RunReport.of(graph.problems())
    assert report.outcome() is Outcome.PARTIAL
    assert report.exit_code() == EXIT_PARTIAL


def test_each_unhandled_class_is_one_problem_naming_its_nodes(
    tmp_path: Path,
) -> None:
    graph, _ = _load(tmp_path, "timeLoop", beside="xDataNode")
    reasons = [p.reason for p in graph.problems()]
    assert reasons == [
        f"{_TIMED_LOOP} is not supported yet (node 600)",
        f"{_DATA_NODE} is not supported yet (node 800)",
    ]


def test_a_class_lvkit_has_no_name_for_is_named_by_its_stored_class(
    tmp_path: Path,
) -> None:
    graph, _ = _load(tmp_path, "Class0189")
    (problem,) = graph.problems()
    assert problem.reason == "`Class0189` is not supported yet (node 600)"


def test_the_nodes_on_its_diagram_are_shown_beside_it(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, "timeLoop", beside="xDataNode")
    holder = graph.get_graph_node(f"{vi_name}::{_LOOP}")
    inside = graph.get_graph_node(f"{vi_name}::{_INSIDE}")
    assert holder is not None and inside is not None
    assert holder.children == []
    assert inside.parent is None
    lines = describe_vi(graph, vi_name).splitlines()
    assert _TIMED_LOOP in lines
    assert _DATA_NODE in lines
    assert lines.count("Random Number (0-1) [prim 1070]") == 2


def test_generate_makes_each_unhandled_node_one_gap(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    graph, vi_name = _load(tmp_path, "timeLoop", beside="xDataNode", generating=True)
    assert graph.problems() == []
    source = build_module(graph.get_vi_context(vi_name), vi_name, graph=graph)
    assert source.count("raise NotImplementedError") == 2
    assert f"{_TIMED_LOOP} has no code generation yet" in source
    assert f"{_DATA_NODE} has no code generation yet" in source
    assert "timeLoop timeLoop" not in source

    generate_python(_bd_file(tmp_path, "timeLoop", "xDataNode"), tmp_path / "out")
    out = capsys.readouterr()
    assert "bug in lvkit" not in out.err
    assert "generate: " in out.err
    assert "load: " not in out.err
    assert out.err.count("[unsupported_node]") == 2
    assert "Partial:" in out.out
    assert "1 with gaps (2 gaps)" in out.out


def test_a_known_node_is_no_problem(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, None)
    assert graph.problems() == []
    assert RunReport.of(graph.problems()).exit_code() == EXIT_COMPLETE
    source = build_module(graph.get_vi_context(vi_name), vi_name, graph=graph)
    assert "NotImplementedError" not in source


def test_a_class_the_catalog_converts_is_no_problem(tmp_path: Path) -> None:
    graph, _ = _load(tmp_path, "bundle")
    assert graph.problems() == []


def test_a_decimate_node_is_no_problem(tmp_path: Path) -> None:
    graph, _ = _load(tmp_path, "decimate")
    assert graph.problems() == []


def test_the_render_labels_an_unhandled_node_with_the_catalog_name(
    tmp_path: Path,
) -> None:
    graph, vi_name = _load(tmp_path, "timeLoop", beside="Class0189")
    svg = render_vi(graph, vi_name)
    assert svg is not None
    box = svg[svg.index('class="lv-node" data-node="600"') :].split("</g>")[0]
    assert ">Timed Loop</text>" in box
    assert ">timeLoop</text>" not in box
    other = svg[svg.index('class="lv-node" data-node="800"') :].split("</g>")[0]
    assert ">Class0189</text>" in other


def test_a_project_catalog_entry_with_a_name_makes_the_class_handled(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    store = init_project_store(project)
    (store / "primitives.json").write_text(
        json.dumps({"node_types": {"timeLoop": {"name": "My Timed Loop"}}}),
        encoding="utf-8",
    )
    bd_xml = tmp_path / "Timed_BDHb.xml"
    bd_xml.write_text(_bd_xml("timeLoop", "xDataNode"), encoding="utf-8")
    graph = InMemoryVIGraph(RunSettings(project_store=store))
    graph.load_vi(bd_xml)
    reasons = [p.reason for p in graph.problems()]
    assert reasons == [f"{_DATA_NODE} is not supported yet (node 800)"]


def test_every_class_the_generator_converts_is_handled() -> None:
    catalog = primitive_catalog_for(None)
    unhandled = sorted(k for k in _PRIM_CODEGEN if is_unhandled_class(k, catalog))
    assert unhandled == []


def _timed_loop_module(tmp_path: Path):
    graph, vi_name = _load(tmp_path, "timeLoop")
    return graph, vi_name, build_netlist_from_graph(graph, vi_name)


def test_lvnet_writes_an_unhandled_node_as_a_function_it_cannot_name(
    tmp_path: Path,
) -> None:
    _, _, module = _timed_loop_module(tmp_path)
    verbose = render_lvnet(module, display_name="T.vi", verbose=True)
    terse = render_lvnet(module, display_name="T.vi")
    assert "    function ?#600 with (stored-class='timeLoop')\n" in verbose
    assert "    function ?#600\n" in terse
    assert "stored-class" not in terse
    assert "'timeLoop'" not in terse


def test_an_unhandled_node_round_trips_through_verbose_lvnet(tmp_path: Path) -> None:
    _, _, module = _timed_loop_module(tmp_path)
    verbose = render_lvnet(module, display_name="T.vi", verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(verbose))
    assert_lossless(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == verbose


def test_json_carries_the_stored_class_of_an_unhandled_node(tmp_path: Path) -> None:
    _, _, module = _timed_loop_module(tmp_path)
    body = netlist_to_dict(module, verbose=True)["body"]
    node = next(i for i in body if i.get("uid") == "600")
    assert node["name"] == "?"
    assert node["settings"]["stored-class"] == "timeLoop"


def test_the_render_hover_and_tooltip_name_an_unhandled_node_as_its_box_does(
    tmp_path: Path,
) -> None:
    graph, vi_name = _load(tmp_path, "timeLoop")
    svg = render_vi(graph, vi_name)
    assert svg is not None
    box = svg[svg.index('class="lv-node" data-node="600"') :].split("</g>")[0]
    assert f"<title>{_TIMED_LOOP}</title>" in box
    help_panel = svg[svg.index('class="lv-help" data-node="600"') :].split("</g>")[0]
    assert f">{_TIMED_LOOP}</text>" in help_panel


def test_json_has_no_stored_class_on_a_function_that_has_none(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, None, beside="decimate")
    body = netlist_to_dict(build_netlist_from_graph(graph, vi_name), verbose=True)
    known = next(i for i in body["body"] if i.get("uid") == _KNOWN)
    assert "stored-class" not in known["settings"]
