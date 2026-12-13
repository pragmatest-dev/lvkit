"""A node of a class lvkit has no handler for (a Timed Loop) is one problem per
class in every view, and a gap, contents included, where code is generated."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.codegen.builder import build_module
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.graph.models import PrimitiveNode
from lvkit.load_mode import LoadMode
from lvkit.pipeline import generate_python
from lvkit.run_report import (
    EXIT_COMPLETE,
    EXIT_PARTIAL,
    Outcome,
    ProblemKind,
    ProblemStage,
    RunReport,
)

_KNOWN = "300"
_LOOP = "600"
_INSIDE = "700"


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


def _bd_xml(node_class: str | None) -> str:
    """A Random Number node beside ``node_class`` (none: no such node) holding
    another Random Number node on its diagram."""
    unhandled = (
        f"""
      <SL__arrayElement class="{node_class}" uid="{_LOOP}">
        <termList elements="0" />
        <bounds>(60, 100, 140, 240)</bounds>
        <diagramList elements="1">
          <SL__arrayElement class="diag" uid="610">
            <zPlaneList elements="0" />
            <nodeList>{_prim(_INSIDE, 1070)}
            </nodeList>
            <signalList elements="0" />
          </SL__arrayElement>
        </diagramList>
      </SL__arrayElement>"""
        if node_class
        else ""
    )
    return f"""<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList elements="1">{unhandled}
    </zPlaneList>
    <nodeList>{_prim(_KNOWN, 1070)}
      <SL__arrayElement uid="{_LOOP}" />
    </nodeList>
    <signalList elements="0" />
  </root>
</SL__rootObject>
"""


def _load(tmp_path: Path, node_class: str | None) -> tuple[InMemoryVIGraph, str]:
    bd_xml = tmp_path / "Timed_BDHb.xml"
    bd_xml.write_text(_bd_xml(node_class), encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(bd_xml)
    return graph, graph.list_vis()[0]


_TIMED_LOOP = "Timed Loop (`timeLoop`) is not supported yet (node uid 600)"


def test_an_unhandled_class_is_one_load_problem(tmp_path: Path) -> None:
    graph, _ = _load(tmp_path, "timeLoop")
    (problem,) = graph.problems()
    assert (problem.stage, problem.kind, problem.code, problem.reason) == (
        ProblemStage.LOAD,
        ProblemKind.GAP,
        "unsupported_node",
        _TIMED_LOOP,
    )
    assert problem.line == (
        f"warning: {graph.vi_label(tmp_path / 'Timed_BDHb.xml')}: load: "
        f"{_TIMED_LOOP} [unsupported_node]"
    )
    report = RunReport.of(graph.problems())
    assert report.outcome() is Outcome.PARTIAL
    assert report.exit_code() == EXIT_PARTIAL


def test_a_class_lvkit_has_no_name_for_is_named_by_its_stored_class(
    tmp_path: Path,
) -> None:
    graph, _ = _load(tmp_path, "Class0189")
    (problem,) = graph.problems()
    assert problem.reason == "`Class0189` is not supported yet (node uid 600)"


def test_the_nodes_inside_stay_beside_it_in_every_view(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, "timeLoop")
    holder = graph.get_graph_node(f"{vi_name}::{_LOOP}")
    inside = graph.get_graph_node(f"{vi_name}::{_INSIDE}")
    assert isinstance(holder, PrimitiveNode)
    assert inside is not None
    assert holder.unread_contents == [f"{vi_name}::{_INSIDE}"]
    assert inside.parent is None
    lines = describe_vi(graph, vi_name).splitlines()
    assert "timeLoop" in lines
    assert lines.count("Random Number (0-1) [prim 1070]") == 2


def test_generate_makes_the_whole_unhandled_node_one_gap(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    graph, vi_name = _load(tmp_path, "timeLoop")
    source = build_module(graph.get_vi_context(vi_name), vi_name, graph=graph)
    assert source.count("raise NotImplementedError") == 1
    assert "Timed Loop timeLoop has no code generation yet" in source

    bd_xml = tmp_path / "Timed_BDHb.xml"
    generate_python(bd_xml, tmp_path / "out", mode=LoadMode.NONE)
    out = capsys.readouterr()
    assert "bug in lvkit" not in out.err
    assert _TIMED_LOOP in out.err
    assert "generate: " in out.err
    assert "Partial:" in out.out
    assert "Complete:" not in out.out


def test_a_known_node_is_no_problem(tmp_path: Path) -> None:
    graph, vi_name = _load(tmp_path, None)
    assert graph.problems() == []
    assert RunReport.of(graph.problems()).exit_code() == EXIT_COMPLETE
    source = build_module(graph.get_vi_context(vi_name), vi_name, graph=graph)
    assert "NotImplementedError" not in source
