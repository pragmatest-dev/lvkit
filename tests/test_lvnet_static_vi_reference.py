"""A Static VI Reference's node keeps the type the file stores for its output (spec
§10.2): `VIServerRefnum{VI, connector-pane : ConnectorPane{…}}` for a strict one,
`VIServerRefnum{VI}` for a plain one, named once in `types:` when 2 or more repeat.

Each case is a tiny diagram: one or two Static VI References wired to Increment
nodes (``structure_diagrams.py``), every view asserted and the text read back."""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.models import StaticVIReferenceNode
from tests.lvnet_names import inline_named_types
from tests.structure_diagrams import (
    TYPES,
    Views,
    increment,
    load,
    root_diagram,
    term,
    wire,
)
from tests.test_lvnet_driver_refnums import Case, _control_ref, _round_trips
from tests.test_lvnet_vi_reference_pane import _FOLLOWS, _LABELLED

_PLAIN = Case([_control_ref("0x0002")], "VIServerRefnum{VI}", "VI refnum", {})


def _static_reference(uid: int, label: str, type_id: int) -> str:
    """A Static VI Reference labelled ``label``; its output terminal is ``uid + 1``."""
    return (
        f'<SL__arrayElement class="statVIRef" uid="{uid}">'
        '<termList elements="1">'
        + term(
            uid + 1,
            f'<dco class="bDDCO" uid="{uid + 2}">'
            f"<typeDesc>TypeID({type_id})</typeDesc></dco>",
        )
        + f"</termList>"
        f'<label class="label" uid="{uid + 3}"><partID>16</partID>'
        f'<textRec class="textHair"><text>"{label}"</text></textRec></label>'
        "</SL__arrayElement>"
    )


def _views(tmp_path: Path, case: Case, count: int = 1) -> Views:
    """``count`` Static VI References of the case's type, each wired to an Increment."""
    type_id = len(TYPES) + len(case.types) - 1
    nodes, wires = [], []
    for n in range(count):
        ref_uid, inc_uid = 700 + 10 * n, 810 + 10 * n
        nodes += [
            _static_reference(ref_uid, f"Target{n}.vi", type_id),
            increment(inc_uid, type_id),
        ]
        wires.append(wire(900 + n, ref_uid + 1, inc_uid + 3))
    return load(tmp_path, root_diagram([], nodes, wires), TYPES + case.types)


def test_a_strict_reference_writes_its_stored_type(tmp_path: Path) -> None:
    views = _views(tmp_path, _LABELLED)
    pane = _LABELLED.text
    lvnet = inline_named_types(views.lvnet).splitlines()
    assert f"    vi-server-reference#700 : {pane} with (object='Target0.vi')" in lvnet
    assert f"      in 'x'@1 : {pane} = vi-server-reference#700::value" in lvnet
    terse = inline_named_types(views.terse).splitlines()
    assert f"    vi-server-reference#700 : {pane} with (object='Target0.vi')" in terse
    assert "'VIRefnum'" not in views.lvnet
    _round_trips(views)


def test_a_plain_reference_writes_a_reference_of_class_vi(tmp_path: Path) -> None:
    views = _views(tmp_path, _PLAIN)
    lines = views.lvnet.splitlines()
    assert (
        "    vi-server-reference#700 : VIServerRefnum{VI} with (object='Target0.vi')"
    ) in lines
    assert (
        "      in 'x'@1 : VIServerRefnum{VI} = vi-server-reference#700::value"
    ) in lines
    _round_trips(views)


def test_two_strict_references_of_one_pane_share_a_name(tmp_path: Path) -> None:
    views = _views(tmp_path, _FOLLOWS, count=2)
    pane = _FOLLOWS.text
    lines = views.lvnet.splitlines()
    assert f"    type 'VIServerRefnum 1' : {pane}" in lines
    assert (
        "    vi-server-reference#700 : 'VIServerRefnum 1' with (object='Target0.vi')"
    ) in lines
    assert (
        "    vi-server-reference#710 : 'VIServerRefnum 1' with (object='Target1.vi')"
    ) in lines
    _round_trips(views)


def test_the_graph_node_is_a_static_vi_reference_of_the_stored_type(
    tmp_path: Path,
) -> None:
    views = _views(tmp_path, _LABELLED)
    (node,) = [
        n
        for n in views.graph.iter_nodes(views.vi)
        if isinstance(n, StaticVIReferenceNode)
    ]
    assert node.value == "Target0.vi"
    assert node.lv_type is not None
    assert node.lv_type.server_class is not None
    assert node.lv_type.element_type is not None
    assert node.terminals[0].lv_type == node.lv_type


def test_describe_and_json_show_the_stored_type(tmp_path: Path) -> None:
    views = _views(tmp_path, _LABELLED)
    assert "strictly typed VI refnum" in views.describe
    (component,) = views.json["components"]
    assert component["inputs"][0]["type"]["kind"] == "VIServerRefnum"
    assert component["inputs"][0]["type"]["element"]["kind"] == "ConnectorPane"


def test_the_reader_rejects_a_name_nothing_defines(tmp_path: Path) -> None:
    from lvkit.graph.lvnet_parse import LvnetParseError

    views = _views(tmp_path, _PLAIN)
    damaged = views.lvnet.replace(
        "vi-server-reference#700 : VIServerRefnum{VI}",
        "vi-server-reference#700 : 'VIServerRefnum 1'",
    )
    assert damaged != views.lvnet
    with pytest.raises(LvnetParseError):
        reconstruct_module(parse_lvnet(damaged))
