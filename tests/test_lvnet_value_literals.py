"""The text lvnet writes for a value, whatever the syntax around it: a string is its
text in quotes once (the graph holds a String as a Python string literal, which
lvnet does not show), an array, cluster, Variant or empty Picture is written as it
is inside a cluster (`[]`, `{...}`, `None`), a cluster field name with an apostrophe
is quoted so it reads back. One tiny diagram per case: its lvnet lines (terse and
verbose, read back to the same graph)."""

from __future__ import annotations

import pytest

from tests.error_diagrams import (
    I32,
    REQUIRED,
    STR,
    Project,
    Vi,
    project,  # noqa: F401  (the fixture)
)
from tests.panel_diagrams import array_type
from tests.test_reinit_to_default import _saved_string, _string_hex
from tests.test_typed_defaults import _cluster, _round_trips

NAME = "Draw.vi"


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("Macro: Exit", '"Macro: Exit"'),
        ("", '""'),
        ("it's", '"it\'s"'),
        ('say "hi"\n', '"say \\"hi\\"\\n"'),
    ],
)
def test_a_string_constant_is_its_text_in_quotes_once(
    project: Project,  # noqa: F811
    text: str,
    shown: str,
) -> None:
    vi = Vi(NAME)
    out = vi.indicator("out", STR, ddo_class="stdString")
    vi.wire(vi.constant(STR, _string_hex(text)), out)
    project.add(vi)
    views = project.views(NAME)
    assert f"out = {shown}" in views.lvnet
    assert f"out = {shown}" in views.terse
    _round_trips(views)
    assert project.generate(NAME).function().out == text


def test_a_string_controls_saved_default_is_its_text_in_quotes_once(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    text = vi.control(
        "text",
        STR,
        REQUIRED,
        ddo_class="stdString",
        default_data=_saved_string("it's saved"),
    )
    out = vi.indicator("out", STR, ddo_class="stdString")
    vi.wire(text, out)
    project.add(vi)
    views = project.views(NAME)
    row = " ".join(
        next(ln for ln in views.lvnet.splitlines() if "in   text" in ln).split()
    )
    assert 'default "it\'s saved"' in row, row
    _round_trips(views)


def test_an_array_control_default_is_written_as_an_array_constant_is(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    one_element = "&amp;#x00;" * 3 + "&amp;#x01;" + "&amp;#x00;" * 3 + "&amp;#x07;"
    values = vi.control(
        "values",
        array_type(vi, I32),
        REQUIRED,
        ddo_class="stdArray",
        default_data=one_element,
    )
    out = vi.indicator("out", array_type(vi, I32), ddo_class="stdArray")
    vi.wire(values, out)
    project.add(vi)
    views = project.views(NAME)
    row = " ".join(
        next(ln for ln in views.lvnet.splitlines() if "in   values" in ln).split()
    )
    assert " default [7]" in row, row
    assert '"[7]"' not in views.lvnet
    _round_trips(views)


def test_a_cluster_field_name_with_an_apostrophe_is_quoted_so_it_reads_back(
    project: Project,  # noqa: F811
) -> None:
    vi = Vi(NAME)
    cluster = _cluster(vi, [("Current VI's Refnum", "Boolean"), ("count", "NumInt32")])
    saved = "&amp;#x01;" + "&amp;#x00;" * 4
    control = vi.control(
        "data", cluster, REQUIRED, ddo_class="stdClust", default_data=saved
    )
    out = vi.indicator("out", cluster, ddo_class="stdClust")
    vi.wire(control, out)
    project.add(vi)
    views = project.views(NAME)
    row = " ".join(
        next(ln for ln in views.lvnet.splitlines() if "in   data" in ln).split()
    )
    assert "default {\"Current VI's Refnum\": True, 'count': 0}" in row, row
    _round_trips(views)


def test_a_default_text_is_read_unquoted_only_where_its_type_is_written_so() -> None:
    """An unquoted value reads back as display text for an array (or a type the
    text does not resolve), but a number that is not a number is refused."""
    from lvkit.graph.lvnet_reconstruct_common import (
        LvnetReconstructError,
        parse_lvnet_value,
    )
    from lvkit.graph.lvnet_scalar import DisplayText
    from lvkit.models import LVType, LVTypeKind

    i32 = LVType(kind=LVTypeKind.PRIMITIVE, underlying_type="NumInt32")
    array = LVType(kind=LVTypeKind.ARRAY, element_type=i32, dimensions=1)
    assert parse_lvnet_value("[]", array) == DisplayText("[]")
    assert isinstance(parse_lvnet_value("[]", None), DisplayText)
    assert parse_lvnet_value("3", i32) == 3
    with pytest.raises(LvnetReconstructError):
        parse_lvnet_value("3.x", i32)
