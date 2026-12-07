"""Corners the round trip of real VIs found: a comparison with no exemption, a
right shift register listed in its loop, and a call terminal whose callee
terminal is another kind of type."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from lvkit.graph import load_vi_by_path, netlist_compare
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.models import LoopNode
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_compare import compare_models
from lvkit.graph.netlist_models import ConnectorPaneTerminal, WiringRequirement
from lvkit.graph.netlist_structure_io import input_tunnel_outers
from lvkit.load_mode import LoadMode
from lvkit.models import LVType, LVTypeKind, TerminalDirection, TunnelTerminal
from tests.lvnet_lossless import assert_lossless
from tests.samples import SAMPLES_ROOT

_USERLIB = SAMPLES_ROOT / "OpenG/extracted/File Group 0/user.lib"
_WRITE_LINES = (
    SAMPLES_ROOT / "DCAF-DAQModule/source/module/configuration/Write Lines.vi"
)
_FIND_FOCUS = (
    _USERLIB / "_OpenG.lib/appcontrol/appcontrol.llb/Find VI with Focus__ogtk.vi"
)
_GET_CONNECTIONS = (
    SAMPLES_ROOT
    / "measurement-plugin-labview/Source/Example Measurements"
    / "Keysight 34401A DMM Measurement/Keysight 34401A DMM Instrument"
    / "Get Connections.vi"
)


def _pane_item(default: dict[str, str]) -> ConnectorPaneTerminal:
    return ConnectorPaneTerminal(
        name="x",
        type="Line",
        direction="input",
        index=3,
        wiring_requirement=WiringRequirement.RECOMMENDED,
        default=default,
        lv_type=LVType(kind=LVTypeKind.CLUSTER, typedef_name="Lib:Line.ctl"),
    )


def test_the_comparison_has_no_exemption_for_a_named_type() -> None:
    a = _pane_item({"Channel Array": "0"})
    b = _pane_item({"channel": "0"})
    assert [m.key for m in compare_models(a, b)] == ["ConnectorPaneTerminal.default"]  # type: ignore[type-var]
    assert list(inspect.signature(compare_models).parameters) == ["original", "rebuilt"]
    assert not hasattr(netlist_compare, "_VALUE_FIELDS")


def _tunnel(uid: str, tunnel_type: str, boundary: str) -> TunnelTerminal:
    return TunnelTerminal(
        id=uid,
        index=0,
        direction=TerminalDirection.INPUT
        if boundary == "outer"
        else TerminalDirection.OUTPUT,
        tunnel_type=tunnel_type,
        boundary=boundary,
        paired_id="9" if uid == "8" else "8",
    )


def test_a_right_shift_register_is_not_a_plain_input_tunnel() -> None:
    loop = LoopNode(
        id="L::1",
        vi_path="L.vi",
        terminals=[_tunnel("8", "rSR", "outer"), _tunnel("9", "rSR", "inner")],
    )
    assert input_tunnel_outers(loop) == []


@pytest.mark.needs_samples
@pytest.mark.parametrize("path", [_WRITE_LINES, _FIND_FOCUS, _GET_CONNECTIONS])
def test_the_vi_round_trips(path: Path) -> None:
    graph, vi = load_vi_by_path(
        path, LoadMode.MINIMAL, userlib_root=_USERLIB, layout=False
    )
    module = build_netlist_from_graph(graph, vi)
    text = render_lvnet(module, display_name=path.name, verbose=True)
    assert_lossless(module, reconstruct_module(parse_lvnet(text)), path.name)
    if path is _FIND_FOCUS:
        assert "tunnel in7 : 'Cluster 1' unwired" not in text
