"""A structure declares each tunnel its text names under its header, and a tunnel
a frame leaves unwired is ``<net> unwired`` (lvnet §8). One tiny diagram per
structure family; the text reads back to the same graph and the same text."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_quoted import LvnetParseError
from lvkit.graph.lvnet_reconstruct import LvnetReconstructError, reconstruct_module
from lvkit.graph.lvnet_terminal_line import structure_terminal_line_text
from lvkit.graph.lvnet_terminal_line_read import read_structure_terminal_id
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import GammaMerge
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
        "    case True (constant=#703) (id 600) :",
        "      in selector : Boolean",
        "      out out0 : I32",
        "      in in0 : I32",
    ]
    assert "        case_600::out0 unwired" in lines
    _round_trips(views)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    merge = rebuilt.body[0].outputs[0]  # type: ignore[union-attr]
    assert isinstance(merge, GammaMerge)
    assert merge.tunnel_type.label == "I32"


def test_a_loop_states_its_tunnel_types_on_their_own_lines(tmp_path: Path) -> None:
    views = load(tmp_path, cases.loop_xml("forLoop"))
    assert views.diagram.splitlines()[:2] == [
        "    for-loop (id 400) :",
        "      in in0 : I32",
    ]
    _round_trips(views)


def test_a_tunnel_driven_but_not_declared_is_an_error(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    text = views.lvnet.replace("      out out0 : I32\n", "")
    assert text != views.lvnet
    with pytest.raises(LvnetReconstructError, match="not declared"):
        reconstruct_module(parse_lvnet(text))


@pytest.mark.parametrize(
    "case",
    [
        cases.flat_sequence_xml,
        cases.stacked_sequence_xml,
        cases.disable_xml,
        cases.event_xml,
    ],
)
def test_every_frame_structure_declares_its_output_tunnel(
    tmp_path: Path, case
) -> None:
    views = load(tmp_path, case())
    assert "      out out0 : I32" in views.diagram.splitlines()
    _round_trips(views)


@pytest.mark.parametrize("terminal_id", ["selector", "in0", "out12"])
def test_a_declaration_is_the_bare_terminal_id_one_space_apart(
    tmp_path: Path, terminal_id: str
) -> None:
    views = load(tmp_path, cases.case_xml())
    declared = {
        line.strip()
        for line in views.lvnet.splitlines()
        if line.strip().startswith(("in ", "out "))
    }
    assert "in selector : Boolean" in declared
    assert "out out0 : I32" in declared
    assert "in in0 : I32" in declared
    text = structure_terminal_line_text("in", terminal_id, "Error")
    assert text == f"in {terminal_id} : Error"
    assert read_structure_terminal_id(text[len("in ") :]) == (
        terminal_id,
        len(terminal_id),
    )


def test_a_declaration_without_its_type_is_a_grammar_error(tmp_path: Path) -> None:
    views = load(tmp_path, cases.case_xml())
    text = views.lvnet.replace("      out out0 : I32\n", "      out out0\n")
    assert text != views.lvnet
    with pytest.raises(LvnetParseError, match="missing ' : <Type>' clause"):
        parse_lvnet(text)
