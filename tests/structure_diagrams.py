"""Tiny block diagrams with structures, tunnels, constants and front-panel
terminals, written as the heap XML the parser reads.

Every builder takes explicit uids so a test can name the terminals it wires.
A diagram is a root ``diag`` whose structures sit in the ``zPlaneList``, whose
constants sit in a root ``sRN`` and whose wires sit in the ``signalList``.
The VI's types are a flat list (``TypeID(n)`` is position ``n``).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_json import netlist_to_dict

# Type ids of ``TYPES``.
BOOL, I32, STR = 0, 1, 2
TYPES = [
    '<TypeDesc Type="Boolean" />',
    '<TypeDesc Type="NumInt32" />',
    '<TypeDesc Type="String" />',
]
# A diagram with paths loads ``TYPES + PATH_TYPES``.
PATH = 3
PATH_TYPES = ['<TypeDesc Type="Path" />']

_VALUE_HEX = {BOOL: {"True": "01", "False": "00"}, I32: None}


RingSpec = tuple[int, list[str], "list[int] | None"]


def main_xml(types: list[str] = TYPES, dataspace: str = "") -> str:
    names = [t.split('Type="')[1].split('"')[0] for t in types]
    top = "\n".join(
        f'<TypeDesc Index="{i}" FlatTypeID="{i}" />'
        f"<!-- Heap TypeID {i} = Consolidated TypeID {i}: {names[i]} -->"
        for i in range(len(types))
    )
    return (
        "<?xml version='1.0' encoding='utf-8'?>\n<RSRC>\n"
        f"<VCTP><TopLevel>{top}</TopLevel><Section>{''.join(types)}</Section></VCTP>\n"
        f"{dataspace}</RSRC>\n"
    )


def _ref(uid: int) -> str:
    return f'<SL__arrayElement uid="{uid}" />'


def dco(
    cls: str | None,
    uid: int,
    *,
    type_id: int | None = None,
    faces: list[int] | None = None,
    flags: int | None = None,
    extra: str = "",
) -> str:
    """A ``dco``; ``faces`` is the tunnel termList (inner faces, then the outer)."""
    attr = f' class="{cls}"' if cls else ""
    body = ""
    if flags is not None:
        body += f"<objFlags>{flags}</objFlags>"
    if faces is not None:
        listed = "".join(map(_ref, faces))
        body += f'<termList elements="{len(faces)}">{listed}</termList>'
    if type_id is not None:
        body += f"<typeDesc>TypeID({type_id})</typeDesc>"
    return f'<dco{attr} uid="{uid}">{body}{extra}</dco>'


def term(uid: int, dco_xml: str) -> str:
    return f'<SL__arrayElement class="term" uid="{uid}">{dco_xml}</SL__arrayElement>'


def constant(term_uid: int, type_id: int, value: str | int) -> str:
    """A diagram constant (its terminal is ``term_uid``); put it in an ``srn``."""
    if type_id == BOOL:
        hexed = "01" if value in (True, "True") else "00"
    elif type_id == I32:
        hexed = f"{int(value) & 0xFFFFFFFF:08X}"
    else:
        text = str(value).encode("latin-1")
        hexed = f"{len(text):08X}" + text.hex().upper()
    return term(
        term_uid,
        f'<dco class="bDConstDCO" uid="{term_uid + 1}"><typeDesc>TypeID({type_id})'
        f"</typeDesc><ConstValue>{hexed}</ConstValue></dco>",
    )


def path_bytes(path_type: int, components: list[bytes]) -> bytes:
    """A saved Path: ``PTH0``, the length of what follows, the path type (0
    absolute, 1 relative, 2 Not a Path), the component count and each component
    as a length-prefixed string."""
    body = path_type.to_bytes(2, "big") + len(components).to_bytes(2, "big")
    body += b"".join(bytes([len(c)]) + c for c in components)
    return b"PTH0" + len(body).to_bytes(4, "big") + body


def path_constant(term_uid: int, data: bytes) -> str:
    """A Path constant holding the saved bytes ``data`` (``path_bytes``)."""
    return term(
        term_uid,
        f'<dco class="bDConstDCO" uid="{term_uid + 1}"><typeDesc>TypeID({PATH})'
        f"</typeDesc><ConstValue>{data.hex().upper()}</ConstValue></dco>",
    )


def primitive(
    uid: int,
    prim_res_id: int,
    inputs: list[tuple[int, int]],
    *,
    out_type: int,
) -> str:
    """A primitive with one output (index 0, terminal ``uid + 1``) and the given
    ``(index, type id)`` inputs, the n-th at terminal ``uid + 3 + 2 * n``."""
    terminals = term(uid + 1, dco("parm", uid + 2, type_id=out_type, flags=1))
    for n, (index, type_id) in enumerate(inputs):
        terminals += term(
            uid + 3 + 2 * n,
            dco(
                "parm",
                uid + 4 + 2 * n,
                type_id=type_id,
                extra=f"<parmIndex>{index}</parmIndex>",
            ),
        )
    return (
        f'<SL__arrayElement class="prim" uid="{uid}">'
        f'<termList elements="{1 + len(inputs)}">{terminals}</termList>'
        f"<primResID>{prim_res_id}</primResID><primIndex>{uid}</primIndex>"
        "</SL__arrayElement>"
    )


def one_input_primitive(
    uid: int, prim_res_id: int, type_id: int = I32, *, out_type: int | None = None
) -> str:
    """A primitive with one value in (index 1, terminal ``uid + 3``) and one out
    (terminal ``uid + 1``, typed ``out_type``, default ``type_id``)."""
    return primitive(
        uid,
        prim_res_id,
        [(1, type_id)],
        out_type=type_id if out_type is None else out_type,
    )


def increment(uid: int, type_id: int = I32, *, out_type: int | None = None) -> str:
    """An Increment node, a reader of one value. Its handle is
    ``Increment_<uid>``."""
    return one_input_primitive(uid, 1057, type_id, out_type=out_type)


def srn(uid: int, terms: list[str]) -> str:
    """The node that holds a diagram's constants and a structure's inner faces."""
    return (
        f'<SL__arrayElement class="sRN" uid="{uid}">'
        f'<termList elements="{len(terms)}">{"".join(terms)}</termList>'
        "</SL__arrayElement>"
    )


def face(uid: int, tunnel_dco: int) -> str:
    """The inner face of a tunnel as its frame's ``sRN`` holds it: a terminal
    that refers back to the tunnel's ``dco``."""
    return term(uid, f'<dco uid="{tunnel_dco}" />')


def diag(
    uid: int, nodes: list[str] | tuple[str, ...] = (), structures: list[str] = ()
) -> str:
    return (
        f'<SL__arrayElement class="diag" uid="{uid}">'
        f'<zPlaneList elements="{len(structures)}">{"".join(structures)}</zPlaneList>'
        f'<nodeList elements="{len(nodes)}">{"".join(nodes)}</nodeList>'
        '<signalList elements="0" /></SL__arrayElement>'
    )


def wire(uid: int, source: int, dest: int) -> str:
    return (
        f'<SL__arrayElement class="signal" uid="{uid}"><termList elements="2">'
        f"{_ref(source)}{_ref(dest)}</termList></SL__arrayElement>"
    )


def root_diagram(structures: list[str], nodes: list[str], wires: list[str]) -> str:
    return (
        "<?xml version='1.0' encoding='utf-8'?>\n"
        '<SL__rootObject class="oHExt" uid="1"><root class="diag" uid="2">'
        f'<zPlaneList elements="{len(structures)}">{"".join(structures)}</zPlaneList>'
        f'<nodeList elements="{len(nodes)}">{"".join(nodes)}</nodeList>'
        f'<signalList elements="{len(wires)}">{"".join(wires)}</signalList>'
        "</root></SL__rootObject>\n"
    )


@dataclass
class Views:
    """The text every view prints for one diagram."""

    graph: InMemoryVIGraph
    vi: str
    lvnet: str
    terse: str
    describe: str
    json: dict

    @property
    def diagram(self) -> str:
        """The ``block-diagram:`` section of the verbose lvnet, without the
        header line."""
        return self.lvnet.split("  block-diagram:\n", 1)[1].split("\n  types:", 1)[0]


def load(
    tmp_path: Path, xml: str, types: list[str] = TYPES, dataspace: str = ""
) -> Views:
    (tmp_path / "T.xml").write_text(main_xml(types, dataspace), encoding="utf-8")
    bd = tmp_path / "T_BDHb.xml"
    bd.write_text(xml, encoding="utf-8")
    graph = InMemoryVIGraph()
    graph.load_vi(bd)
    vi = graph.list_vis()[0]
    module = build_netlist_from_graph(graph, vi)
    return Views(
        graph,
        vi,
        render_lvnet(module, display_name="T.vi", verbose=True),
        render_lvnet(module, display_name="T.vi"),
        describe_vi(graph, vi),
        netlist_to_dict(module, verbose=True),
    )


# ---------------------------------------------------------------------------
# Structures. Each builder takes the uids it needs and returns the structure's XML;
# a tunnel is ``(outer terminal uid, dco uid)`` and its inner faces come from
# ``faces`` (one terminal uid per frame).
# ---------------------------------------------------------------------------


def tunnel(
    cls: str, outer: int, dco_uid: int, faces: list[int], *, output: bool = False
) -> str:
    """A border terminal with its tunnel ``dco``: ``faces`` are the inner faces
    (one per frame, or the single inner face of a loop), then the outer terminal.
    An ``output`` tunnel is marked as one for the case no wire says so."""
    return term(
        outer,
        dco(
            cls,
            dco_uid,
            type_id=I32,
            faces=[*faces, outer],
            flags=1 if output else None,
        ),
    )


def frame_diagram(uid: int, srn_uid: int, terms: list[str]) -> str:
    """A frame's diagram: one ``sRN`` holds the inner faces and constants."""
    return diag(uid, nodes=[srn(srn_uid, terms)])


def _with_iteration(uid: int, inner: str) -> tuple[str, str]:
    """The loop's iteration terminal ``i``: its ``lCnt`` border element and its
    inner face, a terminal of the body's first ``sRN`` (one is added when the body
    has none)."""
    dco_uid, face_uid = uid + 90001, uid + 90002
    element = (
        f'<loopIndexDCO class="lCnt" uid="{dco_uid}"><termList elements="1">'
        f'<SL__arrayElement uid="{face_uid}" /></termList></loopIndexDCO>'
    )
    inner_face = face(face_uid, dco_uid)
    found = re.search(
        r'(class="sRN" uid="\d+"><termList elements=")(\d+)(">)', inner
    )
    if found is None:
        listed = re.search(r'<nodeList elements="(\d+)">', inner)
        assert listed is not None
        node = srn(uid + 90003, [inner_face])
        count = int(listed[1]) + 1
        inner = inner.replace(
            listed[0], f'<nodeList elements="{count}">{node}', 1
        )
        return element, inner
    inner = inner.replace(
        found[0],
        f"{found[1]}{int(found[2]) + 1}{found[3]}{inner_face}",
        1,
    )
    return element, inner


def loop(kind: str, uid: int, border: list[str], inner: str, extra: str = "") -> str:
    """A ``forLoop`` / ``whileLoop`` with its border terminals, one body diagram and
    ``extra`` direct children (a ``loopTestDCO``); the iteration terminal ``i`` is
    always there."""
    element, inner = _with_iteration(uid, inner)
    extra += element
    return (
        f'<SL__arrayElement class="{kind}" uid="{uid}">'
        f'<termList elements="{len(border)}">{"".join(border)}</termList>'
        f'{extra}<diagramList elements="1">{inner}</diagramList></SL__arrayElement>'
    )


def flat_sequence(uid: int, frames: list[tuple[int, list[str], str]]) -> str:
    """A Flat Sequence; each frame is ``(uid, its edge tunnels, its diagram)``."""
    xml = "".join(
        f'<SL__arrayElement class="sequenceFrame" uid="{fid}">'
        f'<termList elements="{len(edge)}">{"".join(edge)}</termList>'
        f'<diagramList elements="1">{body}</diagramList></SL__arrayElement>'
        for fid, edge, body in frames
    )
    return (
        f'<SL__arrayElement class="flatSequence" uid="{uid}">'
        f'<sequenceList elements="{len(frames)}">{xml}</sequenceList>'
        "</SL__arrayElement>"
    )


def stacked_sequence(uid: int, border: list[str], frames: list[str]) -> str:
    return (
        f'<SL__arrayElement class="seq" uid="{uid}">'
        f'<termList elements="{len(border)}">{"".join(border)}</termList>'
        f'<diagramList elements="{len(frames)}">{"".join(frames)}</diagramList>'
        "</SL__arrayElement>"
    )


# One expression-tree node: its parent's index (``FF`` for the root), its two
# operands (``FF``/``-1`` for a string) and its operator code or string index.
TreeRow = tuple[str, str, str, str]


def expression_tree(rows: list[TreeRow]) -> str:
    """A Conditional Disable frame's expression tree, one ``TreeElt`` per row."""
    nodes = "".join(
        f'<SL__arrayElement class="TreeElt"><Tag0000>{parent}</Tag0000>'
        f"<activeDiag>{left}</activeDiag><activeMarker>{right}</activeMarker>"
        f"<activePlot>{plot}</activePlot></SL__arrayElement>"
        for parent, left, right, plot in rows
    )
    return f'<activeDiag elements="{len(rows)}">{nodes}</activeDiag>'


def condition_tree(operator: str = "FD") -> str:
    """The expression tree of a ``SYMBOL <operator> VALUE`` condition: the
    operator node (code ``operator``; ``FD`` is ``==``) over the two strings."""
    return expression_tree(
        [
            ("FF", "01", "2", operator),
            ("00", "FF", "-1", "00"),
            ("00", "FF", "-1", "01"),
        ]
    )


def disable_structure(
    uid: int,
    border: list[str],
    frames: list[str],
    *,
    conditions: list[list[str]] | None = None,
    operators: list[str] | None = None,
    trees: list[str | None] | None = None,
    type_specialization: bool = False,
) -> str:
    """A Diagram Disable Structure (a ``commentNode`` with subdiagrams); with
    ``conditions`` (each frame's strings, empty for the Default frame) a
    Conditional Disable Structure. A frame's tree is ``trees[n]`` when given,
    else ``SYMBOL <operator> VALUE`` with the code from ``operators`` (``FD``,
    ``==``, when not given); with ``type_specialization`` a Type
    Specialization Structure."""
    selectors = ""
    if conditions is not None:
        codes = operators or ["FD"] * len(conditions)
        given = trees or [None] * len(conditions)
        infos = "".join(
            '<SL__arrayElement class="SelectorInfoElement"><activeDiag><Tag0000>'
            + "".join(
                f"<SL__arrayElement>{token.encode().hex().upper()}</SL__arrayElement>"
                for token in tokens
            )
            + "</Tag0000>"
            + ((tree or condition_tree(code)) if tokens else "")
            + "</activeDiag></SL__arrayElement>"
            for tokens, code, tree in zip(conditions, codes, given, strict=True)
        )
        selectors = f"<commentSelInfoArray>{infos}</commentSelInfoArray>"
    marker = "<Tag0273>00</Tag0273>" if type_specialization else ""
    return (
        f'<SL__arrayElement class="commentNode" uid="{uid}">'
        f'<termList elements="{len(border)}">{"".join(border)}</termList>'
        f'<diagramList elements="{len(frames)}">{"".join(frames)}</diagramList>'
        f"{selectors}{marker}</SL__arrayElement>"
    )


def event_structure(
    uid: int,
    border: list[str],
    frames: list[str],
    types: list[int],
    sources: list[int] | None = None,
    kinds: list[int | None] | None = None,
    reg_flags: list[int] | None = None,
    dyn_indexes: list[int] | None = None,
) -> str:
    """An Event Structure; ``types`` is each frame's event type code and
    ``sources`` the ``ddo`` uid of the control each frame's event is on (0, or
    omitted, for none). ``kinds`` are the stored ``source`` of each event,
    ``reg_flags`` its ``regFlags`` and ``dyn_indexes`` its ``dynIndex``; each is
    left out of the spec when omitted."""

    def optional(tag: str, values: Sequence[int | None] | None, i: int) -> str:
        if values is None or values[i] is None:
            return ""
        return f"<{tag}>{values[i]}</{tag}>"

    specs = "".join(
        '<SL__arrayElement class="EventSpec">'
        f"<diagramIdx>{i}</diagramIdx>"
        f"<ddoUID>{(sources or [0] * len(types))[i]}</ddoUID><type>{code}</type>"
        f"{optional('source', kinds, i)}{optional('regFlags', reg_flags, i)}"
        f"{optional('dynIndex', dyn_indexes, i)}"
        "</SL__arrayElement>"
        for i, code in enumerate(types)
    )
    return (
        f'<SL__arrayElement class="eventStruct" uid="{uid}">'
        f'<termList elements="{len(border)}">{"".join(border)}</termList>'
        f'<diagramList elements="{len(frames)}">{"".join(frames)}</diagramList>'
        f'<EventNodeEvents elements="{len(types)}">{specs}</EventNodeEvents>'
        "</SL__arrayElement>"
    )


EVENT_TIMEOUT, EVENT_VALUE_CHANGE = 1073741825, 1073741826


def front_panel_xml(
    controls: dict[int, str],
    indicators: dict[int, str],
    pane: dict[int, int] | None = None,
    rings: dict[int, RingSpec] | None = None,
    paths: dict[int, bytes] | None = None,
) -> str:
    """The front-panel heap for I32 controls and indicators (``{fPDCO uid: label}``).
    ``pane`` maps connector-pane slot index to the fPDCO uid wired to it; a control
    in no slot is off the pane. Without ``pane`` the heap has no connector pane.
    ``rings`` makes a control a Ring: ``{fPDCO uid: (default, items, own values)}``.
    ``paths`` makes a control a Path: ``{fPDCO uid: its saved default}``."""

    def fpdco(uid: int, label: str, indicator: bool) -> str:
        if rings and uid in rings:
            return ring_fpdco(uid, label, rings[uid])
        if paths and uid in paths:
            return path_fpdco(uid, label, paths[uid], indicator)
        return (
            f'<SL__arrayElement class="fPDCO" uid="{uid}">'
            f"<objFlags>{1 if indicator else 0}</objFlags>"
            f"<typeDesc>TypeID({I32})</typeDesc>"
            f'<ddo class="stdNum" uid="{uid}1"><typeDesc>TypeID({I32})</typeDesc>'
            "<partsList>"
            f'<SL__arrayElement class="label" uid="{uid}2"><textRec class="textHair">'
            f'<text>"{label}"</text></textRec></SL__arrayElement>'
            "</partsList></ddo></SL__arrayElement>"
        )

    both = [
        *(fpdco(u, n, False) for u, n in controls.items()),
        *(fpdco(u, n, True) for u, n in indicators.items()),
    ]
    order = "".join(f'<SL__arrayElement uid="{u}" />' for u in (*controls, *indicators))
    cons = "".join(
        f'<SL__arrayElement class="ConpaneConnection" index="{slot}">'
        f'<ConnectionDCO uid="{fpdco}" /></SL__arrayElement>'
        for slot, fpdco in (pane or {}).items()
    )
    conpane = (
        f'<conPane class="conPane" uid="9"><conId>4800</conId>'
        f"<cons>{cons}</cons></conPane>"
        if pane is not None
        else ""
    )
    return (
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        f"{conpane}<ddoList>{order}</ddoList>"
        f'<paneHierarchy class="pane" uid="3"><zPlaneList>{"".join(both)}'
        "</zPlaneList></paneHierarchy></root></SL__rootObject>"
    )


def fp_terminal(uid: int, fpdco_uid: int) -> str:
    """A front-panel terminal on the diagram (put it in an ``srn``)."""
    return (
        f'<SL__arrayElement class="fPTerm" uid="{uid}">'
        f'<dco uid="{fpdco_uid}"/></SL__arrayElement>'
    )


def reference_constant(
    uid: int, label: str, type_id: int, ddo_uid: int | None = None
) -> str:
    """A Control Reference constant labelled ``label``; terminal ``uid + 1``. With
    ``ddo_uid`` it references the front-panel control whose ``ddo`` has that uid."""
    ddo = f'<ddo uid="{ddo_uid}" />' if ddo_uid is not None else ""
    return (
        f'<SL__arrayElement class="ctlRefConst" uid="{uid}">'
        f'<termList elements="1">'
        + term(
            uid + 1,
            dco("ctlRefDCO", uid + 2, type_id=type_id, flags=1),
        )
        + f"</termList>{ddo}"
        f'<label class="label" uid="{uid + 3}"><partID>16</partID>'
        f'<textRec class="textHair"><text>"{label}"</text></textRec></label>'
        "</SL__arrayElement>"
    )


REFERENCE_TYPES = [
    '<TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="0x0002" />',  # This VI
    '<TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="0x0001" />',  # Application
    '<TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="0x001D" />',  # a control
]
THIS_VI_TYPE, APPLICATION_TYPE, CONTROL_TYPE = 3, 4, 5


VOID_TYPES = [
    '<TypeDesc Type="Void" />',
    '<TypeDesc Type="Void" Format="corrupt-stub" />',
]
VOID, STUB = 3, 4


def ring_item_slots(slots: dict[str, list[int]]) -> str:
    """The default data space that keeps ring item tables: for each ``ringTdOffset``
    (hex text) the slot's Cluster of two arrays, one U32 per item (always 0) and the
    item values (empty for a ring numbered 0, 1, 2, ...). Pass it to ``load``."""
    shift = 2
    fills = ""
    for offset, values in slots.items():
        zeros = "<U32>0</U32>" * max(len(values), 1)
        items = "".join(f"<I32>{v}</I32>" for v in values)
        fills += (
            f'<DataFill TypeID="{int(offset, 16) + shift}"><Cluster>'
            f"<Array><dim>{max(len(values), 1)}</dim>{zeros}</Array>"
            f"<Array><dim>{len(values)}</dim>{items}</Array>"
            "</Cluster></DataFill>"
        )
    return (
        f'<TM80><Section Index="0" IndexShift="{shift}"></Section></TM80>'
        f"<DFDS><Section>{fills}</Section></DFDS>"
    )


def ring_constant(
    term_uid: int,
    value: int,
    items: list[str],
    sparse: list[int] | None = None,
    td_offset: str | None = None,
) -> str:
    """A Ring constant (terminal ``term_uid``) with ``items``; ``sparse`` are the
    items' own values (a ring numbered 0, 1, 2, ... stores none) and ``td_offset``
    names the data-space slot of its item table (see ``ring_item_slots``)."""
    buf = "".join(f'"{item}"' for item in items)
    values = ""
    if sparse:
        elements = "".join(
            f"<SL__arrayElement>{_signed_hex(v)}</SL__arrayElement>" for v in sparse
        )
        values = f"<ringSparseValues>{elements}</ringSparseValues>"
    if td_offset is not None:
        values += f"<ringTdOffset>{td_offset}</ringTdOffset>"
    return term(
        term_uid,
        f'<dco class="bDConstDCO" uid="{term_uid + 1}"><typeDesc>TypeID({I32})'
        f"</typeDesc><ConstValue>{value & 0xFFFFFFFF:08X}</ConstValue>"
        f'<ddo class="stdRing" uid="{term_uid + 2}"><partsList>'
        f'<SL__arrayElement class="multiLabel" uid="{term_uid + 3}">'
        f"<buf>({len(items)}){buf}</buf></SL__arrayElement></partsList>"
        f"{values}</ddo></dco>",
    )


def _signed_hex(value: int) -> str:
    length = 1
    while not -(1 << (8 * length - 1)) <= value < (1 << (8 * length - 1)):
        length += 1
    return value.to_bytes(length, "big", signed=True).hex().upper()


def ring_fpdco(uid: int, label: str, ring: RingSpec) -> str:
    """A Ring control with its default in ``<DefaultData>``."""
    default, items, sparse = ring
    buf = f"({len(items)})" + "".join(f'"{item}"' for item in items)
    values = ""
    if sparse:
        elements = "".join(
            f"<SL__arrayElement>{_signed_hex(v)}</SL__arrayElement>" for v in sparse
        )
        values = f"<ringSparseValues>{elements}</ringSparseValues>"
    data = _default_data((default & 0xFFFFFFFF).to_bytes(4, "big"))
    return (
        f'<SL__arrayElement class="fPDCO" uid="{uid}"><objFlags>0</objFlags>'
        f"<typeDesc>TypeID({I32})</typeDesc>"
        f'<ddo class="stdRing" uid="{uid}1"><typeDesc>TypeID({I32})</typeDesc>'
        "<partsList>"
        f'<SL__arrayElement class="label" uid="{uid}2"><textRec class="textHair">'
        f'<text>"{label}"</text></textRec></SL__arrayElement>'
        f'<SL__arrayElement class="multiLabel" uid="{uid}3">'
        f"<buf>{buf}</buf></SL__arrayElement>"
        f"</partsList>{values}</ddo>"
        f'<DefaultData>"{data}"</DefaultData></SL__arrayElement>'
    )


def _default_data(raw: bytes) -> str:
    """``raw`` as a ``<DefaultData>`` payload: every byte an entity."""
    return "".join(f"&amp;#x{b:02X};" for b in raw)


def path_fpdco(uid: int, label: str, saved: bytes, indicator: bool = False) -> str:
    """A Path control (or indicator) whose default is the saved path ``saved``."""
    return (
        f'<SL__arrayElement class="fPDCO" uid="{uid}">'
        f"<objFlags>{1 if indicator else 0}</objFlags>"
        f"<typeDesc>TypeID({PATH})</typeDesc>"
        f'<ddo class="stdPath" uid="{uid}1"><typeDesc>TypeID({PATH})</typeDesc>'
        "<partsList>"
        f'<SL__arrayElement class="label" uid="{uid}2"><textRec class="textHair">'
        f'<text>"{label}"</text></textRec></SL__arrayElement>'
        "</partsList></ddo>"
        f'<DefaultData>"{_default_data(saved)}"</DefaultData></SL__arrayElement>'
    )
