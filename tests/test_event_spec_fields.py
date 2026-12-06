"""An Event Structure's ``EventSpec`` ``source`` and ``regFlags``, and a Register
For Events row's ``code``: read by the parser and carried into the graph."""

from __future__ import annotations

from pathlib import Path

from lvkit.event_source import EventSourceKind
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import EventStructureNode, PrimitiveNode
from lvkit.parser import parse_vi

_DIAGS = "".join(
    f'<SL__arrayElement class="diag" uid="{110 + i}"><nodeList /></SL__arrayElement>'
    for i in range(5)
)
_STRUCT = (
    "<?xml version='1.0' encoding='utf-8'?>"
    '<SL__rootObject class="oHExt" uid="1"><root class="diag" uid="2"><zPlaneList>'
    '<SL__arrayElement class="eventStruct" uid="100"><termList />'
    f'<diagramList elements="5">{_DIAGS}</diagramList>'
    '<EventNodeEvents elements="5">{specs}</EventNodeEvents>'
    "</SL__arrayElement></zPlaneList></root></SL__rootObject>"
)


def _spec(idx: int, source: int, reg_flags: int | None, type_code: int, **kw) -> str:
    flags = "" if reg_flags is None else f"<regFlags>{reg_flags}</regFlags>"
    return (
        '<SL__arrayElement class="EventSpec">'
        f"<diagramIdx>{idx}</diagramIdx><source>{source}</source>{flags}"
        f"<type>{type_code}</type><ddoUID>{kw.get('ddo', 0)}</ddoUID>"
        f"<dynIndex>{kw.get('dyn', 0)}</dynIndex></SL__arrayElement>"
    )


def _events(tmp_path: Path) -> list:
    # regFlags is stored signed: 0x80000001 reads -2147483647.
    specs = "".join(
        [
            _spec(0, 3, 1, 2, ddo=55),
            _spec(1, 1, -2147483647, 1000, dyn=1),
            _spec(2, 4, 0x104, 1073741825),
            _spec(3, 5, 0, 10),
            _spec(4, 9, None, 7),
        ]
    )
    bd = tmp_path / "Ev_BDHb.xml"
    bd.write_text(_STRUCT.format(specs=specs), encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(bd)
    vi_name = graph.list_vis()[0]
    node = next(
        n for n in graph.top_level_nodes(vi_name) if isinstance(n, EventStructureNode)
    )
    return [event for frame in node.frames for event in frame.events]


def test_event_spec_source_and_reg_flags_reach_the_graph(tmp_path: Path) -> None:
    events = _events(tmp_path)
    assert [e.source_code for e in events] == [3, 1, 4, 5, 9]
    assert [e.source for e in events] == [
        EventSourceKind.FRONT_PANEL,
        EventSourceKind.REGISTERED,
        EventSourceKind.APPLICATION,
        EventSourceKind.THIS_VI,
        None,
    ]
    assert [e.lock_panel for e in events] == [True, True, False, False, None]
    assert [e.reg_flags_other for e in events] == [0, 0x80000000, 0x104, 0, 0]


def test_event_spec_neighbours_unchanged(tmp_path: Path) -> None:
    events = _events(tmp_path)
    assert [e.type_code for e in events] == [2, 1000, 1073741825, 10, 7]
    assert [e.dyn_index for e in events] == [None, 1, None, None, None]
    assert events[0].source_ddo_uid == "55"


_REG = """<?xml version="1.0"?>
<root>
    <node class="eventRegNode" uid="700">
        <termList elements="3">
            <SL__arrayElement class="term" uid="705">
                <dco class="eventRegItem" uid="715">
                    <typeDesc>TypeID(5)</typeDesc><code>03E8</code>
                </dco>
            </SL__arrayElement>
            <SL__arrayElement class="term" uid="706">
                <dco class="eventRegItem" uid="716">
                    <typeDesc>TypeID(6)</typeDesc><code>0C663C00</code>
                </dco>
            </SL__arrayElement>
            <SL__arrayElement class="term" uid="707">
                <dco class="eventRegItem" uid="717">
                    <typeDesc>TypeID(7)</typeDesc>
                </dco>
            </SL__arrayElement>
        </termList>
        <dcoList elements="3">
            <SL__arrayElement uid="715" />
            <SL__arrayElement uid="716" />
            <SL__arrayElement uid="717" />
        </dcoList>
        <nodeName>"Reg Events"</nodeName>
        <oMId>0044</oMId>
    </node>
    <signalList></signalList>
</root>"""


def test_event_reg_item_codes(tmp_path: Path) -> None:
    from lvkit.parser.node_types import EventRegNode

    bd = tmp_path / "Reg_BDHb.xml"
    bd.write_text(_REG, encoding="utf-8")
    vi = parse_vi(bd_xml=bd)
    node = next(n for n in vi.block_diagram.nodes if n.uid == "700")
    assert isinstance(node, EventRegNode)
    assert node.event_row_terminal_uids == ["705", "706", "707"]
    assert node.event_row_codes == (1000, 0x0C663C00, None)


def test_event_reg_item_codes_reach_the_graph(tmp_path: Path) -> None:
    node_xml = _REG[_REG.index("<node") : _REG.index("</node>") + len("</node>")]
    node_xml = node_xml.replace("<node class", "<SL__arrayElement class").replace(
        "</node>", "</SL__arrayElement>"
    )
    bd = tmp_path / "RegG_BDHb.xml"
    bd.write_text(
        '<SL__rootObject class="oHExt" uid="1"><root class="diag" uid="2">'
        f"<zPlaneList>{node_xml}</zPlaneList></root></SL__rootObject>",
        encoding="utf-8",
    )
    graph = InMemoryVIGraph()
    graph.load_vi(bd)
    vi_name = graph.list_vis()[0]
    node = next(
        n for n in graph.top_level_nodes(vi_name) if isinstance(n, PrimitiveNode)
    )
    assert node.event_row_codes == (1000, 0x0C663C00, None)
