"""A number with units (spec §10.2 ``DBL{unit="m"}``) and the unit label it is
shown with (``unit-label="mm"``): one tiny diagram per case, read back to the
same model in both modes, shown in describe, lvnet, JSON and generated Python."""

from __future__ import annotations

import pytest

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_quoted import LvnetParseError
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.lvnet_type_read import TypeTable
from lvkit.graph.lvnet_type_write import type_text
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.models import LVType, LVTypeKind
from tests.corpus_graphs import load_corpus_vi
from tests.error_diagrams import Project, Vi, json_body, project  # noqa: F401
from tests.samples import SAMPLES_ROOT

# 0.001 as a big-endian double: one millimetre in metres.
MILLIMETRE = "3F50624DD2F1A9FC"
METRE = '<PhysUnit Val1="3" Val2="1" />'
PER_SECOND = '<PhysUnit Val1="2" Val2="-1" />'
UNDECODED = '<PhysUnit Val1="5" Val2="1" />'


def _unit_type(vi: Vi, *units: str, kind: str = "UnitFloat64") -> int:
    return vi.add_type(
        f'<TypeDesc Type="{kind}" Prop1="0" Format="inline">{"".join(units)}</TypeDesc>'
    )


def _round_trips(text: str, verbose: bool) -> None:
    rebuilt = reconstruct_module(parse_lvnet(text))
    assert render_lvnet(rebuilt, display_name="Unit.vi", verbose=verbose) == text


@pytest.mark.parametrize(
    ("kind", "word"),
    [
        ("UnitFloat32", "SGL"),
        ("UnitFloat64", "DBL"),
        ("UnitFloatExt", "EXT"),
        ("UnitComplex64", "CSG"),
        ("UnitComplex128", "CDB"),
        ("UnitComplexExt", "CXT"),
    ],
)
@pytest.mark.parametrize(
    ("unit", "shown"),
    [
        (((3, 1),), 'unit="m"'),
        (((3, 1), (2, -1)), 'unit="m s^-1"'),
        (((2, 2),), 'unit="s^2"'),
        ((), 'unit=""'),
        (((5, 1),), "unit=?(base-units=[5^1])"),
        (((3, 1), (5, -2)), "unit=?(base-units=[3^1, 5^-2])"),
        (None, "unit=?"),
    ],
)
def test_a_number_with_units_is_written_and_read_exactly(
    kind: str, word: str, unit: tuple[tuple[int, int], ...] | None, shown: str
) -> None:
    lv_type = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=kind, unit=unit)
    text = type_text(lv_type)
    assert text == f"{word}{{{shown}}}"
    assert lv_type.type_descriptor() == text
    assert TypeTable().read(text) == lv_type


@pytest.mark.parametrize(
    "text",
    [
        'DBL{unit="furlong"}',
        'DBL{unit="m^x"}',
        "DBL{unit=m}",
        "DBL{unit=?(base-units=5^1)}",
        "DBL{unit=?(base-units=[five])}",
        "DBL{unit=?(reason=\"x\")}",
        'I32{unit="m"}',
        'DBL{unit="m", unit="s"}',
    ],
)
def test_a_unit_that_is_not_one_is_a_read_error(text: str) -> None:
    with pytest.raises(LvnetParseError):
        TypeTable().read(text)


def test_a_constant_shows_its_unit_label_and_keeps_its_own_label(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi("Unit.vi")
    length = _unit_type(vi, METRE)
    out0 = vi.indicator("out0", length)
    out1 = vi.indicator("out1", length)
    vi.wire(
        vi.constant(length, MILLIMETRE, label="Start", unit_label="mm"), out0, out1
    )
    project.add(vi)
    views = project.views("Unit.vi")
    assert (
        'constant#106 : DBL{unit="m"} with (label="Start", label-visible=True, '
        'unit-label="mm") = 0.001'
    ) in views.lvnet
    assert (
        'constant#106 : DBL{unit="m"} with (label="Start", unit-label="mm") = 0.001'
    ) in views.terse
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


def test_a_unit_label_is_never_the_label_of_the_constant(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi("Unit.vi")
    length = _unit_type(vi, METRE)
    constant = vi.constant(length, MILLIMETRE, unit_label="mm")
    vi.wire(constant, vi.indicator("out", length))
    project.add(vi)
    views = project.views("Unit.vi")
    assert "constant#" not in views.terse
    assert (
        "front-panel::'out' with (constant-unit-label=\"mm\") = 0.001" in views.terse
    )
    assert (
        "front-panel::'out' with (constant=#100, constant-unit-label=\"mm\") = 0.001"
        in views.lvnet
    )
    assert "label" not in views.lvnet.replace("unit-label", "")
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


def test_a_hidden_unit_label_is_written_hidden(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi("Unit.vi")
    length = _unit_type(vi, METRE)
    out0 = vi.indicator("out0", length)
    out1 = vi.indicator("out1", length)
    shown = vi.constant(length, MILLIMETRE, unit_label="mm", unit_label_hidden=True)
    vi.wire(shown, out0, out1)
    lone = vi.indicator("lone", length)
    vi.wire(
        vi.constant(length, MILLIMETRE, unit_label="in", unit_label_hidden=True), lone
    )
    project.add(vi)
    views = project.views("Unit.vi")
    assert (
        'constant#106 : DBL{unit="m"} with (unit-label="mm", '
        "unit-label-visible=False) = 0.001"
    ) in views.lvnet
    assert (
        "front-panel::'lone' with (constant=#113, constant-unit-label=\"in\", "
        "constant-unit-label-visible=False) = 0.001"
    ) in views.lvnet
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


def test_a_control_shows_its_unit_label(project: Project) -> None:  # noqa: F811
    vi = Vi("Unit.vi")
    length = _unit_type(vi, METRE)
    shown = vi.control("shown", length, unit_label="mm")
    hidden = vi.indicator("hidden", length, unit_label="in", unit_label_hidden=True)
    vi.wire(shown, hidden)
    project.add(vi)
    views = project.views("Unit.vi")
    assert (
        "in 'shown'#100@0 : DBL{unit=\"m\"} required with (class=Digital, "
        "unit-label=\"mm\", terminal=#101)"
    ) in views.lvnet
    assert (
        "out 'hidden'#103@1 : DBL{unit=\"m\"} with (class=Digital, unit-label=\"in\", "
        "unit-label-visible=False, terminal=#104)"
    ) in views.lvnet
    assert (
        "in 'shown'@0 : DBL{unit=\"m\"} required with (unit-label=\"mm\")"
    ) in views.terse
    panes = {p["name"]: p for p in views.json["connector_pane"]["terminals"]}
    assert (panes["shown"]["unit_label"], panes["shown"]["unit_label_visible"]) == (
        "mm",
        True,
    )
    assert (panes["hidden"]["unit_label"], panes["hidden"]["unit_label_visible"]) == (
        "in",
        False,
    )
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


def test_a_control_with_no_unit_label_writes_none(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi("Unit.vi")
    length = _unit_type(vi, METRE)
    vi.wire(vi.control("a", length), vi.indicator("b", length))
    project.add(vi)
    views = project.views("Unit.vi")
    assert "unit-label" not in views.lvnet
    assert "unit-label" not in views.terse


def test_convert_unit_writes_its_unit(project: Project) -> None:  # noqa: F811
    vi = Vi("Unit.vi")
    length = _unit_type(vi, METRE)
    time = _unit_type(vi, PER_SECOND)
    convert = vi.convert_unit(length, time, " mm ")
    vi.wire(vi.control("in", length), convert["in"])
    vi.wire(convert["out"], vi.indicator("out", time))
    project.add(vi)
    views = project.views("Unit.vi")
    header = "function 'Convert Unit'#100 with (unit-label=\"mm\"):"
    assert header in views.lvnet
    assert header in views.terse
    assert '"settings":{"kind":"function","unit-label":"mm"}' in json_body(views)
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


def test_a_number_with_units_in_every_view(project: Project) -> None:  # noqa: F811
    vi = Vi("Unit.vi")
    length = _unit_type(vi, METRE)
    speed = _unit_type(vi, METRE, PER_SECOND)
    odd = _unit_type(vi, UNDECODED)
    for name, type_id in (("length", length), ("speed", speed), ("odd", odd)):
        vi.wire(vi.constant(type_id, MILLIMETRE), vi.indicator(name, type_id))
    project.add(vi)
    views = project.views("Unit.vi")
    assert "out 'length'" in views.terse
    assert "out 'length'@0 : DBL{unit=\"m\"}" in views.terse
    assert "out 'speed'@1 : DBL{unit=\"m s^-1\"}" in views.terse
    assert "out 'odd'@2 : DBL{unit=?(base-units=[5^1])}" in views.terse
    assert "length: DBL{unit=\"m\"}" in views.describe
    assert "odd: DBL{unit=?(base-units=[5^1])}" in views.describe
    types = {t["name"]: t["type"] for t in views.json["connector_pane"]["terminals"]}
    assert types == {
        "length": {"kind": "DBL", "unit": [{"base_unit": 3, "power": 1}]},
        "speed": {
            "kind": "DBL",
            "unit": [
                {"base_unit": 3, "power": 1},
                {"base_unit": 2, "power": -1},
            ],
        },
        "odd": {"kind": "DBL", "unit": [{"base_unit": 5, "power": 1}]},
    }
    _round_trips(views.terse, False)
    _round_trips(views.lvnet, True)


def test_the_generated_python_holds_the_value_in_si(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi("Unit.vi")
    length = _unit_type(vi, METRE)
    vi.wire(
        vi.constant(length, MILLIMETRE, unit_label="mm"), vi.indicator("length", length)
    )
    project.add(vi)
    package = project.generate("Unit.vi")
    assert package.function().length == pytest.approx(0.001)
    assert "mm" not in package.source


REAL_CONSTANT = SAMPLES_ROOT / (
    "JKI-EasyXML/Source/Tests/EasyXMLTest/testSupportedTypes"
    "/testNumericEXTPQ.vi"
)
REAL_CONVERT = SAMPLES_ROOT / (
    "JKI-EasyXML/Source/Tests/EasyXML_XML_Subset_Evaluations"
    "/testSupportedTypes/testTimestampParsing"
    "/evaluateTimestampParsingExplicitTimeZone.vi"
)


@pytest.mark.needs_samples
def test_a_real_constant_with_a_unit_label() -> None:
    graph, key = load_corpus_vi(REAL_CONSTANT)
    module = build_netlist_from_graph(graph, key)
    text = render_lvnet(module, display_name="testNumericEXTPQ.vi", verbose=True)
    assert (
        "in 'number'@1 : EXT{unit=\"m\"} with (constant=#312, "
        'constant-format="%#_13g", constant-unit-label="mm") = '
        "0.0009999999999999999999584953855845393"
    ) in text
    assert "constant#312" not in text
    assert ' label="mm"' not in text


@pytest.mark.needs_samples
def test_a_real_convert_unit() -> None:
    graph, key = load_corpus_vi(REAL_CONVERT)
    module = build_netlist_from_graph(graph, key)
    text = render_lvnet(module, display_name="Explicit.vi", verbose=True)
    assert "function 'Convert Unit'#729 with (unit-label=\"h\"):" in text
    assert "out @1 : DBL{unit=\"s\"}" in text
