"""A ``Void`` terminal with a wire keeps its line in lvnet, a type the file cannot
read keeps its reason, and a terminal name that needs quoting is quoted wherever it
is written (#181).

Each case is a tiny diagram of Increment nodes (and a Property Node) written as heap
XML (``structure_diagrams.py``): what lvnet, JSON and describe print, and that the
text reads back to the same graph. A function writes a ``Void`` terminal nothing is
wired to as it writes any other.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lvkit.graph import load_vi_by_path
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_compare import compare_models
from lvkit.load_mode import LoadMode
from tests import vi_reference_diagrams as d
from tests.samples import SAMPLES_ROOT
from tests.structure_diagrams import (
    I32,
    STUB,
    TYPES,
    VOID,
    VOID_TYPES,
    Views,
    constant,
    increment,
    load,
    root_diagram,
    srn,
    wire,
)
from tests.test_lvnet_identity import _assert_graph_identity

_UNREADABLE = '?(reason="its type descriptor could not be read")'
_PROPERTY = "Image Parameters : Image Type"


def _round_trips(views: Views) -> None:
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


def _void_chain(tmp_path: Path) -> Views:
    """Increment_10 (Void in nothing is wired to; Void out read by Increment_20),
    Increment_20 (Void in wired; Void out nothing reads), Increment_30 (I32 in
    unwired; out an unreadable type) read by Increment_40."""
    nodes = [
        increment(10, VOID),
        increment(20, VOID),
        increment(30, I32, out_type=STUB),
        increment(40, STUB),
    ]
    xml = root_diagram(
        nodes,
        [srn(800, [constant(701, I32, 7)])],
        [wire(901, 11, 23), wire(902, 31, 43)],
    )
    return load(tmp_path, xml, TYPES + VOID_TYPES)


def test_a_function_writes_every_void_terminal_wired_or_not(
    tmp_path: Path,
) -> None:
    views = _void_chain(tmp_path)
    assert views.diagram.splitlines()[:6] == [
        "    function 'Increment'#10 with (primitive-id=1057):",
        "      out 'x+1'@0 : Void",
        "      in 'x'@1 : Void unwired",
        "    function 'Increment'#20 with (primitive-id=1057):",
        "      out 'x+1'@0 : Void",
        "      in 'x'@1 : Void = 'Increment'#10::'x+1'",
    ]
    _round_trips(views)


def test_a_type_the_file_cannot_read_keeps_its_line_and_says_why(
    tmp_path: Path,
) -> None:
    views = _void_chain(tmp_path)
    assert views.diagram.splitlines()[6:] == [
        "    function 'Increment'#30 with (primitive-id=1057):",
        f"      out 'x+1'@0 : {_UNREADABLE}",
        "      in 'x'@1 : I32 unwired ; default ?",
        "    function 'Increment'#40 with (primitive-id=1057):",
        f"      out 'x+1'@0 : {_UNREADABLE}",
        f"      in 'x'@1 : {_UNREADABLE} = 'Increment'#30::'x+1'",
    ]
    out = next(
        i for i in views.json["body"] if i["name"] == "Increment" and i["uid"] == "30"
    )["outputs"][0]
    assert out["type"]["undecoded"] == [
        {"path": [], "reason": "its type descriptor could not be read"}
    ]
    assert (
        "undecoded"
        not in next(i for i in views.json["body"] if i["uid"] == "10")["outputs"][0][
            "type"
        ]
    )


def test_a_terminal_name_is_quoted_in_its_declaration_and_its_readers(
    tmp_path: Path,
) -> None:
    prop = d.vi_name_property(60, 500, _PROPERTY)
    xml = root_diagram([], [prop, d.close_reference(80)], [d.wire(901, 69, 81)])
    views = load(tmp_path, xml)
    assert f"      out '{_PROPERTY}'@4 : ? with (property-code=" in views.lvnet
    assert f"= property-node#60::'{_PROPERTY}'" in views.lvnet
    _round_trips(views)


def test_an_unreadable_reason_is_a_quoted_literal_whatever_it_says() -> None:
    """The reason sits in a type token on a terminal line; quoted, it cannot be
    taken for the line's own `` : ``, ``, `` or ``default``."""
    reason = 'cut off : here, default "q"'
    text = (
        "vi 'V.vi':\n  front-panel:\n"
        f"    in 'x'@0 : ?(reason=\"{reason.replace(chr(34), chr(92) + chr(34))}\")"
        " ; default 0\n  block-diagram:\n"
    )
    row = parse_lvnet(text).boundary[0]
    assert row.default == "0"
    assert row.type.startswith('?(reason="cut off : here, default ')
    assert row.type.endswith('")')
    assert row.index == 0


_MAIN_UI = (
    SAMPLES_ROOT
    / "JKI-VI-Tester/source/User Interfaces/Graphical Test Runner"
    / "Graphical Test Runner - Main UI - .vi"
)
_POINT_TO_ROW_COLUMN = "invoke-node 'Point To Row Column'#17125"


def _terminal_lines(text: str, header: str) -> list[str]:
    """The Terminal lines of the node whose header starts with ``header``."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.lstrip().startswith(header))
    indent = len(lines[start]) - len(lines[start].lstrip())
    body = []
    for line in lines[start + 1 :]:
        if len(line) - len(line.lstrip()) <= indent:
            break
        body.append(line.strip())
    return body


@pytest.mark.needs_samples
def test_an_invoke_node_writes_its_unwired_void_terminals_in_verbose_only() -> None:
    graph, vi = load_vi_by_path(_MAIN_UI, LoadMode.MINIMAL, layout=False)
    module = build_netlist_from_graph(graph, vi)
    verbose = render_lvnet(module, display_name=_MAIN_UI.name, verbose=True)
    terse = render_lvnet(module, display_name=_MAIN_UI.name, verbose=False)
    assert _terminal_lines(verbose, _POINT_TO_ROW_COLUMN) == [
        "in 'reference'@0 : 'VIServerRefnum 1' with (hidden=True)",
        "out 'reference out'@1 : 'VIServerRefnum 1' with (hidden=True)",
        "in 'error in (no error)'@2 : Error unwired",
        "out 'error out'@3 : Error",
        "out @5 : Void",
        "in @6 : TypeDef{'LVPositionTypeDef.ctl'} = event-data-node#17131::'Coords'",
        "out @7 : Void",
        "in @8 : Void unwired",
        "out @9 : Boolean",
        "in @10 : Void unwired",
        "out @11 : String",
        "in @12 : Void unwired",
        "out @13 : I32",
        "in @14 : Void unwired",
        "out @15 : Boolean",
    ]
    assert _terminal_lines(terse, _POINT_TO_ROW_COLUMN) == [
        "in 'error in (no error)' : Error unwired",
        "out 'error out' : Error",
        "in @6 : TypeDef{'LVPositionTypeDef.ctl'} = event-data-node#17131::'Coords'",
        "out @9 : Boolean",
        "out @11 : String",
        "out @13 : I32",
        "out @15 : Boolean",
    ]
    rebuilt = reconstruct_module(parse_lvnet(verbose))
    assert compare_models(module, rebuilt) == []
