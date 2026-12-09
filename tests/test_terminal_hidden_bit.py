"""A node terminal LabVIEW's Visible Items hides: bit 0x800000 of the ``<term>``'s
``objFlags`` (``labview-binary-format.md``, "A node terminal's hidden bit"). Tiny
block-diagram XML for each node kind the bit was read on, through parser and graph,
and through the one reader a loop's border terminals share."""

from __future__ import annotations

from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.graph.models import LoopNode
from lvkit.graph.netlist_build import build_netlist_from_graph
from lvkit.graph.netlist_json import netlist_to_dict
from lvkit.models import Terminal, TerminalDirection
from lvkit.render.draw import _terminal_is_informative

HIDDEN = 0x800000
SHOWN_FLAGS = 4096
HIDDEN_FLAGS = HIDDEN | 4096


def _term(uid: int, index: int, flags: int, *, output: bool) -> str:
    dco_flags = "<objFlags>1</objFlags>" if output else ""
    return (
        f'<SL__arrayElement class="term" uid="{uid}"><objFlags>{flags}</objFlags>'
        f'<dco class="parm" uid="{uid + 1}">{dco_flags}'
        f"<parmIndex>{index}</parmIndex></dco></SL__arrayElement>"
    )


def _prim_xml(first_flags: int, second_flags: int) -> str:
    terms = _term(11, 1, first_flags, output=False) + _term(
        13, 0, second_flags, output=True
    )
    return (
        "<?xml version='1.0' encoding='utf-8'?>\n"
        '<SL__rootObject class="oHExt" uid="1">'
        '<root class="diag" uid="2"><zPlaneList elements="0" />'
        '<nodeList elements="1"><SL__arrayElement class="prim" uid="10">'
        "<primResID>1057</primResID>"
        f'<termList elements="2">{terms}</termList>'
        '</SL__arrayElement></nodeList><signalList elements="0" /></root>'
        "</SL__rootObject>\n"
    )


def _graph(tmp_path: Path, xml: str) -> tuple[InMemoryVIGraph, str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    bd_xml = tmp_path / "Hidden_BDHb.xml"
    bd_xml.write_text(xml, encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(bd_xml)
    return graph, graph.list_vis()[0]


def _hidden_by_index(graph: InMemoryVIGraph, vi_name: str) -> dict[int, bool]:
    node = next(n for n in graph.top_level_nodes(vi_name) if n.id.endswith("::10"))
    return {t.index: t.hidden for t in node.terminals}


def test_a_node_terminal_with_the_bit_set_is_hidden(tmp_path: Path) -> None:
    graph, vi_name = _graph(tmp_path, _prim_xml(HIDDEN_FLAGS, SHOWN_FLAGS))
    assert _hidden_by_index(graph, vi_name) == {1: True, 0: False}


def test_the_neighbour_terminal_is_not_hidden(tmp_path: Path) -> None:
    graph, vi_name = _graph(tmp_path, _prim_xml(SHOWN_FLAGS, HIDDEN_FLAGS))
    assert _hidden_by_index(graph, vi_name) == {1: False, 0: True}


def test_no_terminal_is_hidden_without_the_bit(tmp_path: Path) -> None:
    graph, vi_name = _graph(tmp_path, _prim_xml(SHOWN_FLAGS, SHOWN_FLAGS))
    assert _hidden_by_index(graph, vi_name) == {1: False, 0: False}


def test_describe_reads_the_same_and_json_marks_the_hidden_terminal(
    tmp_path: Path,
) -> None:
    """Describe does not write the bit: the hidden terminal changes no text. JSON
    marks the terminal ``hidden`` and holds no default for it."""
    shown = _graph(tmp_path / "shown", _prim_xml(SHOWN_FLAGS, SHOWN_FLAGS))
    hidden = _graph(tmp_path / "hidden", _prim_xml(HIDDEN_FLAGS, HIDDEN_FLAGS))
    assert describe_vi(*hidden, verbose=True) == describe_vi(*shown, verbose=True)
    texts = [
        netlist_to_dict(build_netlist_from_graph(*pair), verbose=True)
        for pair in (hidden, shown)
    ]
    marks = [
        {t["index"]: t["hidden"] for t in text["body"][0]["inputs"]} for text in texts
    ]
    assert marks == [{1: True}, {1: False}]
    assert texts[0]["body"][0]["inputs"][0]["default"] is None


def test_a_hidden_terminal_is_not_listed_in_the_connector_panel() -> None:
    kwargs = dict(id="t", index=0, direction=TerminalDirection.INPUT, name="x")
    assert _terminal_is_informative(Terminal(**kwargs))
    assert not _terminal_is_informative(Terminal(**kwargs, hidden=True))


def _loop_xml(flags: int) -> str:
    border = '<loopIndexDCO class="lCnt" uid="30"><objFlags>1</objFlags></loopIndexDCO>'
    srn_term = (
        f'<SL__arrayElement class="term" uid="21"><objFlags>{flags}</objFlags>'
        '<dco uid="30" /></SL__arrayElement>'
    )
    return (
        "<?xml version='1.0' encoding='utf-8'?>\n"
        '<SL__rootObject class="oHExt" uid="1">'
        '<root class="diag" uid="2"><zPlaneList elements="0" />'
        '<nodeList elements="1"><SL__arrayElement class="whileLoop" uid="10">'
        f'<termList elements="0" />{border}'
        '<diagramList><SL__arrayElement class="diag" uid="11"><nodeList>'
        '<SL__arrayElement class="sRN" uid="20">'
        f'<termList elements="1">{srn_term}</termList></SL__arrayElement>'
        "</nodeList></SL__arrayElement></diagramList>"
        '</SL__arrayElement></nodeList><signalList elements="0" /></root>'
        "</SL__rootObject>\n"
    )


def test_a_loop_border_terminal_is_hidden_by_the_same_bit(tmp_path: Path) -> None:
    graph, vi_name = _graph(tmp_path, _loop_xml(HIDDEN_FLAGS))
    loop = next(n for n in graph.top_level_nodes(vi_name) if isinstance(n, LoopNode))
    assert loop.hidden_border_terminals == frozenset({"i"})
    graph, vi_name = _graph(tmp_path / "shown", _loop_xml(SHOWN_FLAGS))
    loop = next(n for n in graph.top_level_nodes(vi_name) if isinstance(n, LoopNode))
    assert loop.hidden_border_terminals == frozenset()
