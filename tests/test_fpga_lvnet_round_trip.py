"""The verbose lvnet round trip of FPGA VIs: an XNode Invoke Node keeps its place in
the model, a hidden terminal that holds a constant stays hidden, and a Feedback
Node of delay 3 with no initializer holds an array."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import NetlistInstance, NetlistInstanceKind
from lvkit.load_mode import LoadMode
from tests.lvnet_lossless import assert_lossless
from tests.samples import SAMPLES_ROOT

_TOOLKIT = SAMPLES_ROOT / "niveristand-engine-simulation-toolkit-fpga-ip"
_REGISTER_READ = _TOOLKIT / "Testing" / "Simulation FPGA" / "Gen Event.vi"
_HIDDEN_CONSTANT = _TOOLKIT / "Testing" / "Old Data Replay Run Test.vi"
_DELAYED_FEEDBACK = SAMPLES_ROOT / "PLL-on-FPGA" / "USB7856" / "interpolate-phase.vi"


def _round_trip(path: Path):  # noqa: ANN202
    graph, vi = load_vi_by_path(path, LoadMode.MINIMAL, layout=False)
    module = build_netlist_from_graph(graph, vi)
    verbose = render_lvnet(module, display_name="X.vi", verbose=True)
    rebuilt = reconstruct_module(parse_lvnet(verbose))
    assert_lossless(module, rebuilt, path.name)
    return module


@pytest.mark.needs_samples
def test_an_xnode_invoke_node_round_trips() -> None:
    module = _round_trip(_REGISTER_READ)
    (invoke,) = [
        item
        for item in module.body
        if isinstance(item, NetlistInstance)
        and item.kind is NetlistInstanceKind.INVOKE_NODE
    ]
    assert invoke.name == "Invoke Node"
    assert invoke.object_name == "Register Read"


@pytest.mark.needs_samples
def test_a_hidden_terminal_with_a_constant_round_trips() -> None:
    _round_trip(_HIDDEN_CONSTANT)


@pytest.mark.needs_samples
def test_a_delayed_feedback_node_with_no_initializer_round_trips() -> None:
    _round_trip(_DELAYED_FEEDBACK)
