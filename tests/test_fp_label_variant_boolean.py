"""Front-panel free labels draw their box and border colors, Variant controls
their stored frame and display-area colors, and a Boolean of an unmapped kind
stays inside its body."""

from __future__ import annotations

import re

from lvkit.parser.layout import ClusterFieldGeom, ClusterGeom
from lvkit.parser.models import (
    ParsedFPControl,
    ParsedFPFontRun,
    ParsedFPLabel,
    ParsedFPPane,
    ParsedFPPart,
    ParsedFPPartState,
    ParsedFrontPanel,
)
from lvkit.render.front_panel import render_front_panel_svg
from lvkit.render.style import DEFAULT_THEME

from .test_front_panel_render import _control, _rects_filled

_TAG_RE = re.compile(r"<(rect|circle|text)\b([^>]*)>")
_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')


def _shapes(svg: str, tag: str) -> list[dict[str, str]]:
    return [
        dict(_ATTR_RE.findall(attrs))
        for name, attrs in _TAG_RE.findall(svg)
        if name == tag
    ]


def _label(
    bg: str | None, fg: str | None, run_color: str | None = None
) -> ParsedFPLabel:
    runs = [ParsedFPFontRun(0, None, run_color)] if run_color else []
    return ParsedFPLabel(
        uid="1",
        bounds=(10, 10, 40, 110),
        text="Note",
        fg_color=fg,
        bg_color=bg,
        starts_hidden=False,
        font_runs=runs,
        font=None,
    )


def _label_svg(label: ParsedFPLabel) -> str:
    pane = ParsedFPPane(
        bounds=(0, 0, 100, 300), origin=(0, 0), objects=[label], doc_bounds=None
    )
    return render_front_panel_svg(
        ParsedFrontPanel(controls=[], panel_bounds=(0, 0, 100, 300), layout=pane)
    )


def _text_fill(svg: str) -> str | None:
    match = re.search(r"<text [^>]*>Note</text>", svg)
    assert match is not None
    return dict(_ATTR_RE.findall(match.group(0))).get("fill")


def test_a_label_with_both_colors_is_a_filled_box_with_a_border() -> None:
    svg = _label_svg(_label("#FFCC99", "#FF9900"))
    assert _rects_filled(svg, "#FFCC99", stroke="#FF9900")
    assert _text_fill(svg) != "#FF9900"


def test_a_label_with_a_background_only_has_no_border() -> None:
    svg = _label_svg(_label("#FFFFD7", None))
    assert _rects_filled(svg, "#FFFFD7")
    box = next(r for r in _shapes(svg, "rect") if r.get("fill") == "#FFFFD7")
    assert "stroke" not in box


def test_a_label_with_no_colors_draws_no_box() -> None:
    plain = _label_svg(_label(None, None))
    colored = _label_svg(_label("#FFFFD7", None))
    assert len(_shapes(plain, "rect")) == len(_shapes(colored, "rect")) - 1


def test_the_text_color_is_the_runs_not_the_borders() -> None:
    svg = _label_svg(_label("#F8F8F8", "#BBBBBB", run_color="#333333"))
    assert _text_fill(svg) == "#333333"
    assert _rects_filled(svg, "#F8F8F8", stroke="#BBBBBB")


def _variant(parts: list[ParsedFPPart]) -> ParsedFPControl:
    return _control("V", "stdLvVariant", (0, 0, 150, 94), parts=parts)


def _panel_svg(ctrl: ParsedFPControl) -> str:
    return render_front_panel_svg(
        ParsedFrontPanel(controls=[ctrl], panel_bounds=(0, 0, 500, 500)),
        window_frame=False,
    )


_DARK_BAND = 'fill="rgba(0,0,0,'


def test_a_variant_draws_its_frame_as_a_bevel_around_its_filled_area() -> None:
    parts = [
        ParsedFPPart(
            9, "cosm", (0, 19, 150, 94), fg_color="#B3B3B3", bg_color="#B3B3B3"
        ),
        ParsedFPPart(
            11, "label", (6, 21, 148, 92), fg_color="#B3B3B3", bg_color="#B3B3B3"
        ),
    ]
    svg = _panel_svg(_variant(parts))
    assert _DARK_BAND in svg
    assert _rects_filled(svg, "#B3B3B3")
    assert not _rects_filled(
        svg, DEFAULT_THEME.fp_value_fill, stroke=DEFAULT_THEME.struct_border
    )


def test_a_variant_with_no_parts_is_the_plain_box() -> None:
    svg = render_front_panel_svg(
        ParsedFrontPanel(controls=[_variant([])], panel_bounds=(0, 0, 200, 200))
    )
    assert _rects_filled(
        svg, DEFAULT_THEME.fp_value_fill, stroke=DEFAULT_THEME.struct_border
    )


def _boolean(
    width: int,
    height: int,
    on: bool,
    states: tuple[ParsedFPPartState, ...] = (),
    texts: tuple[str, ...] = (),
) -> tuple[str, tuple[float, float, float, float]]:
    """The SVG of an unmapped-kind Boolean whose body is ``width`` x ``height``
    at (50, 50), and that body's rect."""
    body = ParsedFPPart(
        21, "bigMultiCosm", (0, 0, height, width), image_ids=(-1, -2), states=states
    )
    parts = [body]
    if texts:
        parts.append(ParsedFPPart(22, "multiLabel", (0, 0, height, width), texts=texts))
    ctrl = _control(
        "B",
        "stdBool",
        (50, 50, 50 + height, 50 + width),
        default_value="True" if on else "False",
        parts=parts,
    )
    svg = render_front_panel_svg(
        ParsedFrontPanel(controls=[ctrl], panel_bounds=(0, 0, 200, 200))
    )
    return svg, (50.0, 50.0, 50.0 + width, 50.0 + height)


def _assert_inside(svg: str, body: tuple[float, float, float, float]) -> None:
    x1, y1, x2, y2 = body
    drawn = [r for r in _shapes(svg, "rect") if "rx" in r]
    assert drawn
    for r in drawn:
        x, y = float(r["x"]), float(r["y"])
        assert x >= x1 - 0.01 and y >= y1 - 0.01
        assert x + float(r["width"]) <= x2 + 0.01
        assert y + float(r["height"]) <= y2 + 0.01
    for c in _shapes(svg, "circle"):
        cx, cy, radius = float(c["cx"]), float(c["cy"]), float(c["r"])
        assert cx - radius >= x1 - 0.01 and cx + radius <= x2 + 0.01
        assert cy - radius >= y1 - 0.01 and cy + radius <= y2 + 0.01


def _thumb(svg: str) -> dict[str, str]:
    (thumb,) = _shapes(svg, "circle")
    return thumb


def test_a_tall_boolean_off_has_its_thumb_in_the_lower_half() -> None:
    svg, body = _boolean(15, 30, on=False)
    _assert_inside(svg, body)
    assert float(_thumb(svg)["cy"]) > (body[1] + body[3]) / 2


def test_a_tall_boolean_on_has_its_thumb_in_the_upper_half() -> None:
    svg, body = _boolean(15, 30, on=True)
    _assert_inside(svg, body)
    assert float(_thumb(svg)["cy"]) < (body[1] + body[3]) / 2


def test_a_wide_boolean_on_has_its_thumb_in_the_right_half() -> None:
    svg, body = _boolean(40, 20, on=True)
    _assert_inside(svg, body)
    assert float(_thumb(svg)["cx"]) > (body[0] + body[2]) / 2


def test_a_square_boolean_is_one_rounded_rect_in_its_state_color() -> None:
    states = (
        ParsedFPPartState((0, 0, 19, 19), bg_color="#006600"),
        ParsedFPPartState((0, 0, 19, 19), bg_color="#00FF00"),
    )
    svg, body = _boolean(19, 19, on=True, states=states)
    _assert_inside(svg, body)
    assert not _shapes(svg, "circle")
    assert _rects_filled(svg, "#00FF00")


def test_a_boolean_caption_is_drawn_on_the_body() -> None:
    svg, body = _boolean(40, 20, on=False, texts=("OK",))
    _assert_inside(svg, body)
    assert ">OK</text>" in svg


def _part(part_id, cls, bounds, image_ids=(), **kw) -> ParsedFPPart:  # noqa: ANN001, ANN003
    return ParsedFPPart(part_id, cls, bounds, image_ids=tuple(image_ids), **kw)


def _cluster_with_frame(frame_id: int) -> ParsedFPControl:
    return _control(
        "C",
        "stdClust",
        (0, 0, 44, 74),
        parts=[
            _part(28, "cosm", (4, 4, 40, 70), (0,), bg_color="#B3B3B3"),
            _part(9, "cosm", (0, 0, 44, 74), (frame_id,), fg_color="#B3B3B3"),
        ],
    )


def test_a_cluster_frame_of_an_unmeasured_look_is_a_bevel() -> None:
    assert _DARK_BAND in _panel_svg(_cluster_with_frame(-238))


def test_a_modern_cluster_frame_is_still_the_bevel_in_the_frames_color() -> None:
    svg = _panel_svg(_cluster_with_frame(-412))
    assert svg.count(_DARK_BAND) == 8
    assert _rects_filled(svg, "#B3B3B3")


def test_a_cluster_frame_of_a_measured_system_look_is_not_a_bevel() -> None:
    assert _DARK_BAND not in _panel_svg(_cluster_with_frame(-301))


def _refnum(parts: list[ParsedFPPart], **kw) -> ParsedFPControl:  # noqa: ANN003
    return _control("R", "stdRefNum", (0, 0, 200, 120), parts=parts, **kw)


def _refnum_parts() -> list[ParsedFPPart]:
    return [
        _part(1, "cosm", (17, 1, 49, 33), (-7115,)),
        _part(9, "multiCosm", (17, 26, 100, 120), (-276, -240), fg_color="#B3B3B3"),
        _part(28, "cosm", (22, 31, 95, 115), (-239,), bg_color="#B3B3B3"),
    ]


def test_a_refnum_with_a_frame_draws_a_bevel_an_icon_and_its_payload() -> None:
    geom = ClusterGeom(
        width=60.0,
        height=40.0,
        fields=(
            ClusterFieldGeom(
                name="count", value_rect=(5.0, 5.0, 55.0, 25.0), label_rect=None
            ),
        ),
    )
    field = _control("count", "stdNum", (0, 0, 20, 50), default_value="77")
    svg = _panel_svg(_refnum(_refnum_parts(), children=[field], cluster_geom=geom))
    assert _DARK_BAND in svg
    assert ">77<" in svg
    assert "<polygon" in svg


def test_a_refnum_icon_is_drawn_at_its_own_part_size() -> None:
    svg = _panel_svg(_refnum(_refnum_parts()))
    # the dog-ear of the 32 by 32 icon part spans no more than that 32-wide part
    xs = [
        float(x)
        for points in re.findall(r'<polygon points="([^"]*)" fill="#', svg)
        for x, _y in (pair.split(",") for pair in points.split())
    ]
    assert xs
    assert 0 < max(xs) - min(xs) <= 32.5


def test_a_refnum_with_no_parts_is_the_plain_refnum_glyph() -> None:
    from lvkit.render.front_panel.controls.resolve import resolve_glyph
    from lvkit.render.glyph import RefnumGlyph

    assert isinstance(resolve_glyph(_refnum([]), DEFAULT_THEME), RefnumGlyph)
