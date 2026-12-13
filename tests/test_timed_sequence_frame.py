"""A Timed Sequence's frame container is a structure frame, not a node.

LabVIEW stores a Timed Sequence as ``timeSequence`` > diagram >
``timeFlatSequence`` > ``sequenceList`` > ``timeFlatSequenceFrame`` > diagram.
The frame carries node-shaped fields (class, bounds, termList), but it is a
container like a flat sequence's ``sequenceFrame``: it has no geometry of its
own on the diagram, so reading it as a node made ``lvkit render`` decline the
whole VI for "missing geometry"."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph import InMemoryVIGraph
from lvkit.render import render_vi_file
from lvkit.render.scene import build_scene
from tests.samples import SAMPLES_ROOT

_BD_XML = """<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList>
      <SL__arrayElement class="timeSequence" uid="44">
        <termList></termList>
        <bounds>(102, 69, 376, 579)</bounds>
        <diagramList>
          <SL__arrayElement class="diag" uid="89">
            <zPlaneList>
              <SL__arrayElement class="timeFlatSequence" uid="106">
                <bounds>(0, 0, 274, 510)</bounds>
                <sequenceList>
                  <SL__arrayElement class="timeFlatSequenceFrame" uid="134">
                    <termList></termList>
                    <bounds>(0, 0, 274, 510)</bounds>
                    <diagramList>
                      <SL__arrayElement class="diag" uid="169">
                        <zPlaneList>
                          <SL__arrayElement class="prim" uid="92">
                            <primResID>1</primResID>
                            <termList></termList>
                            <bounds>(50, 60, 82, 92)</bounds>
                          </SL__arrayElement>
                        </zPlaneList>
                      </SL__arrayElement>
                    </diagramList>
                  </SL__arrayElement>
                </sequenceList>
              </SL__arrayElement>
            </zPlaneList>
          </SL__arrayElement>
        </diagramList>
      </SL__arrayElement>
    </zPlaneList>
  </root>
</SL__rootObject>
"""


def test_frame_is_not_a_node(tmp_path: Path) -> None:
    bd_xml = tmp_path / "TimedSeq_BDHb.xml"
    bd_xml.write_text(_BD_XML, encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(bd_xml, layout=True)
    vi_name = graph.list_vis()[0]
    ids = {n.id.rsplit("::", 1)[-1] for n in graph.iter_nodes(vi_name)}
    assert ids == {"44", "92"}


def test_timed_sequence_renders(tmp_path: Path) -> None:
    bd_xml = tmp_path / "TimedSeq_BDHb.xml"
    bd_xml.write_text(_BD_XML, encoding="utf-8")
    svg = render_vi_file(bd_xml)
    assert svg is not None
    assert 'data-node="92"' in svg
    graph = InMemoryVIGraph()
    graph.load_vi(bd_xml, layout=True)
    scene = build_scene(graph, graph.list_vis()[0])
    assert scene is not None
    assert [s.node.id.rsplit("::", 1)[-1] for s in scene.structures] == ["44"]


@pytest.mark.needs_samples
def test_corpus_timed_sequence_vi_renders() -> None:
    vi = SAMPLES_ROOT.joinpath(
        "labview_book/code/Style_and_Optimization/调试/解决程序效率低下的瓶颈/"
        "低效率存文件.vi"
    )
    if not vi.exists():
        pytest.skip("labview_book sample not pulled")
    svg = render_vi_file(vi)
    assert svg is not None
    graph = InMemoryVIGraph()
    graph.load_vi(vi, layout=True)
    scene = build_scene(graph, graph.list_vis()[0])
    assert scene is not None
    assert "44" in [s.node.id.rsplit("::", 1)[-1] for s in scene.structures]
