"""An In Place Element structure's border nodes (Unbundle/Bundle Elements) are
terminals the structure declares (``out get<k>``, ``in put<k>``): a value a border
node supplies to the body is ``in-place-element#<uid>::get<k>``, and a value the
body wires into a border node's input is the drive line
``in-place-element#<uid>::put<k> = <source>``.

Hand-built model so both faces are pinned independently of the sample corpus:
render, parse, reconstruct, and the JSON projection must all carry them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.border_kind import BorderKind
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import (
    InPlaceBorderDrive,
    NetlistFrame,
    NetlistInstance,
    NetlistModule,
    NetlistOutput,
    NetlistScope,
    NetlistTerminalBinding,
    build_netlist_from_graph,
    netlist_to_dict,
)
from lvkit.graph.netlist_models import NodeTerminal, ScopeTerminal, StructureTerminal
from lvkit.graph.render_lvnet import render_lvnet
from tests.lvnet_lossless import assert_lossless
from tests.test_lvnet_identity import _assert_graph_identity, _load

_DCAF_ROOT = Path(".lvkit/cache/samples/DCAF-DAQModule")

_IPES_UID = "77"
_READER_UID = "5"


def _module() -> NetlistModule:
    """One In Place Element structure whose body reads the first border-node
    output (``get0``) and writes the result back into the first border-node
    input (``put0``)."""
    read_net = StructureTerminal(_IPES_UID, BorderKind.IN_PLACE_GET, 0)
    put_net = StructureTerminal(_IPES_UID, BorderKind.IN_PLACE_PUT, 0)
    result = NodeTerminal(node_uid=_READER_UID, name="out", index=0)
    reader = NetlistInstance(
        uid=_READER_UID,
        name="Increment",
        occurrence=None,
        inputs=[NetlistTerminalBinding(name="x", type="I32", net=read_net, index=1)],
        outputs=[NetlistOutput(net=result, type="I32")],
    )
    frame = NetlistFrame(
        label="", value="", is_default=False, body=[reader], passthrough=False
    )
    scope = NetlistScope(
        uid=_IPES_UID,
        kind="inplace",
        frames=[frame],
        terminals=[
            ScopeTerminal(read_net, "out"),
            ScopeTerminal(put_net, "in"),
        ],
        outputs=[InPlaceBorderDrive(net=put_net, value=result)],
    )
    return NetlistModule(vi_name="Synthetic.vi", inputs=[], outputs=[], body=[scope])


def test_both_faces_render_as_structure_scoped_nets() -> None:
    text = render_lvnet(_module(), display_name="Synthetic.vi", verbose=True)
    assert f"in-place-element#{_IPES_UID} :" in text
    assert "  out get0 : ?\n" in text
    assert "  in put0 : ?\n" in text
    assert f"= in-place-element#{_IPES_UID}::get0" in text
    put = f"in-place-element#{_IPES_UID}::put0"
    assert f"{put} = 'Increment'#{_READER_UID}::'out'" in text


def test_both_faces_round_trip_with_graph_identity() -> None:
    module = _module()
    text = render_lvnet(module, display_name="Synthetic.vi", verbose=True)
    reconstructed = reconstruct_module(parse_lvnet(text))
    assert_lossless(module, reconstructed, "Synthetic.vi")
    _assert_graph_identity(module, reconstructed, "Synthetic.vi")
    rerendered = render_lvnet(reconstructed, display_name="Synthetic.vi", verbose=True)
    assert rerendered == text


def test_terse_text_recovers_the_structure_uid_from_the_drive_net() -> None:
    module = _module()
    text = render_lvnet(module, display_name="Synthetic.vi", verbose=False)
    reconstructed = reconstruct_module(parse_lvnet(text))
    scope = reconstructed.body[0]
    assert isinstance(scope, NetlistScope)
    assert scope.uid == _IPES_UID


def test_json_carries_the_drive_as_a_border_input() -> None:
    scope = netlist_to_dict(_module())["body"][0]
    assert scope["scope_kind"] == "inplace"
    [drive] = scope["outputs"]
    assert drive["net"] == f"in-place-element#{_IPES_UID}.put0"
    assert drive["kind"] == "border_input"
    assert drive["value"]["bare"] == "out"


@pytest.mark.needs_samples
def test_in_element_port_value_drives_the_border_node_input() -> None:
    """The outer cluster feeding an In Place Element structure's In Element
    port names the same DCO as the Unbundle By Name border terminal, with no
    wire between them -- it must appear as the drive of that border input."""
    vi_path = _DCAF_ROOT / "source" / "module" / "execution" / "init.vi"
    loaded = _load(vi_path)
    if loaded is None:
        pytest.skip(f"sample corpus VI not present: {vi_path}")
    graph, vi_name = loaded
    text = render_lvnet(
        build_netlist_from_graph(graph, vi_name),
        display_name=vi_path.name,
        verbose=True,
    )
    assert "in-place-element#2331::put0 = " in text
