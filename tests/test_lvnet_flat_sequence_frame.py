"""A Flat Sequence tunnel carries the frame it sits on (spec §8): written as
``frame=<i>`` in both modes, read back, in JSON, and equal to the frame position
the graph records for the tunnel's inner face. Other structures write none."""

from __future__ import annotations

from pathlib import Path

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.models import SequenceNode
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import NetlistModule, NetlistScope, ScopeTerminal
from lvkit.models import TunnelTerminal
from tests import placement_cases as placement
from tests import structure_xml_cases as structures
from tests.structure_diagrams import Views, load


def _views(tmp_path: Path, xml: str, name: str = "d") -> Views:
    tmp_path = tmp_path / name
    tmp_path.mkdir()
    (tmp_path / "T_FPHb.xml").write_text(placement.FRONT_PANEL, encoding="utf-8")
    return load(tmp_path, xml)


def _tunnel_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.lstrip().startswith("tunnel ")]


def test_flat_sequence_tunnels_write_their_frame(tmp_path: Path) -> None:
    views = _views(tmp_path, structures.flat_sequence_hand_over_xml())
    expected = [
        "      tunnel in0 : I32 with (frame=1) = flat-sequence#1000::out0",
        "      tunnel out0 : I32 with (frame=0)",
    ]
    assert _tunnel_lines(views.lvnet) == expected
    assert _tunnel_lines(views.terse) == expected


def test_flat_sequence_edge_tunnels_write_their_frame(tmp_path: Path) -> None:
    views = _views(tmp_path, structures.flat_sequence_xml())
    assert _tunnel_lines(views.lvnet) == [
        "      tunnel in0 : I32 with (frame=0, constant=#701) = 7",
        "      tunnel out0 : I32 with (frame=1)",
    ]
    assert _tunnel_lines(views.terse) == [
        "      tunnel in0 : I32 with (frame=0) = 7",
        "      tunnel out0 : I32 with (frame=1)",
    ]


def test_flat_sequence_frames_round_trip(tmp_path: Path) -> None:
    for i, xml in enumerate(
        (structures.flat_sequence_hand_over_xml(), structures.flat_sequence_xml())
    ):
        views = _views(tmp_path, xml, f"d{i}")
        module = build_netlist_from_graph(views.graph, views.vi)
        for verbose in (True, False):
            text = render_lvnet(module, display_name="T.vi", verbose=verbose)
            rebuilt = reconstruct_module(parse_lvnet(text))
            assert render_lvnet(rebuilt, display_name="T.vi", verbose=verbose) == text


def test_a_tunnel_frame_is_the_graphs_frame_position(tmp_path: Path) -> None:
    """The model's tunnel frames are the graph's own frame positions, so the text
    cannot drop what the graph holds."""
    views = _views(tmp_path, structures.flat_sequence_hand_over_xml())
    module: NetlistModule = build_netlist_from_graph(views.graph, views.vi)
    sequence = next(
        n for n in views.graph.iter_nodes(views.vi) if isinstance(n, SequenceNode)
    )
    graph_frames = sorted(
        t.frame_position
        for t in sequence.terminals
        if isinstance(t, TunnelTerminal) and t.boundary == "inner"
    )
    scope = next(i for i in module.body if isinstance(i, NetlistScope))
    model_frames = sorted(
        t.frame for t in scope.terminals if isinstance(t, ScopeTerminal)
    )
    assert model_frames == graph_frames == [0, 1]


def test_flat_sequence_frames_reach_json(tmp_path: Path) -> None:
    views = _views(tmp_path, structures.flat_sequence_hand_over_xml())
    found = _frames(views.json)
    assert sorted(found) == [0, 1]


def _frames(node: object) -> list[int]:
    """Every ``frame`` integer a JSON terminal carries."""
    found: list[int] = []
    if isinstance(node, dict):
        if isinstance(node.get("frame"), int) and "mode" in node:
            found.append(node["frame"])
        for value in node.values():
            found += _frames(value)
    elif isinstance(node, list):
        for value in node:
            found += _frames(value)
    return found


def test_other_structures_write_no_frame(tmp_path: Path) -> None:
    stacked = _views(tmp_path, structures.stacked_sequence_xml(), "a")
    for text in (stacked.lvnet, stacked.terse):
        assert "frame=" not in "\n".join(_tunnel_lines(text))
    assert _tunnel_lines(stacked.terse) == [
        "      tunnel in0 : I32 = 7",
        "      tunnel in1 : I32 = 9",
        "      tunnel out0 : I32",
    ]
    loop = _views(tmp_path, structures.loop_xml("forLoop"), "b")
    assert _tunnel_lines(loop.terse) == ["      tunnel in0 : I32 = 7"]
    assert _tunnel_lines(loop.lvnet) == [
        "      tunnel in0 : I32 with (constant=#703) = 7"
    ]
