"""An unwired input whose default is a fixed value shows that value in lvnet and
generates that value, whatever its type (a number, an array, a cluster, a Variant),
read against the type the call records for the input: one tiny diagram per kind,
its lvnet lines (terse and verbose, read back) and its generated code run."""

from __future__ import annotations

import pytest
from PIL import Image, ImageDraw, ImageFont

from lvkit.graph.lvnet_parse import parse_lvnet
from lvkit.graph.lvnet_reconstruct import reconstruct_module
from lvkit.graph.netlist import build_netlist_from_graph, render_lvnet
from lvkit.graph.typed_default import typed_default
from lvkit.models import ClusterField, LVType, LVTypeKind
from tests.error_diagrams import (
    BOOL,
    I32,
    REQUIRED,
    STR,
    Project,
    Vi,
    project,  # noqa: F401  (the fixture)
)
from tests.panel_diagrams import array_type, cluster_type
from tests.test_lvnet_identity import _assert_graph_identity

PICTURE = '<TypeDesc Type="Picture" />'
VARIANT = '<TypeDesc Type="Variant" Format="inline" />'
PICTURE_LIB = "picture/picture.llb"
PIXMAP_LIB = "picture/pixmap.llb"


def _labelled(vi: Vi, base: str, labels: list[str]) -> list[int]:
    """One type of ``base`` for each label (a cluster field)."""
    return [vi.add_type(f'<TypeDesc Type="{base}" Label="{n}" />') for n in labels]


def _cluster(vi: Vi, fields: list[tuple[str, str]]) -> int:
    """An anonymous cluster of ``(label, TypeDesc type name)`` fields."""
    return cluster_type(
        vi, [_labelled(vi, base, [label])[0] for label, base in fields]
    )


def _rect(vi: Vi) -> int:
    return _cluster(vi, [(n, "NumInt32") for n in "left top right bottom".split()])


def _point(vi: Vi) -> int:
    return _cluster(vi, [("x", "NumInt16"), ("y", "NumInt16")])


def _round_trips(views) -> None:  # noqa: ANN001
    module = build_netlist_from_graph(views.graph, views.vi)
    rebuilt = reconstruct_module(parse_lvnet(views.lvnet))
    _assert_graph_identity(module, rebuilt, "Draw.vi")
    assert render_lvnet(rebuilt, display_name="Draw.vi", verbose=True) == views.lvnet
    assert render_lvnet(
        reconstruct_module(parse_lvnet(views.terse)), display_name="Draw.vi"
    ) == views.terse


def _line(text: str, label: str) -> str:
    """The lvnet line of the input labelled ``label``, from its type on."""
    rows = [ln for ln in text.splitlines() if f"in   {label}" in ln]
    assert rows, f"no input {label!r} in\n{text}"
    return " ".join(rows[0].split())


def _pen_vi() -> Vi:
    vi = Vi("Draw.vi")
    picture = vi.add_type(PICTURE)
    pen_fields = _labelled(vi, "NumInt16", ["Width"]) + _labelled(
        vi, "EnumU16", ["Style"]
    )
    pen = cluster_type(vi, pen_fields)
    rect = vi.control("rect", _rect(vi), REQUIRED)
    fill = vi.control("fill", BOOL, REQUIRED)
    out = vi.indicator("new_picture", picture)
    call = vi.call(
        "Draw Rect.vi",
        [
            ("picture", 0, picture, False),
            ("rect", 2, _rect(vi), False),
            ("fill?", 3, BOOL, False),
            ("new picture", 6, picture, True),
            ("pen", 8, pen, False),
        ],
        vilib=PICTURE_LIB,
    )
    vi.wire(rect, call["rect"])
    vi.wire(fill, call["fill?"])
    vi.wire(call["new picture"], out)
    return vi


def test_the_default_pen_is_a_cluster_of_a_width_of_one_and_the_solid_style(
    project: Project,  # noqa: F811
) -> None:
    project.add(_pen_vi())
    views = project.views("Draw.vi")
    assert _line(views.lvnet, "pen").endswith("default {'Width': 1, 'Style': 0}")
    assert "(default pen)" not in views.lvnet
    _round_trips(views)
    package = project.generate("Draw.vi")
    assert "(1, 0)" in package.source
    image = package.function(rect=(0, 0, 5, 5), fill=False).new_picture
    assert image.getpixel((0, 2)) == (0, 0, 0, 255)
    assert image.getpixel((2, 2)) == (0, 0, 0, 0)


def test_an_unwired_picture_input_is_the_empty_picture(
    project: Project,  # noqa: F811
) -> None:
    """Draw Rect's ``picture`` is unwired: the empty picture, shown and written as
    an empty Picture constant is (``None``), drawn onto as a fresh picture."""
    project.add(_pen_vi())
    views = project.views("Draw.vi")
    # The form an empty Picture constant has in lvnet.
    assert _line(views.lvnet, "picture").endswith('default "None"')
    assert "(empty picture)" not in views.lvnet
    _round_trips(views)
    image = project.generate("Draw.vi").function(rect=(0, 0, 5, 5), fill=True)
    assert image.new_picture.getpixel((2, 2)) == (0, 0, 0, 255)


def _text_rect_vi() -> Vi:
    vi = Vi("Draw.vi")
    font = _cluster(
        vi,
        [
            ("Font Name:", "String"),
            ("Size", "NumInt16"),
            ("Strikeout?", "Boolean"),
            ("Italic?", "Boolean"),
        ],
    )
    point = _point(vi)
    text = vi.control("text", STR, REQUIRED)
    out = vi.indicator("rect", _rect(vi))
    call = vi.call(
        "Get Text Rect.vi",
        [
            ("alignment", 0, point, False),
            ("desired font", 1, I32, False),
            ("origin", 2, point, False),
            ("text", 3, STR, False),
            ("text orientation", 4, I32, False),
            ("font", 5, font, False),
            ("rect", 7, _rect(vi), True),
        ],
        vilib=PICTURE_LIB,
    )
    vi.wire(text, call["text"])
    vi.wire(call["rect"], out)
    return vi


def test_an_unwired_point_is_the_cluster_of_zeros_and_a_font_the_cluster_of_defaults(
    project: Project,  # noqa: F811
) -> None:
    project.add(_text_rect_vi())
    views = project.views("Draw.vi")
    assert _line(views.lvnet, "origin(0,0)").endswith("default {'x': 0, 'y': 0}")
    assert _line(views.lvnet, '"alignment(left, top)"').endswith(
        "default {'x': 0, 'y': 0}"
    )
    assert _line(views.lvnet, "[user-specified font]").endswith(
        "default {'Font Name:': '', 'Size': 0, 'Strikeout?': False, "
        "'Italic?': False}"
    )
    for words in ("(0, 0)", "(ignored)"):
        assert words not in views.lvnet
    _round_trips(views)
    package = project.generate("Draw.vi")
    assert "('', 0, False, False)" in package.source
    left, top, right, bottom = package.function(text="Hi").rect

    box = ImageDraw.Draw(Image.new("RGBA", (1, 1))).multiline_textbbox(
        (0, 0), "Hi", font=ImageFont.load_default(13)
    )
    assert (left, top, right, bottom) == (0, 0, box[2], box[3])


def _flatten_vi() -> Vi:
    vi = Vi("Draw.vi")
    ints = _labelled(vi, "NumInt32", ["v"])[0]
    arrays = array_type(vi, ints)
    point = _point(vi)
    image_data = _cluster(vi, [("kind", "NumInt32"), ("depth", "NumInt32")])
    pixmap = vi.control("pixmap_24bit", arrays, REQUIRED)
    out = vi.indicator("image_data", image_data)
    call = vi.call(
        "Flatten Pixmap.vi",
        [
            ("image data", 2, image_data, True),
            ("mask", 4, arrays, False),
            ("colors", 6, arrays, False),
            ("top left", 7, point, False),
            ("1-bit pixmap", 8, arrays, False),
            ("4-bit pixmap", 9, arrays, False),
            ("8-bit pixmap", 10, arrays, False),
            ("24-bit pixmap", 11, arrays, False),
        ],
        vilib=PIXMAP_LIB,
    )
    vi.wire(pixmap, call["24-bit pixmap"])
    vi.wire(call["image data"], out)
    return vi


def test_an_unwired_array_input_is_the_empty_array(
    project: Project,  # noqa: F811
) -> None:
    project.add(_flatten_vi())
    views = project.views("Draw.vi")
    for label in ("mask", "colors", '"1-bit pixmap  "', "4-bit pixmap"):
        assert _line(views.lvnet, label).endswith("default []"), label
    assert "(empty array)" not in views.lvnet
    _round_trips(views)


def _variant_vi() -> Vi:
    vi = Vi("Draw.vi")
    variant = vi.add_type(VARIANT)
    name = vi.control("name", STR, REQUIRED)
    table = vi.control("table", variant, REQUIRED)
    out = vi.indicator("value", variant)
    node = vi.primitive(
        8205,
        [
            ("value", 1, variant, True),
            ("found", 2, BOOL, True),
            ("duplicate", 3, variant, True),
            ("default value", 5, variant, False),
            ("name", 6, STR, False),
            ("variant", 7, variant, False),
        ],
    )
    vi.wire(name, node["name"])
    vi.wire(table, node["variant"])
    vi.wire(node["value"], out)
    return vi


def test_an_unwired_default_value_of_get_variant_attribute_is_the_empty_variant(
    project: Project,  # noqa: F811
) -> None:
    project.add(_variant_vi())
    views = project.views("Draw.vi")
    row = _line(views.lvnet, "default value")
    assert row.endswith('default "Variant()"'), row
    assert "(empty variant)" not in views.lvnet
    _round_trips(views)
    package = project.generate("Draw.vi")
    variants = package.variants
    absent = package.function(name="x", table=variants.Variant()).value
    assert absent == variants.Variant()


def test_a_default_that_is_no_value_of_the_inputs_type_is_the_bare_default(
    project: Project,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A pen wired as a number: the list default fits no number."""
    vi = Vi("Draw.vi")
    picture = vi.add_type(PICTURE)
    rect = vi.control("rect", _rect(vi), REQUIRED)
    out = vi.indicator("new_picture", picture)
    call = vi.call(
        "Draw Rect.vi",
        [
            ("picture", 0, picture, False),
            ("rect", 2, _rect(vi), False),
            ("new picture", 6, picture, True),
            ("pen", 8, I32, False),
        ],
        vilib=PICTURE_LIB,
    )
    vi.wire(rect, call["rect"])
    vi.wire(call["new picture"], out)
    project.add(vi)
    views = project.views("Draw.vi")
    assert _line(views.lvnet, "pen").endswith(": I32 default")
    assert "is not a value of its type" in caplog.text


def _prim(name: str) -> LVType:
    return LVType(kind=LVTypeKind.PRIMITIVE, underlying_type=name)


def _record(*fields: tuple[str, LVType]) -> LVType:
    return LVType(
        kind=LVTypeKind.CLUSTER,
        fields=[ClusterField(name=n, type=t) for n, t in fields],
    )


def test_a_cluster_default_leaves_out_fields_that_hold_their_types_default() -> None:
    record = _record(
        ("n", _prim("NumInt16")),
        ("x", _prim("NumFloat64")),
        ("on", _prim("Boolean")),
        ("s", _prim("String")),
    )
    typed = typed_default([7], record)
    assert typed is not None
    assert typed.display == "{'n': 7, 'x': 0.0, 'on': False, 's': ''}"
    assert typed.structured == {"n": "7", "x": "0.0", "on": "False", "s": "''"}
    assert typed_default([], record) is not None


def test_an_array_default_is_read_to_its_dimensions() -> None:
    grid = LVType(
        kind=LVTypeKind.ARRAY, element_type=_prim("NumInt32"), dimensions=2
    )
    typed = typed_default([[1, 2], [3]], grid)
    assert typed is not None
    assert typed.display == "[[1, 2], [3]]"
    assert typed.structured == [["1", "2"], ["3"]]
    assert typed_default([1, 2], grid) is None


@pytest.mark.parametrize(
    ("value", "lv_type"),
    [
        ([1, 2, 3], _record(("a", _prim("NumInt32")), ("b", _prim("NumInt32")))),
        (["x"], _record(("a", _prim("NumInt32")))),
        ([True], _record(("a", _prim("NumInt32")))),
        ([1], _prim("NumInt32")),
        ([0], _prim("Variant")),
        ([], None),
        ([], LVType(kind=LVTypeKind.CLUSTER, fields=[])),
    ],
)
def test_a_list_that_is_no_value_of_the_type_is_not_read(
    value: list, lv_type: LVType | None
) -> None:
    assert typed_default(value, lv_type) is None
