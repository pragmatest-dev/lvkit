"""Tiny block diagrams holding a Timed Loop or a Timed Sequence with its data nodes,
written the way a file stores them: the structure's own tags name its Input, Output,
Left and Right Data Nodes, the Input and Output Nodes sit beside it and the Left and
Right Data Nodes inside its diagram."""

from __future__ import annotations

from pathlib import Path

from lvkit.graph import InMemoryVIGraph

LOOP = "600"
INPUT = "800"
OUTPUT = "810"
LEFT = "700"
RIGHT = "710"
SEQUENCE = "900"
SEQ_INPUT = "910"
SEQ_OUTPUT = "920"
SEQ_LEFT = 930
SEQ_RIGHT = 940
INSIDE = "720"


def prim(uid: str) -> str:
    """A Random Number node."""
    return f"""
      <SL__arrayElement class="prim" uid="{uid}">
        <primResID>1070</primResID>
        <termList elements="1">
          <SL__arrayElement class="term" uid="{uid}1">
            <dco class="parm" uid="{uid}10"><objFlags>1</objFlags></dco>
          </SL__arrayElement>
        </termList>
        <bounds>(20, 20, 52, 52)</bounds>
      </SL__arrayElement>"""


def data_node(uid: str, interior: str = "") -> str:
    """One of the four data nodes of a timed structure (``interior`` is the diagram
    the XNode stores inside itself)."""
    return f"""
      <SL__arrayElement class="xDataNode" uid="{uid}">
        <termList elements="0" />
        <bounds>(10, 10, 60, 60)</bounds>{interior}
      </SL__arrayElement>"""


def interior_diagram() -> str:
    """A diagram an XNode stores inside itself, holding a constant of its own."""
    return """
        <diagramList elements="1">
          <SL__arrayElement class="diag" uid="990">
            <zPlaneList elements="0" />
            <nodeList>
              <SL__arrayElement class="term" uid="991">
                <dco class="bigDCO" uid="992">
                  <typeDesc>TypeID(0)</typeDesc>
                  <ConstValue>00000007</ConstValue>
                </dco>
              </SL__arrayElement>
            </nodeList>
            <signalList elements="0" />
          </SL__arrayElement>
        </diagramList>"""


def timed_loop(diagrams: int = 1, interior: str = "") -> str:
    """The loop with one conditional terminal (left unwired) and ``diagrams``
    diagrams; the first holds the Left and Right Data Nodes and a Random Number
    node."""
    first = f"""
          <SL__arrayElement class="diag" uid="610">
            <zPlaneList elements="2">{data_node(LEFT, interior)}{data_node(RIGHT)}
            </zPlaneList>
            <nodeList>{prim(INSIDE)}
              <SL__arrayElement uid="{LEFT}" />
              <SL__arrayElement uid="{RIGHT}" />
            </nodeList>
            <signalList elements="0" />
          </SL__arrayElement>"""
    more = "".join(
        f"""
          <SL__arrayElement class="diag" uid="62{i}">
            <zPlaneList elements="0" /><nodeList elements="0" />
            <signalList elements="0" />
          </SL__arrayElement>"""
        for i in range(1, diagrams)
    )
    return f"""
      <SL__arrayElement class="timeLoop" uid="{LOOP}">
        <termList elements="3">
          <SL__arrayElement class="term" uid="601">
            <objFlags>8687680</objFlags>
            <dco class="lTiming" uid="602">
              <objFlags>65544</objFlags>
              <termList elements="2">
                <SL__arrayElement uid="609" /><SL__arrayElement uid="601" />
              </termList>
              <dsw>2048</dsw>
            </dco>
          </SL__arrayElement>
          <SL__arrayElement class="term" uid="603">
            <objFlags>8392768</objFlags>
            <dco class="lTiming" uid="604">
              <objFlags>9</objFlags>
              <termList elements="2">
                <SL__arrayElement uid="611" /><SL__arrayElement uid="603" />
              </termList>
            </dco>
          </SL__arrayElement>
          <SL__arrayElement class="term" uid="605">
            <dco uid="606" />
          </SL__arrayElement>
        </termList>
        <bounds>(60, 100, 340, 240)</bounds>
        <diagramList elements="{diagrams}">{first}{more}
        </diagramList>
        <loopTestDCO class="lTst" uid="606">
          <objFlags>65536</objFlags>
          <termList elements="1"><SL__arrayElement uid="605" /></termList>
        </loopTestDCO>
        <loopIndexDCO class="lCnt" uid="607">
          <termList elements="1"><SL__arrayElement uid="608" /></termList>
        </loopIndexDCO>
        <configNode uid="{INPUT}" />
        <outputNode uid="{OUTPUT}" />
        <loopTimingDCO uid="602" />
        <outputDCO uid="604" />
        <timeDataNodeDMux uid="{LEFT}" />
        <timeDataNodeMux uid="{RIGHT}" />
      </SL__arrayElement>"""


def timed_sequence(frames: int = 1, *, data_nodes: bool = False) -> str:
    """The Timed Sequence with ``frames`` frames, the first holding the Left and
    Right Data Nodes and a Random Number node: ``timeSequence`` > diagram >
    ``timeFlatSequence`` > ``sequenceList`` > ``timeFlatSequenceFrame``. With
    ``data_nodes`` each frame's diagram holds its Left and Right Data Nodes."""
    frame_xml = "".join(
        f"""
              <SL__arrayElement class="timeFlatSequenceFrame" uid="95{i}">
                <bounds>(0, 0, 200, 200)</bounds>
                <diagramList elements="1">
                  <SL__arrayElement class="diag" uid="96{i}">
                    <zPlaneList elements="0" />
                    <nodeList>{prim(INSIDE) if i == 0 else ""}{
            data_node(str(SEQ_LEFT + i)) + data_node(str(SEQ_RIGHT + i))
            if data_nodes
            else ""
        }
                    </nodeList>
                    <signalList elements="0" />
                  </SL__arrayElement>
                </diagramList>
                <timeDataNodeDMux uid="{SEQ_LEFT + i}" />
                <timeDataNodeMux uid="{SEQ_RIGHT + i}" />
              </SL__arrayElement>"""
        for i in range(frames)
    )
    return f"""
      <SL__arrayElement class="timeSequence" uid="{SEQUENCE}">
        <termList elements="0" />
        <bounds>(60, 100, 340, 240)</bounds>
        <diagramList elements="1">
          <SL__arrayElement class="diag" uid="970">
            <zPlaneList elements="1">
              <SL__arrayElement class="timeFlatSequence" uid="980">
                <bounds>(0, 0, 200, 200)</bounds>
                <sequenceList elements="{frames}">{frame_xml}
                </sequenceList>
              </SL__arrayElement>
            </zPlaneList>
            <nodeList elements="0" />
            <signalList elements="0" />
          </SL__arrayElement>
        </diagramList>
        <configNode uid="{SEQ_INPUT}" />
        <outputNode uid="{SEQ_OUTPUT}" />
      </SL__arrayElement>"""


def diagram(structure: str, *siblings: str) -> str:
    """A block diagram holding ``structure`` and the ``siblings`` beside it."""
    return f"""<?xml version='1.0' encoding='utf-8'?>
<SL__rootObject class="oHExt" uid="1">
  <root class="diag" uid="2">
    <zPlaneList elements="{1 + len(siblings)}">{structure}{"".join(siblings)}
    </zPlaneList>
    <nodeList elements="0" />
    <signalList elements="0" />
  </root>
</SL__rootObject>
"""


def load(tmp_path: Path, xml: str) -> tuple[InMemoryVIGraph, str]:
    """The graph of the block diagram ``xml`` and the name of its VI."""
    bd_xml = tmp_path / "Timed_BDHb.xml"
    bd_xml.write_text(xml, encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(bd_xml)
    return graph, graph.list_vis()[0]
