"""A structure declares each tunnel as a ``tunnel in<k>`` / ``tunnel out<k>`` line
under its header, and a tunnel a frame leaves unwired is ``<net> unwired`` (lvnet
§8). One tiny diagram per structure family; the text reads back to the same graph
and the same text."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_quoted import LvnetParseError
from lvkit.graph.lvnet_reconstruct import LvnetReconstructError, reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import GammaMerge, NetlistScope
from tests import structure_xml_cases as cases
from tests.structure_diagrams import Views, load
from tests.test_lvnet_identity import _assert_graph_identity


def _round_trips(views: Views) -> None:
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


def test_a_case_declares_its_output_and_input_tunnels(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    lines = views.diagram.splitlines()
    assert lines[:4] == [
        "    case-structure#600:",
        "      in selector : Boolean with (constant=#703) = True",
        "      tunnel in0 : I32 with (constant=#701) = 7",
        "      tunnel out0 : I32",
    ]
    assert "        case-structure#600::out0 unwired" in lines
    _round_trips(views)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    scope = rebuilt.body[0]
    assert isinstance(scope, NetlistScope)
    assert isinstance(scope.outputs[0], GammaMerge)
    (out,) = [t for t in scope.terminals if t.direction == "out"]
    assert out.declared.lv_type is not None
    assert out.declared.lv_type.type_descriptor() == "I32"


def test_a_loop_states_its_tunnel_types_on_their_own_lines(tmp_path: Path) -> None:
    views = load(tmp_path, cases.loop_xml("forLoop"))
    assert views.diagram.splitlines()[:2] == [
        "    for-loop#400:",
        "      in N : I32 with (constant=#701) = 5",
    ]
    _round_trips(views)


def test_a_tunnel_driven_but_not_declared_is_an_error(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    text = views.lvnet.replace("      tunnel out0 : I32\n", "")
    assert text != views.lvnet
    with pytest.raises(LvnetReconstructError, match="not declared"):
        reconstruct_module(parse_lvnet(text))


@pytest.mark.parametrize(
    ("case", "line"),
    [
        (cases.flat_sequence_xml, "      tunnel out0 : I32 with (frame=1)"),
        (cases.stacked_sequence_xml, "      tunnel out0 : I32"),
        (cases.disable_xml, "      tunnel out0 : I32"),
        (cases.event_xml, "      tunnel out0 : I32"),
    ],
)
def test_every_frame_structure_declares_its_output_tunnel(
    tmp_path: Path, case, line: str
) -> None:
    """A Flat Sequence tunnel names the frame it sits on; the others do not."""
    views = load(tmp_path, case())
    declared = [ln for ln in views.diagram.splitlines() if "tunnel out0 :" in ln]
    assert declared == [line]
    _round_trips(views)


def test_a_declaration_is_the_head_the_bare_terminal_id_and_its_type(
    tmp_path: Path,
) -> None:
    views = load(tmp_path, cases.case_xml())
    declared = {
        line.strip()
        for line in views.lvnet.splitlines()
        if line.strip().startswith(("in ", "tunnel "))
    }
    assert "in selector : Boolean with (constant=#703) = True" in declared
    assert "tunnel out0 : I32" in declared
    assert "tunnel in0 : I32 with (constant=#701) = 7" in declared


def test_a_declaration_without_its_type_is_a_grammar_error(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    text = views.lvnet.replace("      tunnel out0 : I32\n", "      tunnel out0\n")
    assert text != views.lvnet
    with pytest.raises(LvnetParseError, match="missing ' : <Type>' clause"):
        parse_lvnet(text)
