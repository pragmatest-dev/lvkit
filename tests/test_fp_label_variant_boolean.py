"""Front-panel free labels draw their box and border colors, Variant controls
their stored frame and display-area colors, and a Boolean of an unmapped kind
stays inside its body."""

from __future__ import annotations

import re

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


def test_a_variant_draws_its_frame_and_area_in_their_stored_colors() -> None:
    parts = [
        ParsedFPPart(
            9, "cosm", (0, 19, 150, 94), fg_color="#B3B3B3", bg_color="#B3B3B3"
        ),
        ParsedFPPart(
            11, "label", (6, 21, 148, 92), fg_color="#B3B3B3", bg_color="#B3B3B3"
        ),
    ]
    svg = render_front_panel_svg(
        ParsedFrontPanel(controls=[_variant(parts)], panel_bounds=(0, 0, 200, 200))
    )
    assert len(_rects_filled(svg, "#B3B3B3", stroke="#B3B3B3")) == 2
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
