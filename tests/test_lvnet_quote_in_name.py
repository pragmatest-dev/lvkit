"""A stored name holding ``"`` or ``'`` is written quoted on every lvnet line and
reads back as itself (spec §2.3 "Quoted '...': a name the VI stores")."""

from __future__ import annotations

from pathlib import Path

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_reconstruct_common import parse_source_token
from lvkit.graph.lvnet_settings import settings_after_value, settings_before_operator
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import NodeTerminal, UnresolvedRef
from lvkit.graph.render_lvnet import _LvnetHandles, _source_text
from tests.structure_diagrams import (
    fp_terminal,
    front_panel_xml,
    increment,
    load,
    root_diagram,
    srn,
    wire,
)
from tests.test_lvnet_identity import _assert_graph_identity

_NAME = "Don't \"x\""
_QUOTED = "'Don\\'t \"x\"'"


def test_an_unresolved_reference_terminal_is_a_quoted_name() -> None:
    ref = UnresolvedRef(node_name="999", terminal=_NAME)
    text = _source_text(ref, _LvnetHandles({}))
    assert text == f"999::{_QUOTED}"
    assert parse_source_token(text, {}) == ref


def test_a_no_index_output_terminal_is_a_quoted_name() -> None:
    ref = NodeTerminal(node_uid="7", name=_NAME)
    handles = _LvnetHandles({"7": "node_7"}, output_indices={"7": frozenset()})
    text = _source_text(ref, handles)
    assert text == f"node_7::{_QUOTED}"


def test_settings_move_past_a_name_with_both_quotes() -> None:
    line = f"{_QUOTED} with (inverted=True) = 5"
    after = settings_after_value(line)
    assert after == f"{_QUOTED} = 5 with (inverted=True)"
    assert settings_before_operator(after) == line


def test_a_control_label_with_a_quote_round_trips(tmp_path: Path) -> None:
    label = 'sub" substring'
    (tmp_path / "T_FPHb.xml").write_text(
        front_panel_xml({20: label}, {}, pane={0: 20}), encoding="utf-8"
    )
    xml = root_diagram(
        [increment(10)], [srn(800, [fp_terminal(5020, 20)])], [wire(901, 5020, 13)]
    )
    views = load(tmp_path, xml)
    assert "'sub\" substring'" in views.lvnet
    assert "'sub\" substring'" in views.terse
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet
