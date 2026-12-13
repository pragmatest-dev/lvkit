"""The verbose lvnet round trip of FPGA VIs: an XNode Invoke Node keeps its place in
the model, a hidden terminal that holds a constant stays hidden, a Feedback Node of
delay 3 with no initializer holds an array and a Feedback Node's enable wire is
written and read back."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from lvkit.cache_paths import LibraryRoots
from lvkit.extractor import resolve_extracted
from lvkit.graph import load_vi_by_path
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import (
    NetlistFeedback,
    NetlistInstance,
    NetlistInstanceKind,
)
from lvkit.load_mode import LoadMode
from lvkit.parser.layout import absolute_coordinates, build_layout_from_root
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


_ENABLED = [
    _TOOLKIT / "IP Source" / "APU" / "APU Counters.vi",
    SAMPLES_ROOT / "PLL-on-FPGA" / "USB7856" / "LP core 3ch.vi",
    SAMPLES_ROOT / "PLL-on-FPGA" / "USB7856" / "notch core 3ch.vi",
]


@pytest.mark.needs_samples
@pytest.mark.parametrize("path", _ENABLED, ids=lambda p: p.name)
def test_a_feedback_node_enable_wire_round_trips(path: Path) -> None:
    module = _round_trip(path)
    enabled = [item for item in _feedback_nodes(module.body) if item.enable is not None]
    assert enabled


def _feedback_nodes(items):  # noqa: ANN001, ANN202
    for item in items:
        if isinstance(item, NetlistFeedback):
            yield item
        for frame in getattr(item, "frames", ()):
            yield from _feedback_nodes(frame.body)
        yield from _feedback_nodes(getattr(item, "body", ()))


@pytest.mark.needs_samples
def test_the_enable_terminal_is_where_the_file_bounds_it() -> None:
    """``notch core 3ch.vi``'s Feedback Node #6277 stores its enable terminal (term
    #6296) as the full-width band ``(701, -711, 713, -672)`` between its two cells;
    a wire reaches the node at the middle of that band."""
    path = SAMPLES_ROOT / "PLL-on-FPGA" / "USB7856" / "notch core 3ch.vi"
    bd_xml = resolve_extracted(path, roots=LibraryRoots())[0]
    layout = build_layout_from_root(
        ET.parse(bd_xml).getroot(), absolute_coordinates=absolute_coordinates(bd_xml)
    )
    assert layout.node_bounds["6296"] == (-711.0, 701.0, -672.0, 713.0)
    assert layout.terminal_centers["6296"] == (-710.5, 707.0)
