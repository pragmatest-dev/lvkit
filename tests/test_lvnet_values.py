"""The lvnet text of a number and of the scalar values (spec §2.2, §10.3): what the
writer prints for each, that the reader gives the value back, and the same on a tiny
diagram in verbose lvnet read back to the same graph."""

from __future__ import annotations

import datetime
import struct
from pathlib import Path

import hightime
import pytest

from lvkit.graph.lvnet_number import number_text, read_number
from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_reconstruct_common import (
    LvnetReconstructError,
    parse_pane_default,
    parse_source_token,
)
from lvkit.graph.lvnet_value_read import is_scalar_value_text, read_scalar
from lvkit.graph.lvnet_value_write import scalar_text, value_text
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_models import (
    ConnectorPane,
    ConstantRef,
    NetlistConstant,
    NetlistModule,
)
from lvkit.models import (
    TIMESTAMP_FLAVOR,
    ClusterField,
    ComplexValue,
    EmptyArray,
    EnumValue,
    LVType,
    LVTypeKind,
    StructuredValue,
    UndecodedValue,
    VariantData,
)
from lvkit.picture_records import PictureData, PictureRecord
from tests.lvnet_lossless import assert_lossless
from tests.structure_diagrams import (
    I32,
    TYPES,
    Views,
    increment,
    load,
    srn,
    term,
    wire,
)
from tests.structure_diagrams import root_diagram as diagram
from tests.test_lvnet_identity import _assert_graph_identity


def _prim(name: str) -> LVType:
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=name)


_BOOLEAN = _prim("Boolean")
_STRING = _prim("String")
_DBL = _prim("NumFloat64")
_SGL = _prim("NumFloat32")
_EXT = _prim("NumFloatExt")
_U8 = _prim("NumUInt8")
_PATH = _prim("Path")
_REFNUM = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="Refnum", ref_type="Queue")
_VOID = _prim("Void")


def _enum(kind: LVTypeKind) -> LVType:
    return LVType(
        kind=kind,
        underlying_type="NumUInt8",
        values={
            "Enabled": EnumValue(value=0),
            "Disabled and Grayed Out": EnumValue(value=2),
        },
    )


@pytest.mark.parametrize(
    ("leaf", "underlying", "written"),
    [
        ("inf", "NumFloat32", "Inf"),
        ("-inf", "NumFloat32", "-Inf"),
        ("nan", "NumFloat32", "NaN"),
        ("inf", "NumFloat64", "Inf"),
        ("-inf", "NumFloat64", "-Inf"),
        ("nan", "NumFloat64", "NaN"),
        ("inf", "NumFloatExt", "Inf"),
        ("1e-05", "NumFloat64", "1e-5"),
        ("1.5e+16", "NumFloat64", "1.5e16"),
        ("1e-05", "NumFloatExt", "1e-5"),
        ("1234.56005859375", "NumFloat32", "1234.56"),
        ("123.45600128173828", "NumFloat32", "123.456"),
        ("-1234.56005859375", "NumFloat32", "-1234.56"),
        ("0.0", "NumFloat32", "0.0"),
        ("-0.0", "NumFloat64", "-0.0"),
        ("42.0", "NumFloat64", "42.0"),
        ("42.0", "UnitFloat64", "42.0"),
        ("1234.56789012345", "NumFloat64", "1234.56789012345"),
        ("16448250", "NumUInt32", "16448250"),
        ("-7", "NumInt8", "-7"),
    ],
)
def test_a_number_is_written_as_stored_and_read_back(
    leaf: str, underlying: str, written: str
) -> None:
    assert number_text(leaf, underlying) == written
    read = read_number(written, underlying)
    assert float(read) == float(leaf) or (read == leaf == "nan")
    if underlying != "NumFloat32":
        assert read == leaf


def test_a_single_reads_back_as_its_widened_double() -> None:
    assert read_number("1234.56", "NumFloat32") == "1234.56005859375"
    assert read_number("-1234.56", "NumFloat32") == "-1234.56005859375"
    assert read_number("1e-5", "NumFloat64") == "1e-05"
    assert read_number("1e-5", "NumFloatExt") == "1e-05"
    assert read_number("1.5e16", "NumFloatExt") == "1.5e+16"


@pytest.mark.parametrize("text", ["1.5x", "Infinity", "inf", "1/2", ""])
def test_a_text_that_is_no_number_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        read_number(text, "NumFloat64")


def test_an_integer_type_refuses_a_fraction() -> None:
    with pytest.raises(ValueError):
        read_number("1.5", "NumInt32")


@pytest.mark.parametrize(
    ("value", "lv_type", "written"),
    [
        ("42.0", _DBL, "42.0"),
        (42.0, _DBL, "42.0"),
        ("inf", _DBL, "Inf"),
        ("1234.56005859375", _SGL, "1234.56"),
        (1234.56005859375, _SGL, "1234.56"),
        ("0.1", _EXT, "0.1"),
        ("16448250", _prim("NumUInt32"), "16448250"),
        (True, _BOOLEAN, "True"),
        ("False", _BOOLEAN, "False"),
        ("a\nb", _STRING, '"a\\nb"'),
        ('say "hi"', _STRING, '"say \\"hi\\""'),
        ("", _STRING, '""'),
        (2, _enum(LVTypeKind.ENUM), "2 'Disabled and Grayed Out'"),
        ("2", _enum(LVTypeKind.ENUM), "2 'Disabled and Grayed Out'"),
        (0, _enum(LVTypeKind.RING), "0 'Enabled'"),
        (7, _enum(LVTypeKind.RING), "7"),
        ('Path("/C/JSONtext")', _PATH, 'Path("/C/JSONtext")'),
        ('Path("/")', _PATH, 'Path("/")'),
        ("NotAPath", _PATH, "NotAPath"),
        ("None", _REFNUM, "NotARefnum"),
    ],
)
def test_a_scalar_is_written_by_its_type_and_read_back(
    value: object, lv_type: LVType, written: str
) -> None:
    assert scalar_text(value, lv_type) == written  # type: ignore[arg-type]
    assert value_text(value, lv_type) == written  # type: ignore[arg-type]
    assert is_scalar_value_text(written)
    read = read_scalar(written, lv_type)
    assert scalar_text(read, lv_type) == written


def test_a_value_reads_back_as_the_python_value_the_type_holds() -> None:
    assert read_scalar("2 'Disabled and Grayed Out'", _enum(LVTypeKind.ENUM)) == 2
    assert read_scalar("7", _enum(LVTypeKind.RING)) == 7
    assert read_scalar("1234.56", _SGL) == 1234.56005859375
    assert read_scalar("42.0", _DBL) == 42.0
    assert read_scalar("-Inf", _DBL) == float("-inf")
    assert read_scalar("True", _BOOLEAN) is True
    assert read_scalar('"a\\nb"', _STRING) == "a\nb"
    assert read_scalar("NotARefnum", _REFNUM) == "None"
    assert read_scalar('Path("/C/JSONtext")', _PATH) == 'Path("/C/JSONtext")'
    assert read_scalar("NotAPath", _PATH) == "NotAPath"
    assert read_scalar("5", None) == 5
    assert read_scalar("1e-5", None) == 1e-5


@pytest.mark.parametrize(
    "text", ["2 (verify)", "2 'a' 'b'", "NotARefnum2", "foo", "3d_view", "Bundle::x"]
)
def test_text_that_is_no_scalar_value_is_refused(text: str) -> None:
    assert not is_scalar_value_text(text)
    with pytest.raises(ValueError):
        read_scalar(text, None)


def test_not_a_refnum_belongs_to_a_refnum() -> None:
    with pytest.raises(ValueError):
        read_scalar("NotARefnum", _DBL)


def test_a_boundary_default_that_is_no_value_of_its_type_is_an_error() -> None:
    with pytest.raises(LvnetReconstructError):
        parse_pane_default("3.x", _prim("NumInt32"))
    assert parse_pane_default("1234.56", _SGL) == 1234.56005859375


def test_a_neighbour_with_no_type_or_a_void_type_is_written_as_before() -> None:
    assert scalar_text("5", None) == '"5"'
    assert scalar_text(5, None) == "5"
    assert scalar_text(True, None) == "True"
    assert scalar_text("x", _VOID) == '"x"'
    assert scalar_text("0", _VOID) == '"0"'


@pytest.mark.parametrize("text", ["1234.56", "Inf", "-Inf", "NaN", "1e-5"])
def test_a_number_source_reads_as_a_literal(text: str) -> None:
    ref = parse_source_token(text, {})
    assert isinstance(ref, ConstantRef)
    assert value_text(ref.value, ref.lv_type) == text


@pytest.mark.parametrize("text", ["NotARefnum", 'Path("/C")', "NotAPath", "2 'x'"])
def test_a_value_word_source_reads_as_a_literal(text: str) -> None:
    ref = parse_source_token(text, {})
    assert isinstance(ref, ConstantRef)
    assert value_text(ref.value, ref.lv_type) == text


_FLOAT_TYPES = [
    *TYPES,
    '<TypeDesc Type="NumFloat32" />',
    '<TypeDesc Type="NumFloat64" />',
]
_SGL_ID, _DBL_ID = 3, 4


def _float_constant(term_uid: int, type_id: int, packed: bytes) -> str:
    return term(
        term_uid,
        f'<dco class="bDConstDCO" uid="{term_uid + 1}"><typeDesc>TypeID({type_id})'
        f"</typeDesc><ConstValue>{packed.hex().upper()}</ConstValue></dco>",
    )


def _constants(tmp_path: Path, *constants: tuple[int, bytes]) -> Views:
    """Each ``(type id, bytes)`` constant (terminal 701, 711, ...) feeds its own
    Increment."""
    terms = [
        _float_constant(701 + 10 * i, type_id, packed)
        for i, (type_id, packed) in enumerate(constants)
    ]
    nodes = [increment(10 * (i + 1), t) for i, (t, _) in enumerate(constants)]
    wires = [wire(900 + i, 701 + 10 * i, 13 + 10 * i) for i in range(len(constants))]
    return load(tmp_path, diagram(nodes, [srn(800, terms)], wires), types=_FLOAT_TYPES)


def _round_trips(views: Views) -> None:
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "T.vi")
    assert render_lvnet(rebuilt, display_name="T.vi", verbose=True) == views.lvnet


def test_a_single_constant_shows_its_fewest_digits(tmp_path: Path) -> None:
    views = _constants(tmp_path, (_SGL_ID, struct.pack(">f", 1234.56)))
    line = "      in 'x'@1 : SGL with (constant=#701) = 1234.56"
    assert views.diagram.splitlines()[2] == line
    _round_trips(views)


def test_the_special_numbers_are_value_words(tmp_path: Path) -> None:
    views = _constants(
        tmp_path,
        (_DBL_ID, struct.pack(">d", float("inf"))),
        (_DBL_ID, struct.pack(">d", float("-inf"))),
        (_DBL_ID, struct.pack(">d", float("nan"))),
    )
    lines = [line.strip() for line in views.diagram.splitlines()]
    assert [ln for ln in lines if ln.startswith("in ")] == [
        "in 'x'@1 : DBL with (constant=#701) = Inf",
        "in 'x'@1 : DBL with (constant=#711) = -Inf",
        "in 'x'@1 : DBL with (constant=#721) = NaN",
    ]
    _round_trips(views)


def test_a_double_keeps_its_point_and_writes_its_exponent_short(tmp_path: Path) -> None:
    views = _constants(
        tmp_path,
        (_DBL_ID, struct.pack(">d", 42.0)),
        (_DBL_ID, struct.pack(">d", 1e-5)),
    )
    lines = [line.strip() for line in views.diagram.splitlines()]
    assert [ln for ln in lines if ln.startswith("in ")] == [
        "in 'x'@1 : DBL with (constant=#701) = 42.0",
        "in 'x'@1 : DBL with (constant=#711) = 1e-5",
    ]
    _round_trips(views)


def test_an_integer_constant_is_unchanged(tmp_path: Path) -> None:
    views = _constants(tmp_path, (I32, (16448250).to_bytes(4, "big")))
    line = "      in 'x'@1 : I32 with (constant=#701) = 16448250"
    assert views.diagram.splitlines()[2] == line
    _round_trips(views)


def _prim_type(name: str) -> LVType:
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=name)


_TIMESTAMP_TYPE = LVType(
    kind=LVTypeKind.PRIMITIVE,
    underlying_type="MeasureData",
    measure_flavor=TIMESTAMP_FLAVOR,
)


def _cluster_type(*fields: ClusterField) -> LVType:
    return LVType(
        kind=LVTypeKind.CLUSTER, underlying_type="Cluster", fields=list(fields)
    )


def _array_type(element: LVType, dimensions: int = 1) -> LVType:
    return LVType(
        kind=LVTypeKind.ARRAY,
        underlying_type="Array",
        element_type=element,
        dimensions=dimensions,
        dimension_sizes=(None,) * dimensions,
    )


_I32_TYPE = _prim_type("NumInt32")
_STRING_TYPE = _prim_type("String")
_AB = _cluster_type(ClusterField("a", _I32_TYPE), ClusterField("b", _STRING_TYPE))

_DBL_TYPE = _prim_type("NumFloat64")
_SET_TYPE = LVType(
    kind=LVTypeKind.PRIMITIVE, underlying_type="Set", element_type=_I32_TYPE
)
_MAP_TYPE = LVType(
    kind=LVTypeKind.PRIMITIVE,
    underlying_type="Map",
    element_type=_STRING_TYPE,
    value_type=_STRING_TYPE,
)
_WAVEFORM_TYPE = LVType(
    kind=LVTypeKind.PRIMITIVE,
    underlying_type="MeasureData",
    measure_flavor="Float64Waveform",
)

_COMPOSITES = [
    pytest.param(
        _AB, {"a": "3", "b": "'x'"}, "Cluster('a'=3, 'b'=\"x\")", id="cluster"
    ),
    pytest.param(_AB, {"a": "0", "b": "''"}, "Cluster()", id="cluster-at-defaults"),
    pytest.param(
        _cluster_type(
            ClusterField("field_0", _I32_TYPE, labelled=False),
            ClusterField("a", _I32_TYPE),
        ),
        {"field_0": "3", "a": "0"},
        "Cluster(@0=3)",
        id="cluster-unlabelled-and-duplicate-label",
    ),
    pytest.param(
        _prim_type("NumComplex128"),
        ComplexValue("1.5", "-2.0"),
        "CDB(x=1.5, y=-2.0)",
        id="complex",
    ),
    pytest.param(
        _prim_type("NumComplex64"),
        ComplexValue("0.5", "-1.0"),
        "CSG(x=0.5, y=-1.0)",
        id="complex-single",
    ),
    pytest.param(
        _prim_type("NumComplexExt"),
        ComplexValue("3.0", "4.0"),
        "CXT(x=3.0, y=4.0)",
        id="complex-extended",
    ),
    pytest.param(
        _cluster_type(
            ClusterField("Exit", _I32_TYPE),
            ClusterField("Exit", _I32_TYPE),
            ClusterField("other", _I32_TYPE),
        ),
        {"Exit": "0", "Exit (2)": "5", "other": "2"},
        "Cluster('Exit'@1=5, 'other'=2)",
        id="cluster-repeated-name-keeps-its-name",
    ),
    pytest.param(
        _prim_type("Picture"),
        PictureData((PictureRecord(29, b"\x00\x01\xff"),)),
        'Picture(Operation(code=29, PictureBytes("AAH/")))',
        id="picture-one-record",
    ),
    pytest.param(
        _prim_type("Picture"),
        PictureData((PictureRecord(31, b""), PictureRecord(18, b"hi"))),
        'Picture(Operation(code=31, PictureBytes("")), '
        'Operation(code=18, PictureBytes("aGk=")))',
        id="picture-two-records",
    ),
    pytest.param(
        _TIMESTAMP_TYPE,
        hightime.datetime(2020, 1, 2, 3, 4, 5, tzinfo=datetime.UTC),
        'TimeStamp("2020-01-02T03:04:05Z")',
        id="timestamp",
    ),
    pytest.param(
        _array_type(_array_type(_I32_TYPE)),
        [["1", "2"], ["3"]],
        "[[1, 2], [3]]",
        id="array-of-arrays",
    ),
    pytest.param(
        _array_type(_I32_TYPE, 2),
        [["1", "2"], ["3", "4"]],
        "[[1, 2], [3, 4]]",
        id="two-dimensional-array",
    ),
    pytest.param(_array_type(_I32_TYPE), [], "[]", id="empty-array"),
    pytest.param(
        _array_type(_I32_TYPE),
        [],
        "[]",
        id="empty-one-dimension-all-zero",
    ),
    pytest.param(
        _array_type(_I32_TYPE, 2),
        [],
        "[]",
        id="empty-two-dimensions-all-zero",
    ),
    pytest.param(
        _array_type(_I32_TYPE, 2),
        EmptyArray((0, 3)),
        "Array(dimension-sizes=[0, 3])",
        id="empty-two-dimensions-sized",
    ),
    pytest.param(
        _array_type(_I32_TYPE, 3),
        EmptyArray((2, 0, 5)),
        "Array(dimension-sizes=[2, 0, 5])",
        id="empty-three-dimensions-sized",
    ),
    pytest.param(
        _prim_type("LVVariant"), VariantData(None, None), "Variant()", id="variant"
    ),
    pytest.param(
        _prim_type("LVVariant"),
        VariantData(_I32_TYPE, "5"),
        "Variant(value : I32 = 5)",
        id="variant-with-a-value",
    ),
    pytest.param(
        _prim_type("LVVariant"),
        VariantData(_STRING_TYPE, "'x'"),
        'Variant(value : String = "x")',
        id="variant-with-a-string",
    ),
    pytest.param(
        _prim_type("LVVariant"),
        VariantData(_array_type(_I32_TYPE), ["1", "2"]),
        "Variant(value : Array{I32} = [1, 2])",
        id="variant-with-an-array",
    ),
    pytest.param(
        _prim_type("LVVariant"),
        VariantData(_AB, {"a": "3", "b": "'x'"}),
        "Variant(value : Cluster{'a' : I32, 'b' : String} = Cluster('a'=3, 'b'=\"x\"))",
        id="variant-with-a-cluster",
    ),
    pytest.param(
        _prim_type("LVVariant"),
        VariantData(_I32_TYPE, "5", (("a", VariantData(_STRING_TYPE, "'x'")),)),
        "Variant(value : I32 = 5, 'a'=Variant(value : String = \"x\"))",
        id="variant-with-an-attribute",
    ),
    pytest.param(
        _prim_type("LVVariant"),
        VariantData(
            None,
            None,
            (
                ("a", VariantData(_STRING_TYPE, "'x'")),
                ("b", VariantData(_DBL_TYPE, "1.5")),
            ),
        ),
        "Variant('a'=Variant(value : String = \"x\"), 'b'=Variant(value : DBL = 1.5))",
        id="variant-lookup-table",
    ),
    pytest.param(
        _prim_type("LVVariant"),
        VariantData(
            _I32_TYPE,
            "5",
            (
                (
                    "a",
                    VariantData(
                        _I32_TYPE, "1", (("b", VariantData(_DBL_TYPE, "1.5")),)
                    ),
                ),
            ),
        ),
        "Variant(value : I32 = 5, "
        "'a'=Variant(value : I32 = 1, 'b'=Variant(value : DBL = 1.5)))",
        id="variant-attribute-with-an-attribute",
    ),
    pytest.param(_SET_TYPE, ["1", "2"], "Set(1, 2)", id="set"),
    pytest.param(_SET_TYPE, [], "Set()", id="empty-set"),
    pytest.param(_MAP_TYPE, [["'a'", "'b'"]], 'Map("a"="b")', id="map"),
    pytest.param(_MAP_TYPE, [], "Map()", id="empty-map"),
    pytest.param(
        _WAVEFORM_TYPE,
        {
            "t0": hightime.datetime(2020, 1, 2, 3, 4, 5, tzinfo=datetime.UTC),
            "dt": "1.1",
            "Y": ["1.0", "2.0"],
            "error": {"status": "False", "code": "0", "source": "''"},
            "attributes": VariantData(None, None),
        },
        "Waveform{DBL}('t0'=TimeStamp(\"2020-01-02T03:04:05Z\"), 'dt'=1.1, "
        "'Y'=[1.0, 2.0])",
        id="waveform",
    ),
    pytest.param(
        _WAVEFORM_TYPE,
        {
            "t0": hightime.datetime(1904, 1, 1, tzinfo=datetime.UTC),
            "dt": "1.1",
            "Y": ["1.0", "2.0"],
            "error": {"status": "False", "code": "0", "source": "''"},
            "attributes": VariantData(None, None),
        },
        "Waveform{DBL}('dt'=1.1, 'Y'=[1.0, 2.0])",
        id="waveform-start-time-at-its-default",
    ),
    pytest.param(
        _I32_TYPE,
        UndecodedValue("a value lvkit does not decode"),
        '?(reason="a value lvkit does not decode")',
        id="not-decoded",
    ),
]


def _constant_module(lv_type: LVType, value: StructuredValue) -> NetlistModule:
    const = NetlistConstant(
        uid="1",
        type="x",
        value=value,
        lv_type=lv_type,
    )
    return NetlistModule(
        vi_name="S.vi",
        inputs=[],
        outputs=[],
        body=[const],
        connector_pane=ConnectorPane(pattern_id=None, terminals=[]),
    )


@pytest.mark.parametrize(("lv_type", "value", "written"), _COMPOSITES)
def test_a_composite_constant_is_written_by_its_type_and_reads_back(
    lv_type: LVType, value: StructuredValue, written: str
) -> None:
    module = _constant_module(lv_type, value)
    text = render_lvnet(module, display_name="S.vi", verbose=True)
    assert text.splitlines()[-1].endswith(f" = {written}")
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert_lossless(module, rebuilt, "composite constant")
    assert render_lvnet(rebuilt, display_name="S.vi", verbose=True) == text
    assert rebuilt.body[0].value == value  # type: ignore[union-attr]
