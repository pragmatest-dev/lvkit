"""An XNode (e.g. Error Ring) is one node on the block diagram; the
implementation diagram it stores internally is not part of the VI's diagram, so
its nodes, terminals and wires are not collected as the enclosing structure's own."""

# ruff: noqa: F811

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

from lvkit.cache_paths import LibraryRoots
from lvkit.extractor import extract_vi_xml
from lvkit.graph import load_vi_by_path
from lvkit.graph.diff import diff_to_dict
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph
from lvkit.graph.render_lvnet import render_lvnet
from lvkit.load_mode import LoadMode
from lvkit.parser.xnode_interior import drop_xnode_interiors
from lvkit.render import render_vi
from tests.error_diagrams import I32, ErrorViews, Project, Vi, project  # noqa: F401
from tests.lvnet_lossless import assert_lossless
from tests.samples import SAMPLES_ROOT
from tests.test_lvnet_identity import _assert_graph_identity
from tests.timed_codegen_diagrams import timed_loop

_DQMH = SAMPLES_ROOT.joinpath("configurable-dqmh-example")
_MAIN_VI = (
    _DQMH
    / "source"
    / "LabVIEW Data"
    / "DQMH Module Templates"
    / "Source"
    / "Delacor"
    / "ConfigurableQMH"
    / "Main.vi"
)


def test_the_interior_is_taken_out_and_the_xnode_stays() -> None:
    root = ET.fromstring(
        """<r>
          <a class="before" uid="1"/>
          <x class="xNode" uid="2">
            <termList><t class="term" uid="6"/></termList>
            <diagramList><d class="diag" uid="3">
              <nodeList><p class="printf" uid="4"/></nodeList></d></diagramList>
          </x>
          <a class="after" uid="5"/>
        </r>"""
    )
    drop_xnode_interiors(root)
    assert [uid for e in root.iter() if (uid := e.get("uid"))] == ["1", "2", "6", "5"]


def _interior(*terminals: int, wire: bool) -> str:
    """A data node's implementation diagram: a free label, a For Loop, and a
    shift-register node with ``terminals`` and, with ``wire``, a wire from the second
    to the first."""
    terms = "".join(
        f'<SL__arrayElement class="term" uid="{uid}"><dco uid="{uid + 1}" />'
        "</SL__arrayElement>"
        for uid in terminals
    )
    refs = "".join(f'<SL__arrayElement uid="{uid}" />' for uid in reversed(terminals))
    signals = (
        '<signalList elements="1"><SL__arrayElement class="signal" uid="9900">'
        f'<termList elements="2">{refs}</termList></SL__arrayElement></signalList>'
        if wire
        else '<signalList elements="0" />'
    )
    return (
        '<diagramList elements="1"><SL__arrayElement class="diag" uid="9000">'
        '<zPlaneList elements="1"><SL__arrayElement class="label" uid="9002">'
        "<bounds>(0, 0, 20, 90)</bounds>"
        '<textRec class="textHair"><text>"Inside the XNode"</text></textRec>'
        "</SL__arrayElement></zPlaneList>"
        '<nodeList elements="2"><SL__arrayElement class="forLoop" uid="9003">'
        "<bounds>(0, 0, 50, 50)</bounds></SL__arrayElement>"
        '<SL__arrayElement class="sRN" uid="9001">'
        f'<termList elements="{len(terminals)}">{terms}</termList>'
        f"</SL__arrayElement></nodeList>{signals}</SL__arrayElement></diagramList>"
    )


def test_a_data_nodes_interior_is_no_part_of_its_loop(project: Project) -> None:
    def load(name: str, interior: str) -> ErrorViews:
        vi = Vi(name)
        timed = timed_loop(vi)
        nodes = timed.body.nodes
        (at,) = [
            i for i, n in enumerate(nodes) if f'uid="{timed.nodes["right-data"]}"' in n
        ]
        nodes[at] = nodes[at].replace("<bounds>", f"{interior}<bounds>", 1)
        project.add(vi)
        return project.views(name)

    plain = load("Plain.vi", "")
    before = load("Before.vi", _interior(9010, 9020, wire=False))
    after = load("After.vi", _interior(9010, 9020, wire=True))
    for views in (before, after):
        assert views.terse.splitlines()[1:] == plain.terse.splitlines()[1:]
        assert "Inside the XNode" not in views.describe
        assert not [
            n.id for n in views.graph.iter_nodes(views.vi) if "::900" in n.id
        ]
        assert len(views.graph.get_wires(views.vi)) == len(
            plain.graph.get_wires(plain.vi)
        )
        assert not [
            t.id
            for n in views.graph.iter_nodes(views.vi)
            for t in n.terminals
            if t.id.endswith(("::9010", "::9020"))
        ]
    changes = diff_to_dict(before.graph, after.graph, before.vi, after.vi)["changes"]
    assert changes == []


@pytest.mark.needs_samples
def test_nothing_of_an_interior_is_placed_or_drawn() -> None:
    vi = _MAIN_VI.with_name("Start Module.vi")
    if not vi.exists():
        pytest.skip(f"sample corpus VI not present: {vi}")
    bd_xml, _, _ = extract_vi_xml(vi, roots=LibraryRoots())
    interiors = ET.parse(bd_xml).getroot().findall(".//*[@class='xNode']/diagramList")
    interior = {
        end.get("uid")
        for diagram in interiors
        for end in diagram.iterfind(".//*[@class='signal']/termList/SL__arrayElement")
    }
    boxes = {
        e.get("uid")
        for diagram in interiors
        for e in diagram.iterfind(".//SL__arrayElement[bounds]")
    }
    assert interior and boxes
    graph, vi_name = load_vi_by_path(vi, LoadMode.NONE, layout=True)
    layout = graph.get_layout(vi_name)
    assert layout is not None and not layout.node_bounds.keys() & boxes
    svg = render_vi(graph, vi_name)
    assert svg is not None
    drawn = set(re.findall(r'data-sink="([^"]+)"', svg))
    assert drawn and not drawn & interior


@pytest.mark.needs_samples
def test_error_ring_interior_does_not_break_the_strict_round_trip() -> None:
    if not _MAIN_VI.exists():
        pytest.skip(f"sample corpus VI not present: {_MAIN_VI}")
    graph, vi_name = load_vi_by_path(_MAIN_VI, LoadMode.MINIMAL, layout=False)
    module = build_netlist_from_graph(graph, vi_name)
    text = render_lvnet(module, display_name=_MAIN_VI.name, verbose=True)
    reconstructed = reconstruct_module(parse_lvnet(text))
    assert_lossless(module, reconstructed, _MAIN_VI.name)
    _assert_graph_identity(module, reconstructed, _MAIN_VI.name)
    assert render_lvnet(reconstructed, display_name=_MAIN_VI.name, verbose=True) == text
