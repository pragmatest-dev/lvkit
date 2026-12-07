"""A type as lvnet text (spec §10.2): each form is written exactly and read back to
an equal ``LVType``; a ``types:`` section lists what the lines use."""

from __future__ import annotations

import dataclasses

import pytest

from lvkit.graph.lvnet_named_types import collect_named_types
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_quoted import LvnetParseError
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_type_read import TypeTable
from lvkit.graph.lvnet_type_write import definition_text, type_text
from lvkit.graph.netlist import render_lvnet
from lvkit.graph.netlist_compare import compare_models
from lvkit.graph.netlist_models import (
    ConnectorPane,
    ConnectorPaneTerminal,
    DependencyKind,
    NetlistConstant,
    NetlistDependency,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistModule,
    NetlistOutput,
    NodeTerminal,
    WiringRequirement,
)
from lvkit.models import (
    ClusterField,
    EnumValue,
    EventRegRow,
    FixedPointFormat,
    LVType,
    LVTypeKind,
)
from lvkit.refnum_kinds import ServerClass


def _prim(underlying: str) -> LVType:
    return LVType(LVTypeKind.PRIMITIVE, underlying_type=underlying)


def _tag(code: int, ident: str | None = None) -> LVType:
    return LVType(
        LVTypeKind.PRIMITIVE, underlying_type="Tag", tag_code=code, tag_ident=ident
    )


def _refnum(ref_type: str | None, **fields: object) -> LVType:
    return LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="Refnum",
        ref_type=ref_type,
        **fields,  # type: ignore[arg-type]
    )


def _array(
    element: LVType | None,
    dims: int | None = 1,
    sizes: tuple[int | None, ...] | None = None,
) -> LVType:
    """An array type as the parser makes it: one size per dimension, ``None`` for
    a variable one; ``sizes`` sets them."""
    if sizes is None and dims is not None:
        sizes = (None,) * dims
    return LVType(
        LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=element,
        dimensions=dims,
        dimension_sizes=sizes,
    )


def _cluster(*fields: ClusterField) -> LVType:
    return LVType(LVTypeKind.CLUSTER, underlying_type="Cluster", fields=list(fields))


def _measure(flavor: str) -> LVType:
    return LVType(
        LVTypeKind.PRIMITIVE, underlying_type="MeasureData", measure_flavor=flavor
    )


_TYPEDEF_ENUM = LVType(
    LVTypeKind.ENUM,
    underlying_type="UnitUInt16",
    values={"Default": EnumValue(0), "Move Selection": EnumValue(1)},
    typedef_name="SupportClass_Action.ctl",
)
_ENTRIES = {"SupportClass_Action.ctl": "Enum{U16, 'Default', 'Move Selection'}"}

_FORMS: list[tuple[str, LVType]] = [
    ("I32", _prim("NumInt32")),
    ("DBL", _prim("NumFloat64")),
    ("U8", _prim("NumUInt8")),
    ("Boolean", _prim("Boolean")),
    ("String", _prim("String")),
    ("Path", _prim("Path")),
    ("Variant", _prim("LVVariant")),
    ("Picture", _prim("Picture")),
    ("Void", _prim("Void")),
    ("TimeStamp", _measure("TimeStamp")),
    ("Waveform{DBL}", _measure("Float64Waveform")),
    ("Waveform{I16}", _measure("Int16Waveform")),
    ("DigitalWaveform", _measure("DigitalWaveform")),
    ("DigitalData", _measure("Digitaldata")),
    ("DynamicData", _measure("Dynamicdata")),
    ("Array{Boolean}", _array(_prim("Boolean"))),
    ("Array{I32, dimensions=2}", _array(_prim("NumInt32"), 2)),
    ("Array{?, dimensions=?}", _array(None, None)),
    ("Array{I32, dimensions=?}", _array(_prim("NumInt32"), None)),
    ("Array{I32, dimension-sizes=[2]}", _array(_prim("NumInt32"), 1, (2,))),
    (
        "Array{DBL, dimensions=2, dimension-sizes=[1024, variable]}",
        _array(_prim("NumFloat64"), 2, (1024, None)),
    ),
    (
        "Array{DBL, dimensions=2, dimension-sizes=[variable, 3]}",
        _array(_prim("NumFloat64"), 2, (None, 3)),
    ),
    (
        "Array{Array{I32, dimension-sizes=[4]}, dimensions=2}",
        _array(_array(_prim("NumInt32"), 1, (4,)), 2),
    ),
    (
        "Cluster{'x' : I16, @1 : String}",
        _cluster(
            ClusterField("x", _prim("NumInt16")),
            ClusterField("field_1", _prim("String"), labelled=False),
        ),
    ),
    ("Cluster{}", _cluster()),
    ("Cluster{?}", LVType(LVTypeKind.CLUSTER, underlying_type="Cluster")),
    (
        "Enum{U16, 'Default', 'Move Selection'}",
        LVType(
            LVTypeKind.ENUM,
            underlying_type="UnitUInt16",
            values={"Default": EnumValue(0), "Move Selection": EnumValue(1)},
        ),
    ),
    (
        "Ring{U8, 'enabled'=0, 'disabled'=1}",
        LVType(
            LVTypeKind.RING,
            underlying_type="NumUInt8",
            values={"enabled": EnumValue(0), "disabled": EnumValue(1)},
        ),
    ),
    ("Enum{?}", LVType(LVTypeKind.ENUM)),
    (
        "Set{I32}",
        LVType(
            LVTypeKind.PRIMITIVE, underlying_type="Set", element_type=_prim("NumInt32")
        ),
    ),
    (
        "Map{key : String, value : I32}",
        LVType(
            LVTypeKind.PRIMITIVE,
            underlying_type="Map",
            element_type=_prim("String"),
            value_type=_prim("NumInt32"),
        ),
    ),
    ("TypeDef{'SupportClass_Action.ctl'}", _TYPEDEF_ENUM),
    (
        "Class{'X.lvclass'}",
        _refnum("UDClassInst", classname="X.lvclass", class_file="X.lvclass"),
    ),
    (
        "Error",
        LVType(
            LVTypeKind.CLUSTER,
            underlying_type="Cluster",
            fields=[
                ClusterField("status", _prim("Boolean")),
                ClusterField("code", _prim("NumInt32")),
                ClusterField("source", _prim("String")),
            ],
        ),
    ),
    (
        "VIServerRefnum{Application}",
        _refnum("LVObjCtl", server_class=ServerClass.APPLICATION),
    ),
    ("VIServerRefnum{VI}", _refnum("LVObjCtl", server_class=ServerClass.VI)),
    ("VIServerRefnum{?}", _refnum("LVObjCtl")),
    (
        "VIServerRefnum{VI, value : I32}",
        _refnum(
            "LVObjCtl", server_class=ServerClass.VI, element_type=_prim("NumInt32")
        ),
    ),
    ("QueueRefnum{I32}", _refnum("Queue", element_type=_prim("NumInt32"))),
    ("NotifierRefnum{DBL}", _refnum("NotifierRef", element_type=_prim("NumFloat64"))),
    ("OccurrenceRefnum", _refnum("Occurrence")),
    ("TCPNetworkConnectionRefnum", _refnum("TCPNetConn")),
    ("VISAResourceNameRefnum", _refnum("VisaRef")),
    (
        "UserEventRefnum{'stop now' : DBL}",
        _refnum(
            "UserEvent", user_event_name="stop now", element_type=_prim("NumFloat64")
        ),
    ),
    (
        "UserEventRefnum{DBL}",
        _refnum("UserEvent", element_type=_prim("NumFloat64")),
    ),
    (
        "IVIRefnum{IOName{ivi-logical-name}}",
        _refnum("IVIRef", element_type=_tag(3)),
    ),
    (
        "IVIRefnum{'niDCPower', IOName{ivi-logical-name}}",
        _refnum("IVIRef", ref_ident="niDCPower", element_type=_tag(3)),
    ),
    ("Refnum", _refnum("Generic")),
    ("Refnum{'Foo'}", _refnum("Foo")),
    ("UserDefinedTagRefnum", _refnum("UsrDefndTag")),
    (
        "EventRegistrationRefnum{'Exit' 'User Event' : Boolean, @1 ?(event-type=0x00000002) : I32}",  # noqa: E501
        _refnum(
            "EventReg",
            event_rows=(
                EventRegRow("Exit", 1000, _prim("Boolean")),
                EventRegRow(None, 2, _prim("NumInt32")),
            ),
        ),
    ),
    (
        '?(reason="its type descriptor could not be read")',
        LVType(
            LVTypeKind.PRIMITIVE, unreadable="its type descriptor could not be read"
        ),
    ),
    ("AlignmentMarker", _prim("AlignmntMarker")),
    ("Pointer", _prim("Ptr")),
    ("PointerTo", _prim("PtrTo")),
    ("ArrayDataPointer", _prim("ArrayDataPtr")),
    ("ArrayInterface", _prim("ArrayInterfc")),
    ("InterfaceToData", _prim("InterfcToData")),
    ("VoidBlock", _prim("VoidBlock")),
]


@pytest.mark.parametrize(("text", "lv_type"), _FORMS, ids=[t for t, _ in _FORMS])
def test_a_type_writes_its_form_and_reads_back_equal(
    text: str, lv_type: LVType
) -> None:
    assert type_text(lv_type) == text
    assert TypeTable(_ENTRIES).read(text) == lv_type


def test_no_type_is_a_question_mark() -> None:
    assert type_text(None) == "?"
    assert TypeTable().read("?") is None


def test_a_dotnet_class_is_one_name() -> None:
    from lvkit.dotnet_types import DotNetType

    lv_type = _refnum(
        "DotNet", dotnet_type=DotNetType.from_qualified("System.String, mscorlib")
    )
    assert type_text(lv_type) == "DotNetRefnum{'System.String, mscorlib'}"
    assert TypeTable().read(type_text(lv_type)) == lv_type
    bare = _refnum("DotNet")
    assert type_text(bare) == "DotNetRefnum"
    assert TypeTable().read("DotNetRefnum") == bare


def test_a_ring_with_sparse_numbers_and_an_enum_with_them_write_each_number() -> None:
    ring = LVType(
        LVTypeKind.RING,
        underlying_type="NumInt32",
        values={"a": EnumValue(5), "b": EnumValue(9)},
    )
    assert type_text(ring) == "Ring{I32, 'a'=5, 'b'=9}"
    assert TypeTable().read(type_text(ring)) == ring


def test_an_enum_with_no_items_is_written_without_items_not_as_unknown() -> None:
    """A stored enum with no items (``{}``) is the item list, empty; ``?`` is
    only for items lvkit does not know (``None``)."""
    empty = LVType(LVTypeKind.ENUM, underlying_type="UnitUInt16", values={})
    unknown = LVType(LVTypeKind.ENUM, underlying_type="UnitUInt16")
    assert type_text(empty) == "Enum{U16}"
    assert type_text(unknown) == "Enum{U16, ?}"
    assert TypeTable().read(type_text(empty)) == empty
    assert TypeTable().read(type_text(unknown)) == unknown


def test_a_name_with_brackets_quotes_and_commas_survives() -> None:
    odd = "it's {a}, 'b' : \"c\" = [d]"
    lv_type = _cluster(ClusterField(odd, _prim("NumInt32")))
    text = type_text(lv_type)
    assert TypeTable().read(text) == lv_type


def test_a_nested_named_type_inside_an_anonymous_cluster_is_a_name() -> None:
    lv_type = _cluster(
        ClusterField("action", _TYPEDEF_ENUM),
        ClusterField("n", _prim("NumInt32")),
    )
    assert (
        type_text(lv_type)
        == "Cluster{'action' : TypeDef{'SupportClass_Action.ctl'}, 'n' : I32}"
    )
    read = TypeTable(_ENTRIES).read(type_text(lv_type))
    assert read == lv_type


def test_a_typedef_array_and_a_typedef_error_cluster_are_named() -> None:
    named_array = LVType(
        LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=_prim("String"),
        dimensions=1,
        typedef_name="Lib.lvlib:errors.ctl",
    )
    assert type_text(named_array) == "TypeDef{'Lib.lvlib:errors.ctl'}"
    assert definition_text(named_array) == "Array{String}"
    error = LVType(
        LVTypeKind.CLUSTER,
        underlying_type="Cluster",
        typedef_name="error.ctl",
        fields=[
            ClusterField("status", _prim("Boolean")),
            ClusterField("code", _prim("NumInt32")),
            ClusterField("source", _prim("String")),
        ],
    )
    assert type_text(error) == "TypeDef{'error.ctl'}"
    assert definition_text(error) == "Error"


def test_a_type_with_text_after_it_is_refused() -> None:
    with pytest.raises(LvnetParseError):
        TypeTable().read("I32 extra")
    with pytest.raises(LvnetParseError):
        TypeTable().read("Nonsense")


@pytest.mark.parametrize(
    ("text", "fixed"),
    [
        (
            "FixedPoint{signed, word-length=32, integer-word-length=16}",
            FixedPointFormat(True, 32, 16),
        ),
        (
            "FixedPoint{unsigned, word-length=8, integer-word-length=8}",
            FixedPointFormat(False, 8, 8),
        ),
        (
            "FixedPoint{signed, word-length=16, integer-word-length=-2}",
            FixedPointFormat(True, 16, -2),
        ),
    ],
)
def test_a_fixed_point_type_reads_back_to_its_format(
    text: str, fixed: FixedPointFormat
) -> None:
    lv_type = TypeTable().read(text)
    assert lv_type is not None
    assert lv_type.fixed_point == fixed
    assert type_text(lv_type) == text


@pytest.mark.parametrize(
    "text",
    [
        "FixedPoint",
        "FixedPoint{signed, word-length=16}",
        "FixedPoint{signed, 16, 8}",
        "FixedPoint{big, word-length=16, integer-word-length=8}",
        "FixedPoint{signed, word-length=x, integer-word-length=8}",
        "FixedPoint{signed, word-length=16, word-length=16}",
        "Array{I32, 2}",
        "Array{I32, dimensions=2, dimension-sizes=[1]}",
        "Array{I32, dimension-sizes=[1, 2]}",
        "Array{I32, dimension-sizes=[x]}",
        "Map{String, I32}",
        "Map{value : I32, key : String}",
    ],
)
def test_a_malformed_fixed_point_array_or_map_type_is_refused(text: str) -> None:
    with pytest.raises(LvnetParseError):
        TypeTable().read(text)


def _module(constant_type: LVType, pane_type: LVType | None) -> NetlistModule:
    terminals = []
    if pane_type is not None:
        terminals.append(
            ConnectorPaneTerminal(
                name="in",
                type="x",
                direction="input",
                index=0,
                wiring_requirement=WiringRequirement.UNKNOWN,
                default=None,
                lv_type=pane_type,
            )
        )
    return NetlistModule(
        vi_name="Synthetic.vi",
        inputs=[],
        outputs=[],
        body=[
            NetlistConstant(
                uid="7",
                type="x",
                value="3",
                lv_type=constant_type,
            )
        ],
        connector_pane=ConnectorPane(pattern_id=None, terminals=terminals),
    )


def test_a_typedef_only_a_constant_uses_is_listed_by_both_modes() -> None:
    module = _module(_TYPEDEF_ENUM, None)
    for verbose in (False, True):
        assert list(collect_named_types(module, verbose=verbose)) == [
            "SupportClass_Action.ctl"
        ]
        text = render_lvnet(module, display_name="Synthetic.vi", verbose=verbose)
        assert (
            "  types:\n    type 'SupportClass_Action.ctl' : "
            "Enum{U16, 'Default', 'Move Selection'}"
        ) in text
        assert "constant#7 : TypeDef{'SupportClass_Action.ctl'} = 3" in text
    assert set(collect_named_types(module, verbose=False)) <= set(
        collect_named_types(module, verbose=True)
    )


def test_a_typedefs_path_is_written_in_its_uses_entry_and_read_back_from_it() -> None:
    scalar = LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="NumUInt32",
        typedef_name="IEColor.ctl",
        typedef_path="./Support/IEColor.ctl",
    )
    module = _module(scalar, scalar)
    module.dependencies.append(
        NetlistDependency(
            DependencyKind.TYPEDEF, "IEColor.ctl", "./Support/IEColor.ctl"
        )
    )
    text = render_lvnet(module, display_name="Synthetic.vi", verbose=True)
    assert "    type-def 'IEColor.ctl' with (path=\"./Support/IEColor.ctl\")" in text
    assert "    type 'IEColor.ctl' : U32\n" in text + "\n"
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert rebuilt.body[0].lv_type == scalar  # type: ignore[union-attr]
    assert rebuilt.body[0].lv_type.typedef_path == "./Support/IEColor.ctl"  # type: ignore[union-attr]
    assert render_lvnet(rebuilt, display_name="Synthetic.vi", verbose=True) == text


def test_a_typedef_with_no_uses_entry_has_no_path_after_reading() -> None:
    scalar = LVType(
        LVTypeKind.PRIMITIVE,
        underlying_type="NumUInt32",
        typedef_name="IEColor.ctl",
        typedef_path="./Elsewhere/IEColor.ctl",
    )
    text = render_lvnet(_module(scalar, scalar), display_name="S.vi", verbose=True)
    assert "./Elsewhere" not in text
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert rebuilt.body[0].lv_type.typedef_path is None  # type: ignore[union-attr]


def test_a_void_terminal_and_an_untyped_one_keep_their_text() -> None:
    assert type_text(_prim("Void")) == "Void"
    module = _module(_prim("Void"), None)
    text = render_lvnet(module, display_name="Synthetic.vi", verbose=True)
    assert 'constant#7 : Void = "3"' in text
    none_text = render_lvnet(
        _module(_prim("NumInt32"), None), display_name="Synthetic.vi", verbose=True
    )
    assert "types:" not in none_text


def test_every_measure_flavor_reads_back_to_itself() -> None:
    from lvkit.measure_flavors import measure_json

    for flavor in sorted(measure_json()["flavors"]):
        lv_type = _measure(flavor)
        assert TypeTable().read(type_text(lv_type)) == lv_type, flavor


def test_an_old_waveform_is_a_waveform_with_no_sample_type() -> None:
    lv_type = _measure("OldFloat64Waveform")
    assert type_text(lv_type) == "Waveform"
    assert TypeTable().read("Waveform") == lv_type


def test_a_flavor_code_the_table_does_not_name_is_measure_data_with_its_code() -> None:
    lv_type = _measure("99")
    assert type_text(lv_type) == "MeasureData{99}"
    assert TypeTable().read("MeasureData{99}") == lv_type
    bare = LVType(LVTypeKind.PRIMITIVE, underlying_type="MeasureData")
    assert type_text(bare) == "MeasureData"
    assert TypeTable().read("MeasureData") == bare


def test_an_unwired_void_slot_of_a_subvi_call_is_not_compared() -> None:
    """The text has no line for a subVI call's unwired ``Void`` slot (the callee's
    connector pane holds it), so the call that holds one and the call rebuilt
    without it are the same node; a ``Void`` output something reads has its line and
    is compared, and any other node's unwired ``Void`` terminal has its line too."""
    error = NetlistOutput(
        net=NodeTerminal(node_uid="5", name="error out", index=0),
        type="Error",
        lv_type=_prim("Boolean"),
    )
    spare = NetlistOutput(
        net=NodeTerminal(node_uid="5", name=None, index=1),
        type="Void",
        read=False,
    )
    read_void = dataclasses.replace(spare, read=True)

    def module(
        *outputs: NetlistOutput, kind: NetlistInstanceKind = NetlistInstanceKind.SUBVI
    ) -> NetlistModule:
        node = NetlistInstance(
            uid="5",
            name="Parse",
            occurrence=None,
            inputs=[],
            outputs=list(outputs),
            kind=kind,
        )
        return NetlistModule(vi_name="T.vi", inputs=[], outputs=[], body=[node])

    with_spare = module(error, spare)
    without = module(error)
    assert [m for m in compare_models(with_spare, without) if m.rule is None] == []
    kept = [m for m in compare_models(module(error, read_void), without)]
    assert [m.detail for m in kept] == ["length"]
    function = NetlistInstanceKind.FUNCTION
    written = compare_models(
        module(error, spare, kind=function), module(error, kind=function)
    )
    assert [m.detail for m in written] == ["length"]
