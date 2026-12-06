"""Two ways a wire's source is spelled when the diagram does not name it: an
unnamed front-panel control, and a producer that is not there. Both read back to
the same graph.

Each case is a tiny diagram written as heap XML (``structure_diagrams.py``): an
Increment node whose input is wired from the source.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import LvnetReconstructError, reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from tests.structure_diagrams import (
    Views,
    fp_terminal,
    front_panel_xml,
    increment,
    load,
    root_diagram,
    srn,
    wire,
)
from tests.test_lvnet_identity import _assert_graph_identity


def _round_trips(views: Views) -> None:
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


def test_an_unnamed_control_is_read_under_the_name_of_its_row(tmp_path: Path) -> None:
    """The control's fPTerm names a front-panel object the heap does not have."""
    xml = root_diagram(
        [increment(10)],
        [srn(800, [fp_terminal(5010, 99)])],
        [wire(901, 5010, 13)],
    )
    views = load(tmp_path, xml)
    row = (
        "    in 'input'#99 : I32 with (visible=?, disabled=?, "
        "terminal=#5010) ; default ?\n"
    )
    assert row in views.lvnet
    assert "      in 'x'@1 : I32 = front-panel::'input'" in views.lvnet
    _round_trips(views)


def test_a_source_the_diagram_does_not_have_is_spelled_by_uid(tmp_path: Path) -> None:
    xml = root_diagram([increment(10)], [], [wire(901, 999, 13)])
    views = load(tmp_path, xml)
    assert views.diagram.splitlines()[2] == "      in 'x'@1 : I32 = 999::'999'"
    _round_trips(views)


def _two_controls_with_one_label(tmp_path: Path) -> Views:
    """Controls 20 and 30 are both labelled ``x``; Increment_10 reads the first
    (terminal 5020), Increment_20 the second (terminal 5030)."""
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({20: "x", 30: "x"}, {}, pane={0: 20, 1: 30}),
        encoding="utf-8",
    )
    xml = root_diagram(
        [increment(10), increment(20)],
        [srn(800, [fp_terminal(5020, 20), fp_terminal(5030, 30)])],
        [wire(901, 5020, 13), wire(902, 5030, 23)],
    )
    return load(tmp_path, xml)


def test_a_wire_from_a_control_with_a_shared_label_names_its_terminal(
    tmp_path: Path,
) -> None:
    views = _two_controls_with_one_label(tmp_path)
    assert views.diagram == (
        "    function 'Increment'#10 with (primitive-id=1057):\n"
        "      out 'x+1'@0 : I32\n"
        "      in 'x'@1 : I32 = front-panel::'x'#20\n"
        "    function 'Increment'#20 with (primitive-id=1057):\n"
        "      out 'x+1'@0 : I32\n"
        "      in 'x'@1 : I32 = front-panel::'x'#30"
    )
    _round_trips(views)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    nets = [i.inputs[0].net for i in rebuilt.body]  # type: ignore[union-attr]
    assert [(n.terminal_uid, n.front_panel_uid) for n in nets] == [  # type: ignore[union-attr]
        ("5020", "20"),
        ("5030", "30"),
    ]
    module = build_netlist_from_graph(views.graph, views.vi)
    original = [i.inputs[0].net for i in module.body]  # type: ignore[union-attr]
    assert nets == original


def test_terse_text_says_which_control_a_wire_reads(tmp_path: Path) -> None:
    views = _two_controls_with_one_label(tmp_path)
    rebuilt = reconstruct_module(parse_lvnet(views.terse))
    nets = [i.inputs[0].net for i in rebuilt.body]  # type: ignore[union-attr]
    assert [(n.terminal_uid, n.front_panel_uid) for n in nets] == [  # type: ignore[union-attr]
        (None, "20"),
        (None, "30"),
    ]


def test_a_shared_label_read_without_its_terminal_is_an_error(tmp_path: Path) -> None:
    views = _two_controls_with_one_label(tmp_path)
    text = views.lvnet.replace("front-panel::'x'#20", "front-panel::'x'")
    with pytest.raises(LvnetReconstructError, match="without a #<uid>"):
        reconstruct_module(parse_lvnet(text))
