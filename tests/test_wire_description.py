"""A wire's description (the first string of its signal's ``description``) is read by
the parser and carried on the graph's wire."""

from __future__ import annotations

from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.parser import parse_vi


def _prim(uid: int, term: int, output: bool) -> str:
    flags = 1 if output else 0
    return (
        f'<SL__arrayElement class="prim" uid="{uid}"><primResID>1711</primResID>'
        f'<termList elements="1"><SL__arrayElement class="term" uid="{term}">'
        f"<objFlags>{flags}</objFlags>"
        f'<dco class="parm" uid="{term + 1000}"><objFlags>{flags}</objFlags></dco>'
        "</SL__arrayElement></termList></SL__arrayElement>"
    )


_BD = (
    "<?xml version='1.0' encoding='utf-8'?>"
    '<SL__rootObject class="oHExt" uid="1"><root class="diag" uid="2">'
    '<zPlaneList elements="0" /><nodeList elements="7">'
    + _prim(10, 11, True)
    + _prim(20, 21, False)
    + _prim(30, 31, False)
    + _prim(40, 41, True)
    + _prim(50, 51, False)
    + _prim(60, 61, True)
    + _prim(70, 71, False)
    + "</nodeList>"
    '<signalList elements="3">'
    '<SL__arrayElement class="signal" uid="487"><termList elements="3">'
    '<SL__arrayElement uid="11" /><SL__arrayElement uid="21" />'
    '<SL__arrayElement uid="31" /></termList>'
    '<description class="cLStrObj" uid="1374"><strings elements="1">'
    '<SL__arrayElement>"count of items\nsecond line"</SL__arrayElement>'
    "</strings></description></SL__arrayElement>"
    '<SL__arrayElement class="signal" uid="488"><termList elements="2">'
    '<SL__arrayElement uid="41" /><SL__arrayElement uid="51" />'
    "</termList></SL__arrayElement>"
    '<SL__arrayElement class="signal" uid="489"><termList elements="2">'
    '<SL__arrayElement uid="61" /><SL__arrayElement uid="71" />'
    "</termList>"
    '<description class="cLStrObj" uid="1375"><strings elements="2">'
    "<SL__arrayElement>[NULL]</SL__arrayElement>"
    '<SL__arrayElement>"a tip"</SL__arrayElement>'
    "</strings></description></SL__arrayElement>"
    "</signalList></root></SL__rootObject>"
)


def _write(tmp_path: Path) -> Path:
    path = tmp_path / "Wires_BDHb.xml"
    path.write_text(_BD, encoding="utf-8")
    return path


def test_the_parser_reads_a_description_into_every_wire_of_the_signal(
    tmp_path: Path,
) -> None:
    vi = parse_vi(bd_xml=_write(tmp_path))
    by_uid = {w.uid: w.description for w in vi.block_diagram.wires}
    assert by_uid["487"] == "count of items\nsecond line"
    assert by_uid["487_1"] == "count of items\nsecond line"
    assert by_uid["488"] == ""
    assert by_uid["489"] == ""
    assert len(by_uid) == 4


def test_the_graph_wire_carries_the_description(tmp_path: Path) -> None:
    graph = InMemoryVIGraph()
    graph.load_vi(_write(tmp_path))
    vi_name = graph.list_vis()[0]
    wires = graph.get_wires(vi_name)
    by_dest = {w.dest.terminal_id.split("::")[-1]: w.description for w in wires}
    assert by_dest == {
        "21": "count of items\nsecond line",
        "31": "count of items\nsecond line",
        "51": "",
        "71": "",
    }
