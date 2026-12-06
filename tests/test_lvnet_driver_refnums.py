"""Reference types written with their stored class, I/O name type and library
(spec §10.2): a strict control or VI reference names its type (`value :` /
`pane :`), a driver reference (DAQmx, VISA, IVI, user-defined) writes its stored
class, its I/O name type and its library, and a control's own record extends them.

Each case is a tiny diagram of one Increment node whose input has the type (and,
for a record, a constant wired to it), written as heap XML (``structure_diagrams.py``):
the type descriptors are decoded by the parser, then lvnet (terse and verbose), JSON
and describe are asserted, and the text is read back to the same graph.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from tests.lvnet_names import inline_named_types
from tests.structure_diagrams import (
    TYPES,
    Views,
    increment,
    load,
    root_diagram,
    srn,
    term,
    wire,
)
from tests.test_lvnet_identity import _assert_graph_identity

_STRING = 2
_I32 = 1
_VOID = (
    '<LVVariant Index="0" HasVarItem2="1" VarType2="0" Version="auto">'
    '<DataType Index="0" Type="Void" Format="inline" /></LVVariant>'
)


def _tag(kind: str, ident: str | None = None) -> str:
    inner = f"<Ident>{ident}</Ident>" if ident is not None else ""
    return (
        f'<TypeDesc Type="Tag" Prop1="0xFFFFFFFF" TagType="{kind}" Format="inline">'
        f"{inner}{_VOID}</TypeDesc>"
    )


def _ref(
    ref_type: str,
    *,
    ident: str | None = None,
    type_name: str | None = None,
    child: int | None = None,
) -> str:
    attrs = f'RefType="{ref_type}"'
    if ident is not None:
        attrs += f' Ident="{ident}" FirstClient="{0 if child is None else 1}"'
    if type_name is not None:
        attrs += f' TypeName="{type_name}"'
    inner = f'<TypeDesc TypeID="{child}" />' if child is not None else ""
    return f'<TypeDesc Type="Refnum" {attrs} Format="inline">{inner}{_VOID}</TypeDesc>'


def _control_ref(flags: str, child: int | None = None) -> str:
    inner = f'<TypeDesc TypeID="{child}" />' if child is not None else ""
    return (
        f'<TypeDesc Type="Refnum" RefType="LVObjCtl" CtlFlags="{flags}">'
        f"{inner}</TypeDesc>"
    )


@dataclass
class Case:
    """The types a case adds after the three the helpers hold (ids 3, 4, ...; the
    last one is the one used), the text its type writes, the descriptor describe
    shows, and what JSON holds for it."""

    types: list[str]
    text: str
    described: str
    json: dict[str, object]
    # Whether a constant of the type is wired to the input (describe then lists
    # it); an I/O name type has no constant of its own.
    constant: bool = True


# What a stored name is: a task, a channel, a VISA resource, an IVI session.
_TASK = Case(
    [
        _tag("DAQmxTaskName"),
        _ref("UsrDefndTag", ident="Task", type_name="NIDAQ", child=3),
    ],
    "UserDefinedTagRefnum{'Task', IOName{daqmx-task-name}, type-name='NIDAQ'}",
    "UsrDefndTag refnum{Tag}",
    {"ref_ident": "Task", "ref_type_name": "NIDAQ"},
)
_CASES = {
    "control reference": Case(
        [_control_ref("0x002E")],
        "VIServerRefnum{MCListbox}",
        "Control refnum",
        {},
    ),
    "strict control reference": Case(
        [_control_ref("0x002E", _I32)],
        "VIServerRefnum{MCListbox, value : I32}",
        "Control refnum{I32}",
        {},
    ),
    "strict control reference of an unknown class": Case(
        [_control_ref("0x0042", _STRING)],
        "VIServerRefnum{?(class-id=66), value : String}",
        "Control refnum{String}",
        {},
    ),
    "strict VI reference": Case(
        [
            '<TypeDesc Type="Function" Format="inline" />',
            _control_ref("0x0002", 3),
        ],
        "VIServerRefnum{VI, connector-pane : ConnectorPane{}}",
        "strictly typed VI refnum",
        {},
    ),
    "task": _TASK,
    "task without an I/O name type": Case(
        [_ref("UsrDefndTag", ident="Task", type_name="NIDAQ")],
        "UserDefinedTagRefnum{'Task', type-name='NIDAQ'}",
        "UsrDefndTag refnum",
        {"ref_ident": "Task", "ref_type_name": "NIDAQ"},
    ),
    "DAQmx property class": Case(
        [_ref("UsrDefndTag", ident="DAQmx System", type_name="NIDAQ")],
        "UserDefinedTagRefnum{'DAQmx System', type-name='NIDAQ'}",
        "UsrDefndTag refnum",
        {"ref_ident": "DAQmx System", "ref_type_name": "NIDAQ"},
    ),
    "user-defined tag with its own name": Case(
        [
            _tag("UserDefined", "IMAQdx"),
            _ref("UsrDefndTag", ident="IMAQdx", type_name="IMAQdx", child=3),
        ],
        "UserDefinedTagRefnum{'IMAQdx', IOName{user-defined, 'IMAQdx'}, "
        "type-name='IMAQdx'}",
        "UsrDefndTag refnum{Tag}",
        {"ref_ident": "IMAQdx", "ref_type_name": "IMAQdx"},
    ),
    "VISA resource": Case(
        [_tag("VISArsrcName"), _ref("VisaRef", ident="Instr", child=3)],
        "VISAResourceNameRefnum{'Instr', IOName{visa-resource-name}}",
        "VISA Resource Name refnum{Tag}",
        {"ref_ident": "Instr"},
    ),
    "VISA resource without an I/O name type": Case(
        [_ref("VisaRef", ident="Instr")],
        "VISAResourceNameRefnum{'Instr'}",
        "VISA Resource Name refnum",
        {"ref_ident": "Instr"},
    ),
    "IVI session": Case(
        [_tag("IVILogicalName"), _ref("IVIRef", ident="niDCPower", child=3)],
        "IVIRefnum{'niDCPower', IOName{ivi-logical-name}}",
        "IVI refnum{Tag}",
        {"ref_ident": "niDCPower"},
    ),
    "user-defined reference": Case(
        [_ref("UsrDefined", ident="XML_Node", type_name="DOMUserDefRef")],
        "UserDefinedRefnum{'XML_Node', type-name='DOMUserDefRef'}",
        "UsrDefined refnum",
        {"ref_ident": "XML_Node", "ref_type_name": "DOMUserDefRef"},
    ),
    "user-defined reference with no class": Case(
        [_ref("UsrDefined", type_name="FPGA Interface Dynamic")],
        "UserDefinedRefnum{type-name='FPGA Interface Dynamic'}",
        "UsrDefined refnum",
        {"ref_type_name": "FPGA Interface Dynamic"},
    ),
    "user-defined tag with no stored class": Case(
        ['<TypeDesc Type="Refnum" RefType="UsrDefTagFlt" Format="inline" />'],
        "UserDefinedTagFltRefnum",
        "UsrDefTagFlt refnum",
        {},
    ),
    "I/O name type alone": Case(
        [
            _tag("DAQmxDeviceName"),
            '<TypeDesc Type="Array" Format="inline">'
            '<Dimension Flags="0x00FF" FixedSize="0xFFFFFF" />'
            '<TypeDesc TypeID="3" /></TypeDesc>',
        ],
        "Array{IOName{daqmx-device-name}}",
        "[Tag]",
        {},
        constant=False,
    ),
    "I/O name type no kind names": Case(
        [_tag("DAQmxUnkn15")],
        "IOName{?(tag-kind=15)}",
        "Tag",
        {"tag_code": 15},
        constant=False,
    ),
    "a kind with no row": Case(
        [_ref("FIFORef", child=_I32)],
        "Refnum{'FIFORef', I32}",
        "FIFORef refnum{I32}",
        {},
    ),
    "a kind with no row and no type": Case(
        [_ref("FIFORef")],
        "Refnum{'FIFORef'}",
        "FIFORef refnum",
        {},
    ),
}


def _plain_constant(type_id: int) -> str:
    return term(
        80,
        f'<dco class="bDConstDCO" uid="81"><typeDesc>TypeID({type_id})</typeDesc>'
        "<ConstValue>00</ConstValue></dco>",
    )


def _views(tmp_path: Path, case: Case, dataspace: str = "", const: str = "") -> Views:
    """The views of an Increment whose input has the case's type, a constant
    (``const``, else one with no record of its own) wired to it."""
    type_id = len(TYPES) + len(case.types) - 1
    nodes = [increment(810, type_id)]
    wires = []
    if case.constant:
        nodes.insert(0, srn(800, [const or _plain_constant(type_id)]))
        wires.append(wire(901, 80, 813))
    return load(
        tmp_path, root_diagram([], nodes, wires), TYPES + case.types, dataspace
    )


def _round_trips(views: Views) -> None:
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet
    terse = reconstruct_module(parse_lvnet(views.terse))
    assert render_lvnet(terse, display_name="T.vi") == views.terse


def _input_json(views: Views) -> dict[str, object]:
    body = views.json["body"]
    (node,) = body
    (terminal,) = node["inputs"]
    return terminal["lv_type"]


@pytest.mark.parametrize("name", sorted(_CASES))
def test_a_reference_type_is_written_read_back_and_shown_in_every_view(
    tmp_path: Path, name: str
) -> None:
    case = _CASES[name]
    views = _views(tmp_path, case)
    lvnet = inline_named_types(views.lvnet)
    assert f"      out 'x+1'@0 : {case.text}" in lvnet.splitlines()
    terse = inline_named_types(views.terse)
    assert f"      out 'x+1' : {case.text}" in terse.splitlines()
    assert any(
        line.startswith(f"      in 'x'@1 : {case.text}") for line in lvnet.splitlines()
    )
    if case.constant:
        assert f"(unnamed): {case.described} = " in views.describe
    (component,) = views.json["components"]
    assert component["inputs"][0]["type"] == case.described
    if case.constant:
        shown = _input_json(views)
        for key, value in case.json.items():
            assert shown[key] == value
    _round_trips(views)


def test_a_reference_in_the_json_keeps_its_stored_class_and_io_name_type(
    tmp_path: Path,
) -> None:
    shown = _input_json(_views(tmp_path, _TASK))
    assert shown["ref_ident"] == "Task"
    assert shown["ref_type_name"] == "NIDAQ"
    assert shown["element_type"]["tag_code"] == 9
    assert "tag_ident" not in shown["element_type"]


def test_a_user_defined_io_name_type_keeps_its_own_name_in_the_json(
    tmp_path: Path,
) -> None:
    shown = _input_json(_views(tmp_path, _CASES["user-defined tag with its own name"]))
    assert shown["element_type"]["tag_code"] == 5
    assert shown["element_type"]["tag_ident"] == "IMAQdx"


def _constant(tag_type: int, variant_index: int, type_id: int) -> str:
    return term(
        80,
        f'<dco class="bDConstDCO" uid="81"><typeDesc>TypeID({type_id})</typeDesc>'
        '<ddo class="stdRefNum" uid="82"><partsList>'
        '<SL__arrayElement class="stdTag" uid="83"><partID>8017</partID>'
        f"<tagType>{tag_type}</tagType><variantIndex>{variant_index}</variantIndex>"
        "<tagDLLPath /><tagDLLName>[NULL]</tagDLLName></SL__arrayElement>"
        "</partsList></ddo><ConstValue>00</ConstValue></dco>",
    )


def _session(index: int, attributes: dict[str, str]) -> str:
    items = "".join(
        f'<LVVariant Name="{name}"><DataFill>{value}</DataFill></LVVariant>'
        for name, value in attributes.items()
    )
    return (
        f'<STR><Section Index="{index}"><LVVariant><Attributes>{items}</Attributes>'
        "</LVVariant></Section></STR>"
    )


def test_a_control_record_extends_the_reference_braces(tmp_path: Path) -> None:
    views = _views(
        tmp_path,
        _TASK,
        _session(2, {"displayFilter": "4104"}),
        _constant(9, 2, 4),
    )
    record = (
        "UserDefinedTagRefnum{'Task', IOName{daqmx-task-name}, type-name='NIDAQ', "
        "variant-index=2, session-class=Session(display-filter=4104)}"
    )
    (line,) = [ln for ln in views.lvnet.splitlines() if "constant-type=" in ln]
    assert f"constant-type={record})" in line
    assert "tag=" not in views.lvnet
    assert "kind=" not in views.lvnet
    _round_trips(views)


def test_the_session_type_class_is_written_as_the_file_stores_it(
    tmp_path: Path,
) -> None:
    case = _CASES["VISA resource"]
    for name, stored in (("same", "Instr"), ("differs", "Serial Instr")):
        views = _views(
            _dir(tmp_path, name),
            case,
            _session(6, {"typeClass": stored}),
            _constant(4, 6, 4),
        )
        assert (
            "constant-type=VISAResourceNameRefnum{'Instr', IOName{visa-resource-name}, "
            f"variant-index=6, session-class=Session(type-class='{stored}')}})"
        ) in views.lvnet
        _round_trips(views)


def test_an_event_registration_row_holds_a_strict_reference(tmp_path: Path) -> None:
    case = Case(
        [
            _control_ref("0x0008", 0),
            '<TypeDesc Type="Refnum" RefType="EventReg" Format="inline">'
            '<TypeDesc TypeID="3" CField4="0x3C00" /></TypeDesc>',
        ],
        "EventRegistrationRefnum{@0 ?(event-type=0x00003C00) : "
        "VIServerRefnum{Boolean, value : Boolean}}",
        "Event Registration refnum",
        {},
    )
    views = _views(tmp_path, case)
    assert case.text in views.lvnet
    _round_trips(views)


def test_the_neighbours_of_these_forms_are_written_as_before(tmp_path: Path) -> None:
    case = Case(
        [
            '<TypeDesc Type="Refnum" RefType="Queue" Format="inline">'
            f'<TypeDesc TypeID="{_I32}" /></TypeDesc>',
        ],
        "QueueRefnum{I32}",
        "Queue refnum{I32}",
        {},
    )
    views = _views(tmp_path, case)
    assert case.text in views.lvnet
    _round_trips(views)


def _dir(parent: Path, name: str) -> Path:
    made = parent / name
    made.mkdir()
    return made


def test_a_control_kind_the_reference_has_no_io_name_type_for_is_written_as_kind(
    tmp_path: Path,
) -> None:
    case = _CASES["VISA resource without an I/O name type"]
    views = _views(
        tmp_path,
        case,
        _session(6, {"typeClass": "Instr"}),
        _constant(4, 6, 3),
    )
    assert (
        "constant-type=VISAResourceNameRefnum{'Instr', "
        "io-name : IOName{visa-resource-name}, "
        "variant-index=6, session-class=Session(type-class='Instr')})"
    ) in views.lvnet
    _round_trips(views)
