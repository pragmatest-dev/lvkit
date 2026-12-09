"""Number and waveform types and values, in every view.

Each case is a tiny VI written as heap XML (``structure_diagrams.py``): an
indicator of one type, optionally showing one constant, run through the parser,
graph, describe, lvnet (terse and verbose), JSON and generate; the generated Python
is run.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from lvkit import measure_flavors
from lvkit.codegen.builder import build_module
from lvkit.codegen.gaps import Gap
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.describe import describe_vi
from lvkit.graph.json_types import lv_type_to_json
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.netlist_json import netlist_to_dict
from lvkit.models import ComplexValue, EmptyArray, FixedPointFormat, UnreadFixedPoint
from lvkit.parser.extended_float import format_extended
from lvkit.parser.td_pool import RawTD, TdPool
from tests.helpers import exec_generated
from tests.structure_diagrams import (
    Views,
    main_xml,
    root_diagram,
    srn,
    term,
    wire,
)


def _indicator(type_id: int) -> str:
    return (
        '<SL__arrayElement class="fPDCO" uid="30"><objFlags>1</objFlags>'
        f"<typeDesc>TypeID({type_id})</typeDesc>"
        f'<ddo class="stdString" uid="301"><typeDesc>TypeID({type_id})</typeDesc>'
        '<partsList><SL__arrayElement class="label" uid="302">'
        '<textRec class="textHair"><text>"result"</text></textRec>'
        "</SL__arrayElement></partsList></ddo></SL__arrayElement>"
    )


def _front_panel(type_id: int) -> str:
    return (
        '<SL__rootObject class="oHExt" uid="1"><root class="supC" uid="2">'
        '<conPane class="conPane" uid="9"><conId>4800</conId><cons>'
        '<SL__arrayElement class="ConpaneConnection" index="0">'
        '<ConnectionDCO uid="30" /></SL__arrayElement></cons></conPane>'
        '<ddoList><SL__arrayElement uid="30" /></ddoList>'
        '<paneHierarchy class="pane" uid="3"><zPlaneList>'
        f"{_indicator(type_id)}</zPlaneList></paneHierarchy></root></SL__rootObject>"
    )


def _views(
    tmp_path: Path, types: list[str], type_id: int, value_hex: str | None = None
) -> Views:
    """A VI whose indicator ``result`` is of ``types[type_id]`` and, given
    ``value_hex``, shows one constant holding it."""
    (tmp_path / "T.xml").write_text(main_xml(types), encoding="utf-8")
    (tmp_path / "T_FPHb.xml").write_text(_front_panel(type_id), encoding="utf-8")
    terms = [
        '<SL__arrayElement class="fPTerm" uid="5030"><dco uid="30"/></SL__arrayElement>'
    ]
    wires: list[str] = []
    if value_hex is not None:
        terms.insert(
            0,
            term(
                701,
                f'<dco class="bDConstDCO" uid="702"><typeDesc>TypeID({type_id})'
                f"</typeDesc><ConstValue>{value_hex}</ConstValue></dco>",
            ),
        )
        wires.append(wire(901, 701, 5030))
    bd = tmp_path / "T_BDHb.xml"
    bd.write_text(root_diagram([], [srn(800, terms)], wires), encoding="utf-8")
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


def _generate(views: Views) -> tuple[object, str, list[Gap]]:
    gaps: list[Gap] = []
    context = views.graph.get_vi_context(views.vi)
    source = build_module(context, views.vi, graph=views.graph, gaps=gaps)
    namespace: dict[str, object] = {}
    exec_generated(source, namespace, "T.py")  # noqa: S102
    return namespace["t"], source, gaps


def _constant(views: Views) -> object:
    """The one constant of the VI: its decoded value."""
    (const,) = views.graph.get_vi_context(views.vi).constants
    return const.structured_value


def _output_type(views: Views):
    return views.graph.get_vi_context(views.vi).outputs[0].lv_type


def _shown_type(
    views: Views,
    text: str,
    described: str | None = None,
    *,
    unknown_default: bool = True,
) -> None:
    """The type ``text`` is the output ``result``'s type in every view; describe
    shows ``described`` when it spells the type its own way, and the JSON the type
    object of the graph's type. The
    control saves no value: ``unknown_default`` says its type has no default lvkit
    reads (``; default ?``), else it holds its type's default and none is written."""
    default = " ; default ?" if unknown_default else ""
    assert f"  result: {described or text}" in views.describe.splitlines()
    assert f"    out 'result'@0 : {text} ?{default}" in views.terse.splitlines()
    assert (
        f"    out 'result'#30@0 : {text} ? with (class=String, "
        f"terminal=#5030){default}"
    ) in views.lvnet.splitlines()
    assert views.json["outputs"][0]["type"] == lv_type_to_json(_output_type(views))


# --- MeasureData flavors -----------------------------------------------------


def _measure(flavor: str) -> str:
    return f'<TypeDesc Type="MeasureData" Flavor="{flavor}" />'


@pytest.mark.parametrize(
    ("flavor", "shown"),
    [
        ("Float64Waveform", "Waveform{DBL}"),
        ("Float32Waveform", "Waveform{SGL}"),
        ("Int32Waveform", "Waveform{I32}"),
        ("Complex128Waveform", "Waveform{CDB}"),
        ("TimeStamp", "TimeStamp"),
        ("Digitaldata", "DigitalData"),
        ("DigitalWaveform", "DigitalWaveform"),
        ("Dynamicdata", "DynamicData"),
        ("99", "MeasureData{99}"),
    ],
)
def test_a_measure_data_type_is_shown_by_its_type_word(
    tmp_path: Path, flavor: str, shown: str
) -> None:
    _shown_type(
        _views(tmp_path, [_measure(flavor)], 0),
        shown,
        unknown_default=flavor != "TimeStamp",
    )


def test_an_array_of_waveforms_and_a_plain_number_keep_their_text(
    tmp_path: Path,
) -> None:
    array = (
        '<TypeDesc Type="Array"><Dimension Flags="0x00FF" FixedSize="0xFFFFFF"/>'
        '<TypeDesc TypeID="0" /></TypeDesc>'
    )
    _shown_type(
        _views(tmp_path, [_measure("Float64Waveform"), array], 1),
        "Array{Waveform{DBL}}",
        "[Waveform{DBL}]",
        unknown_default=False,
    )
    other = tmp_path / "other"
    other.mkdir()
    _shown_type(
        _views(other, ['<TypeDesc Type="NumFloat64" />'], 0),
        "DBL",
        unknown_default=False,
    )


def test_every_named_flavor_has_one_type_word_and_it_reads_back() -> None:
    flavors = measure_flavors.measure_json()["flavors"]
    seen = set()
    for flavor in flavors:
        word, sample = measure_flavors.flavor_type_word(flavor)
        assert measure_flavors.flavor_of(word, sample) == flavor
        seen.add((word, sample))
    assert len(seen) == len(flavors)


def test_an_unnamed_flavor_code_has_no_type_word() -> None:
    with pytest.raises(KeyError):
        measure_flavors.flavor_type_word("99")


# --- extended-precision and complex numbers ----------------------------------

EXT = '<TypeDesc Type="NumFloatExt" />'
CXT = '<TypeDesc Type="NumComplexExt" />'
CDB = '<TypeDesc Type="NumComplex128" />'
CSG = '<TypeDesc Type="NumComplex64" />'
DBL = '<TypeDesc Type="NumFloat64" />'
SGL = '<TypeDesc Type="NumFloat32" />'
_EXT_ONE = "3FFF" + "0" * 28
_EXT_TWO = "4000" + "0" * 28


@pytest.mark.parametrize(
    ("raw", "text", "generated"),
    [
        (
            "3FFF3C0CA428C5ABE0C8000000000000",
            "1.23456789012349999997211758007154",
            "1.2345678901235",
        ),
        (_EXT_ONE, "1.0", "1.0"),
        ("0" * 32, "0.0", "0.0"),
        ("8" + "0" * 31, "-0.0", "-0.0"),
        ("7FFF" + "0" * 28, "inf", "float('inf')"),
        ("FFFF" + "0" * 28, "-inf", "float('-inf')"),
        ("7FFF" + "0" * 27 + "1", "nan", "float('nan')"),
        ("3FFB999999999999999999999999999A", "0.1", "0.1"),
        (
            "7FFE" + "F" * 28,
            "1.189731495357231765085759326628007e+4932",
            "float('inf')",
        ),
    ],
)
def test_an_extended_constant_keeps_the_digits_the_file_holds(
    tmp_path: Path, raw: str, text: str, generated: str
) -> None:
    views = _views(tmp_path, [EXT], 0, raw)
    assert f"  (unnamed): EXT = {text}" in views.describe.splitlines()
    assert _constant(views) == text
    function, source, gaps = _generate(views)
    assert gaps == []
    assert f"result={generated})" in source
    value = function().result  # type: ignore[attr-defined]
    assert value == float(text) or (math.isnan(value) and text == "nan")
    assert "lvkit" not in source


def test_the_shortest_decimal_of_an_extended_reads_back_to_its_bytes() -> None:
    raw = bytes.fromhex("3FFF3C0CA428C5ABE0C8000000000000")
    assert format_extended(raw) == "1.23456789012349999997211758007154"
    smallest = bytes.fromhex("0" * 31 + "1")
    assert format_extended(smallest) == "6e-4966"


def test_a_double_and_a_single_constant_are_unchanged(tmp_path: Path) -> None:
    views = _views(tmp_path, [DBL], 0, "3FF8000000000000")
    assert "  (unnamed): DBL = 1.5" in views.describe.splitlines()
    assert "    front-panel::'result' = 1.5" in views.terse.splitlines()
    other = tmp_path / "other"
    other.mkdir()
    views = _views(other, [SGL], 0, "3FC00000")
    assert "  (unnamed): SGL = 1.5" in views.describe.splitlines()
    assert "    front-panel::'result' = 1.5" in views.terse.splitlines()


@pytest.mark.parametrize(
    ("type_xml", "name", "raw", "shown", "parts", "generated"),
    [
        (
            CDB,
            "CDB",
            "3FF00000000000004000000000000000",
            "(1+2j)",
            ("1.0", "2.0"),
            "complex(1.0, 2.0)",
        ),
        (CSG, "CSG", "3F80000040000000", "(1+2j)", ("1.0", "2.0"), "complex(1.0, 2.0)"),
        (
            CXT,
            "CXT",
            _EXT_ONE + _EXT_TWO,
            "(1+2j)",
            ("1.0", "2.0"),
            "complex(1.0, 2.0)",
        ),
        (
            CDB,
            "CDB",
            "00000000000000004000000000000000",
            "2j",
            ("0.0", "2.0"),
            "complex(0.0, 2.0)",
        ),
    ],
)
def test_a_complex_constant_keeps_its_two_parts(
    tmp_path: Path,
    type_xml: str,
    name: str,
    raw: str,
    shown: str,
    parts: tuple[str, str],
    generated: str,
) -> None:
    views = _views(tmp_path, [type_xml], 0, raw)
    assert f"  (unnamed): {name} = {shown}" in views.describe.splitlines()
    assert _constant(views) == ComplexValue(*parts)
    assert str(_constant(views)) == shown
    function, source, gaps = _generate(views)
    assert gaps == []
    assert f"result={generated})" in source
    assert function().result == complex(*map(float, parts))  # type: ignore[attr-defined]
    assert "lvkit" not in source


def test_a_complex_extended_constant_keeps_the_digits_of_each_part(
    tmp_path: Path,
) -> None:
    raw = "3FFF3C0CA428C5ABE0C8000000000000" + _EXT_TWO
    views = _views(tmp_path, [CXT], 0, raw)
    assert _constant(views) == ComplexValue("1.23456789012349999997211758007154", "2.0")


# --- fixed-point numbers ------------------------------------------------------


def _fixed(encoding: int, word: int, integer: int, minimum_sign: int | None) -> str:
    ranges = (
        f'<Range Prop1="{minimum_sign}" Prop2="1" Prop3="16">x</Range>'
        '<Range Prop1="0" Prop2="31" Prop3="15">x</Range>'
        '<Range Prop1="0" Prop2="1" Prop3="-15">x</Range>'
        if minimum_sign is not None
        else ""
    )
    return (
        '<TypeDesc Type="FixedPoint" DataVersion="1" RangeFormat="1" '
        f'DataEncoding="{encoding}" DataEndianness="0" DataUnit="3" AllocOv="0" '
        f'LeftovFlags="2" Field1E="{word}" Field20="{integer}" Format="inline">'
        f"{ranges}</TypeDesc>"
    )


SIGNED_32_16 = _fixed(1, 32, 16, 1)


@pytest.mark.parametrize(
    ("type_xml", "shown", "fixed"),
    [
        (
            SIGNED_32_16,
            "FixedPoint{signed, word-length=32, integer-word-length=16}",
            FixedPointFormat(True, 32, 16),
        ),
        (
            _fixed(0, 32, 16, 0),
            "FixedPoint{unsigned, word-length=32, integer-word-length=16}",
            FixedPointFormat(False, 32, 16),
        ),
        (
            _fixed(0, 8, 8, 0),
            "FixedPoint{unsigned, word-length=8, integer-word-length=8}",
            FixedPointFormat(False, 8, 8),
        ),
        (
            _fixed(1, 64, 0, 1),
            "FixedPoint{signed, word-length=64, integer-word-length=0}",
            FixedPointFormat(True, 64, 0),
        ),
        (
            _fixed(1, 16, 4294967294, 1),
            "FixedPoint{signed, word-length=16, integer-word-length=-2}",
            FixedPointFormat(True, 16, -2),
        ),
    ],
)
def test_a_fixed_point_type_shows_its_format(
    tmp_path: Path, type_xml: str, shown: str, fixed: FixedPointFormat
) -> None:
    views = _views(tmp_path, [type_xml], 0)
    _shown_type(views, shown)
    assert _output_type(views).fixed_point == fixed


def test_a_fixed_point_type_whose_encoding_contradicts_its_minimum_is_unreadable(
    tmp_path: Path,
) -> None:
    views = _views(tmp_path, [_fixed(0, 32, 16, 1)], 0)
    assert _output_type(views).fixed_point is None
    assert "unreadable" in views.describe


def test_a_pool_fixed_point_descriptor_reads_like_the_xml_one() -> None:
    flags = 0x01 | (1 << 4) | (1 << 6)  # version 1, range format 1, signed
    minimum = (1).to_bytes(2, "big") + bytes(14)  # a negative minimum
    body = (
        flags.to_bytes(2, "big")
        + (32).to_bytes(2, "big")
        + (16).to_bytes(4, "big")
        + minimum
        + bytes(16)
        + bytes(16)
    )
    pool = TdPool([RawTD(0x5F, 0, body)])
    assert pool.failures == {}
    assert pool.lvtypes[0].fixed_point == FixedPointFormat(True, 32, 16)


@pytest.mark.parametrize(
    ("raw", "text"),
    [
        ("000000007FFFE666", "32767.9"),
        ("0000000000000000", "0.0"),
        ("0000000000000043", "0.00102"),
        ("0000000000010000", "1.0"),
        ("FFFFFFFFFFFF8000", "-0.5"),
    ],
)
def test_a_fixed_point_constant_is_its_integer_over_its_scale(
    tmp_path: Path, raw: str, text: str
) -> None:
    views = _views(tmp_path, [SIGNED_32_16], 0, raw)
    assert (
        "  (unnamed): FixedPoint{signed, word-length=32, integer-word-length=16}"
        f" = {text}" in (views.describe.splitlines())
    )
    assert _constant(views) == text
    function, source, gaps = _generate(views)
    assert gaps == []
    assert "result: float" in source
    assert function().result == float(text)  # type: ignore[attr-defined]
    assert "lvkit" not in source


def test_a_fixed_point_value_outside_its_word_is_not_decoded(tmp_path: Path) -> None:
    views = _views(tmp_path, [SIGNED_32_16], 0, "00000000FFFF8000")
    assert isinstance(_constant(views), UnreadFixedPoint)
    _, _, gaps = _generate_gap(views)
    assert gaps


def _generate_gap(views: Views) -> tuple[object, str, list[Gap]]:
    gaps: list[Gap] = []
    context = views.graph.get_vi_context(views.vi)
    source = build_module(context, views.vi, graph=views.graph, gaps=gaps)
    return None, source, gaps


def test_unsigned_and_other_word_sizes_scale_by_their_own_format(
    tmp_path: Path,
) -> None:
    views = _views(tmp_path, [_fixed(0, 8, 8, 0)], 0, "00000000000000C8")
    assert _constant(views) == "200.0"
    other = tmp_path / "other"
    other.mkdir()
    views = _views(other, [_fixed(0, 32, 16, 0)], 0, "00000000FFFF8000")
    assert _constant(views) == "65535.5"


def test_a_fixed_point_word_wider_than_a_float_is_a_gap(tmp_path: Path) -> None:
    views = _views(tmp_path, [_fixed(1, 64, 32, 1)], 0, "0000000100000000")
    assert _constant(views) == "1.0"
    _, source, gaps = _generate_gap(views)
    assert gaps
    assert "NotImplementedError" in source
    assert "64 bits" in gaps[0].reason
    assert "result: Any" in source


def test_a_fixed_point_field_does_not_stop_the_cluster_after_it(
    tmp_path: Path,
) -> None:
    types = [
        '<TypeDesc Type="String" Label="a" />',
        _fixed(1, 32, 16, 1).replace(' Format="inline"', ' Label="b" Format="inline"'),
        '<TypeDesc Type="String" Label="c" />',
        '<TypeDesc Type="Cluster"><TypeDesc TypeID="0" /><TypeDesc TypeID="1" />'
        '<TypeDesc TypeID="2" /></TypeDesc>',
    ]
    raw = "00000002" + "6162" + "000000007FFFE666" + "00000001" + "63"
    views = _views(tmp_path, types, 3, raw)
    assert _constant(views) == {"a": "'ab'", "b": "32767.9", "c": "'c'"}
    function, _, gaps = _generate(views)
    assert gaps == []
    assert function().result == ("ab", 32767.9, "c")  # type: ignore[attr-defined]


def test_an_array_of_fixed_point_numbers_reads_each_element(tmp_path: Path) -> None:
    types = [
        SIGNED_32_16,
        '<TypeDesc Type="Array"><Dimension Flags="0x00FF" FixedSize="0xFFFFFF"/>'
        '<TypeDesc TypeID="0" /></TypeDesc>',
    ]
    raw = "00000003" + "000000007FFFE666" + "0000000000000043" + "0000000000010000"
    views = _views(tmp_path, types, 1, raw)
    assert _constant(views) == ["32767.9", "0.00102", "1.0"]
    _shown_type(
        views,
        "Array{FixedPoint{signed, word-length=32, integer-word-length=16}}",
        "[FixedPoint{signed, word-length=32, integer-word-length=16}]",
        unknown_default=False,
    )


# --- array dimensions ---------------------------------------------------------

I32 = '<TypeDesc Type="NumInt32" />'
VARIABLE = '<Dimension Flags="0x00FF" FixedSize="0xFFFFFF"/>'
FIXED_1024 = '<Dimension Flags="0x0080" FixedSize="0x0400"/>'


def _array(*dimensions: str) -> list[str]:
    return [
        I32,
        f'<TypeDesc Type="Array">{"".join(dimensions)}<TypeDesc TypeID="0" />'
        "</TypeDesc>",
    ]


@pytest.mark.parametrize(
    ("dimensions", "count", "sizes", "shown", "described"),
    [
        ((VARIABLE,), 1, (None,), "Array{I32}", "[I32]"),
        ((VARIABLE, VARIABLE), 2, (None, None), "Array{I32, dimensions=2}", "[[I32]]"),
        ((FIXED_1024,), 1, (1024,), "Array{I32, dimension-sizes=[1024]}", "[I32]"),
        (
            (FIXED_1024, VARIABLE),
            2,
            (1024, None),
            "Array{I32, dimensions=2, dimension-sizes=[1024, variable]}",
            "[[I32]]",
        ),
        ((), None, None, "Array{I32, dimensions=?}", "[I32]"),
    ],
)
def test_an_array_type_keeps_the_size_of_each_dimension(
    tmp_path: Path,
    dimensions: tuple[str, ...],
    count: int | None,
    sizes: tuple[int | None, ...] | None,
    shown: str,
    described: str,
) -> None:
    views = _views(tmp_path, _array(*dimensions), 1)
    _shown_type(views, shown, described, unknown_default=False)
    lv_type = _output_type(views)
    assert lv_type.dimensions == count
    assert lv_type.dimension_sizes == sizes


def test_a_pool_array_descriptor_keeps_its_dimension_sizes() -> None:
    variable = (0xFF << 24 | 0xFFFFFF).to_bytes(4, "big")
    fixed = (0x80 << 24 | 0x400).to_bytes(4, "big")
    two = (2).to_bytes(2, "big") + fixed + variable + (0).to_bytes(2, "big")
    pool = TdPool([RawTD(0x03, 0, b""), RawTD(0x40, 0, two)])
    assert pool.failures == {}
    assert pool.lvtypes[1].dimensions == 2
    assert pool.lvtypes[1].dimension_sizes == (1024, None)
    none = (0).to_bytes(2, "big") + (0).to_bytes(2, "big")
    pool = TdPool([RawTD(0x03, 0, b""), RawTD(0x40, 0, none)])
    assert pool.lvtypes[1].dimensions is None
    assert pool.lvtypes[1].dimension_sizes is None


@pytest.mark.parametrize(
    ("raw", "shown", "value"),
    [
        ("0000000000000003", "[]", EmptyArray((0, 3))),
        ("0000000300000000", "[[], [], []]", [[], [], []]),
        ("0000000000000000", "[]", []),
        (
            "000000020000000200000001000000020000000300000004",
            "[[1, 2], [3, 4]]",
            [["1", "2"], ["3", "4"]],
        ),
    ],
)
def test_an_empty_two_dimensional_array_keeps_its_other_size(
    tmp_path: Path, raw: str, shown: str, value: object
) -> None:
    views = _views(tmp_path, _array(VARIABLE, VARIABLE), 1, raw)
    assert f"  (unnamed): [[I32]] = {shown}" in views.describe.splitlines()
    terse = "Array(dimension-sizes=[0, 3])" if isinstance(value, EmptyArray) else shown
    assert f"    front-panel::'result' = {terse}" in views.terse.splitlines()
    assert _constant(views) == value
    function, source, gaps = _generate(views)
    assert gaps == []
    written = function().result  # type: ignore[attr-defined]
    assert written == _plain(value)


def test_an_empty_one_dimensional_array_is_a_plain_list(tmp_path: Path) -> None:
    views = _views(tmp_path, _array(VARIABLE), 1, "00000000")
    assert _constant(views) == []
    assert "    front-panel::'result' = []" in views.terse.splitlines()


def _plain(value: object) -> object:
    """The Python value a decoded array is written as: its numbers as ``int`` and
    an empty multi-dimensional array as ``[]``."""
    if isinstance(value, EmptyArray):
        return []
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return int(value)  # type: ignore[call-overload]
