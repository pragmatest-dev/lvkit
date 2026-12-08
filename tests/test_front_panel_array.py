"""Front-panel array control: drawn from the heap's own parts.

Hermetic -- synthetic parts shaped like a real array control's ``partsList``
(frame ``partID`` 9, index bezel 30 / index 8002, viewport 28, scrollbar 39,
caption 16), plus the numeric format spec and the parser's capture of hidden
flags, sub-parts, saved element values and format strings.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import replace

from lvkit.parser.models import (
    ParsedFPControl,
    ParsedFPPane,
    ParsedFPPart,
    ParsedFPTabPage,
    ParsedFrontPanel,
)
from lvkit.parser.vi import _parse_ddo
from lvkit.render.front_panel import render_front_panel_svg
from lvkit.render.front_panel.controls import resolve_glyph, value_bounds
from lvkit.render.front_panel.controls.number_format import format_number
from lvkit.render.style import DEFAULT_THEME

# (top, left, bottom, right), control-local. A 123x265 control whose caption
# strip (16-17px) and index bezel sit above the content: the value box is the
# union of the non-label parts, so it starts at y=16 and is 115 wide.
_HIDDEN = 395578
_SHOWN = 395570


def _index_part(flags: int) -> ParsedFPPart:
    sub = [
        ParsedFPPart(10, "numLabel", (9, 27, 26, 48)),
        ParsedFPPart(2, "bigMultiCosm", (6, 7, 17, 22)),
        ParsedFPPart(3, "bigMultiCosm", (17, 7, 28, 22)),
    ]
    return ParsedFPPart(8002, "stdNum", (20, 2, 57, 62), {}, sub, flags=flags)


def _array(
    index_flags: int,
    scrollbar_flags: int = 0,
    **kw,
) -> ParsedFPControl:
    parts = [
        ParsedFPPart(16, "label", (0, 0, 17, 123)),
        _index_part(index_flags),
        ParsedFPPart(30, "cosm", (16, 0, 59, 65)),
        ParsedFPPart(28, "cosm", (25, 66, 255, 88 + 66)),
        ParsedFPPart(39, "cosm", (25, 154, 255, 171), flags=scrollbar_flags),
        ParsedFPPart(9, "cosm", (18, 59, 265, 174)),
        ParsedFPPart(None, "stdNum", (25, 66, 48, 154), {"typeDesc": "TypeID(39)"}),
    ]
    return ParsedFPControl(
        uid="7",
        name="Steps",
        control_type="indArr",
        bounds=(0, 0, 265, 174),
        parts=parts,
        **kw,
    )


def _svg(ctrl: ParsedFPControl) -> str:
    fp = ParsedFrontPanel(controls=[ctrl], panel_bounds=(0, 0, 400, 600))
    return render_front_panel_svg(fp)


def test_value_box_is_union_of_non_label_parts() -> None:
    """The array's drawn box excludes the caption strip: it starts at the top of
    the first non-label part (the index bezel, y=16) -- the same box a cluster
    hands a nested field -- and a top-level array is placed into it."""
    glyph = resolve_glyph(_array(_HIDDEN), DEFAULT_THEME)
    assert glyph.native_size == (174.0, 249.0)  # type: ignore[attr-defined]
    x1, y1, x2, y2 = value_bounds(glyph, (100.0, 50.0, 274.0, 315.0))
    assert (x1, y1, x2, y2) == (100.0, 66.0, 274.0, 315.0)


def test_hidden_index_draws_no_selector_shown_index_does() -> None:
    assert 'class="lv-array-index"' not in _svg(_array(_HIDDEN))
    assert 'class="lv-array-index"' in _svg(_array(_SHOWN))


def _with_frame(
    image_id: int | None, *, viewport_bg: str | None = None
) -> ParsedFPControl:
    """``_array(_HIDDEN)`` with its frame (part 9) storing ``image_id`` and
    colors ``#B3B3B3`` (as JKI VI Tester's passIfError.vi stores them), and its
    viewport (part 28) background ``viewport_bg``."""
    ctrl = _array(_HIDDEN)
    ids = () if image_id is None else (image_id,)

    def stored(part: ParsedFPPart) -> ParsedFPPart:
        if part.part_id == 9:
            return replace(part, image_ids=ids, fg_color="#B3B3B3", bg_color="#B3B3B3")
        if part.part_id == 28:
            return replace(part, bg_color=viewport_bg)
        return part

    return replace(ctrl, parts=[stored(p) for p in ctrl.parts])


def _bevel_polygons(svg: str) -> list[list[tuple[float, float]]]:
    return [
        [(float(x), float(y)) for x, y in re.findall(r"([\d.]+),([\d.]+)", pts)]
        for pts in re.findall(r'<polygon points="([^"]*)" fill="rgba', svg)
    ]


def _stroked_widths(svg: str) -> set[int]:
    return {
        round(float(w))
        for w in re.findall(r'<rect [^>]*width="([\d.]+)"[^>]*stroke-width="1.0"', svg)
    }


def test_frame_of_a_look_not_measured_is_the_inset_edge_of_the_frame_part() -> None:
    """A frame whose picture is in no look table (``-33``, as passIfError.vi's
    array stores; or none) is the inset edge from the frame part (x 59 to 174,
    115 wide) to the viewport, dark at the top and light at the bottom, not a
    flat box in the panel's own color and not a rect over the whole 174-wide
    control that would also wrap the index area."""
    for image_id in (-33, None):
        svg = _svg(_with_frame(image_id))
        polygons = _bevel_polygons(svg)
        xs = [x for poly in polygons for x, _y in poly]
        ys = [y for poly in polygons for _x, y in poly]
        assert (min(xs), max(xs)) == (59.0, 174.0)
        assert (min(ys), max(ys)) == (18.0, 265.0)
        assert 'fill="rgba(0,0,0,' in svg and 'fill="rgba(255,255,255,' in svg
        assert 114 not in _stroked_widths(svg)


def test_inset_edge_fills_with_the_viewport_color_else_the_frame_color() -> None:
    """The inset edge's inner rect (the viewport, x 66 to 154, y 25 to 255) is
    filled with the viewport's stored background, else the frame's color."""
    inner = r'<rect x="66.0" y="25.0" width="88.0" height="230.0" fill="{}"'
    own = _svg(_with_frame(-33, viewport_bg="#FAFAFA"))
    assert re.search(inner.format("#FAFAFA"), own)
    assert re.search(inner.format("#B3B3B3"), _svg(_with_frame(-33)))


def test_modern_frame_is_the_measured_modern_drawing() -> None:
    """A Modern frame (``-412``) is ``modern.draw_frame``: no outline, the fill
    from the frame's top-left to the viewport's bottom-right, and no light band
    at the bottom and right."""
    svg = _svg(_with_frame(-412))
    fill = r'<rect x="59.0" y="18.0" width="95.0" height="237.0" fill="#B3B3B3"'
    assert re.search(fill, svg)
    assert 'fill="rgba(255,255,255,' not in svg
    assert 114 not in _stroked_widths(svg)


def test_silver_frame_stays_a_flat_box_of_the_frame_part() -> None:
    """A Silver frame (``-766``) is the flat box of ``partID`` 9 in its stored
    colors (115 wide; the backend insets a stroked rect by half its width)."""
    svg = _svg(_with_frame(-766))
    assert 114 in _stroked_widths(svg) and not {173, 174} & _stroked_widths(svg)
    assert _bevel_polygons(svg) == []


def test_saved_elements_draw_as_real_enabled_rows() -> None:
    ctrl = _array(_HIDDEN, element_values=["-40.0", "-30.0"], number_format="%#_g")
    svg = _svg(ctrl)
    assert ">-40<" in svg and ">-30<" in svg
    assert "lv-disabled-mask" in svg  # rows past the array's end stay disabled


def test_empty_array_washes_its_index_and_scrollbar() -> None:
    svg = _svg(_array(_SHOWN))
    assert svg.count("lv-disabled-mask") >= 3  # rows + index + scrollbar


def test_number_format_specs() -> None:
    assert format_number("3600.0", "%#_g") == "3600"
    assert format_number("1e-06", "%#_g") == "1E-6"
    assert format_number("0.75", "%#_g") == "0.75"
    assert format_number("-20.0", "%#_g") == "-20"
    assert format_number("10000", "%.0f") == "10000"
    assert format_number("2.0", "%.2f") == "2.00"


def test_number_format_leaves_unknown_specs_and_non_numbers_alone() -> None:
    assert format_number("3.0", "%d") == "3.0"
    assert format_number("abc", "%#_g") == "abc"
    assert format_number("3.0", None) == "3.0"


def _array_ddo() -> ET.Element:
    return ET.fromstring(
        '<ddo class="indArr" uid="1"><bounds>(0,0,100,200)</bounds>'
        "<objFlags>0</objFlags>"
        '<partsList elements="1"><SL__arrayElement class="stdNum" uid="2">'
        "<bounds>(18,-82,55,2)</bounds><objFlags>395578</objFlags>"
        "<partID>8002</partID>"
        '<partsList elements="1"><SL__arrayElement class="numLabel" uid="3">'
        "<bounds>(9,27,26,72)</bounds><objFlags>0</objFlags><partID>10</partID>"
        "</SL__arrayElement></partsList>"
        "</SL__arrayElement></partsList>"
        '<ddo class="stdNum" uid="4"><bounds>(25,7,48,88)</bounds>'
        "<objFlags>0</objFlags>"
        '<partsList elements="1"><SL__arrayElement class="numLabel" uid="5">'
        '<bounds>(3,3,20,78)</bounds><objFlags>0</objFlags><format>"%#_g"</format>'
        "</SL__arrayElement></partsList></ddo>"
        "</ddo>"
    )


def test_parser_keeps_hidden_flag_sub_parts_and_number_format() -> None:
    ctrl = _parse_ddo(_array_ddo(), "1", set())
    assert ctrl is not None
    index = next(p for p in ctrl.parts if p.part_id == 8002)
    assert index.flags == 395578
    assert [p.part_id for p in index.parts] == [10]
    assert ctrl.number_format == "%#_g"


def test_parser_carries_every_saved_element_value() -> None:
    ctrl = _parse_ddo(
        _array_ddo(), "1", set(), None, None, ["-40.0", "-30.0", "-20.0"]
    )
    assert ctrl is not None
    assert ctrl.element_values == ["-40.0", "-30.0", "-20.0"]


def test_scrollbar_only_when_its_part_is_not_hidden() -> None:
    """The scrollbar is a per-control toggle (``partID`` 39, objFlags 0x8), the
    same as the index: hidden on some arrays in the reference, visible on
    others."""
    assert 'class="lv-array-scrollbar"' in _svg(_array(_HIDDEN))
    assert 'class="lv-array-scrollbar"' not in _svg(_array(_HIDDEN, 3454))


def _numeric() -> ParsedFPControl:
    """An 85x55 numeric control: 17px caption strip, then one raised frame
    (partID 9) holding the spinner at the LEFT and a narrow readout."""
    parts = [
        ParsedFPPart(16, "label", (0, 0, 17, 79)),
        ParsedFPPart(10, "numLabel", (27, 27, 44, 73)),
        ParsedFPPart(2, "bigMultiCosm", (24, 7, 35, 22)),
        ParsedFPPart(3, "bigMultiCosm", (35, 7, 46, 22)),
        ParsedFPPart(119, "cosm", (25, 25, 46, 75)),
        ParsedFPPart(9, "cosm", (18, 0, 55, 85)),
    ]
    return ParsedFPControl(
        uid="9", name="Initial Time (S)", control_type="stdNum",
        bounds=(0, 0, 55, 85), parts=parts, default_value="3600.0",
        number_format="%#_g",
    )


def test_numeric_spinner_sits_left_of_a_narrow_readout() -> None:
    glyph = resolve_glyph(_numeric(), DEFAULT_THEME)
    assert glyph.native_size == (85.0, 37.0)  # type: ignore[attr-defined]
    spinner = glyph.spinner_local  # type: ignore[attr-defined]
    readout = glyph.readout_local  # type: ignore[attr-defined]
    assert spinner[2] <= readout[0]  # spinner entirely left of the readout
    assert readout[2] - readout[0] < 60  # narrow, not the whole control
    assert ">3600<" in _svg(_numeric())


def test_numeric_without_parts_is_a_plain_cell_with_no_spinner() -> None:
    bare = ParsedFPControl(
        uid="1", name="x", control_type="stdNum", bounds=(0, 0, 20, 80),
        default_value="5.0",
    )
    svg = _svg(bare)
    assert ">5.0<" in svg
    assert svg.count("<polygon") == 0


def test_panel_with_an_array_carries_the_array_controller() -> None:
    """A panel holding an array, on its own or as a cluster field, carries the
    script that scrolls an array by its index; a panel without one, or one
    rendered without ``interactive``, carries none."""
    array_script = "__lvArrInit"
    assert array_script in _svg(_array(_SHOWN))
    in_cluster = ParsedFPControl(
        uid="9",
        name="Settings",
        control_type="stdClust",
        bounds=(0, 0, 300, 200),
        children=[_array(_SHOWN)],
    )
    panel = ParsedFrontPanel(controls=[in_cluster], panel_bounds=(0, 0, 400, 600))
    assert array_script in render_front_panel_svg(panel)
    lone = ParsedFPControl(
        uid="8", name="Count", control_type="stdNum", bounds=(0, 0, 20, 60)
    )
    no_array = ParsedFrontPanel(controls=[lone], panel_bounds=(0, 0, 400, 600))
    assert array_script not in render_front_panel_svg(no_array)
    panel = ParsedFrontPanel(controls=[_array(_SHOWN)], panel_bounds=(0, 0, 400, 600))
    assert array_script not in render_front_panel_svg(panel, interactive=False)


def test_index_and_scrollbar_arrows_scroll_the_array() -> None:
    """The index's spinner and the scrollbar's arrow buttons are the array
    controller's prev / next targets on the array's own id (uid 7); with the
    index hidden, the scrollbar's arrows still are."""
    def targets(svg: str) -> list[tuple[str, str]]:
        return re.findall(r'data-lv-action="(\w+)" data-lv-struct="(\w+)"', svg)

    assert sorted(targets(_svg(_array(_SHOWN)))) == [
        ("next", "7"), ("next", "7"), ("prev", "7"), ("prev", "7")
    ]
    assert sorted(targets(_svg(_array(_HIDDEN)))) == [("next", "7"), ("prev", "7")]


def test_scrollbar_thumb_travel_spans_the_track_left_by_the_thumb() -> None:
    """The thumb records how far it can move (``data-lv-travel``): none when every
    element fits the 10 rows shown, and the track left below a 10-of-30 thumb
    when 30 do not, so the controller puts it at the bottom at the last one."""
    fits = _svg(_array(_HIDDEN, element_values=["1.0", "2.0", "3.0", "4.0"]))
    assert 'data-lv-travel="0.00"' in fits
    values = [str(float(v)) for v in range(30)]
    longer = _svg(_array(_HIDDEN, element_values=values))
    assert 'data-lv-travel="130.67"' in longer


def test_array_on_a_tab_page_carries_the_array_controller() -> None:
    """An array placed on a tab control's page is a placed control too, so its
    panel carries the array controller."""
    tab = ParsedFPControl(
        uid="3",
        name="Tabs",
        control_type="tabControl",
        bounds=(0, 0, 400, 300),
        tab_pages=[ParsedFPTabPage(name="Page 1", bounds=(20, 0, 400, 300),
                                   objects=[_array(_SHOWN)])],
    )
    panel = ParsedFrontPanel(
        controls=[tab],
        panel_bounds=(0, 0, 400, 600),
        layout=ParsedFPPane(bounds=(0, 0, 400, 600), origin=(0, 0), objects=[tab]),
    )
    assert "__lvArrInit" in render_front_panel_svg(panel)


def test_each_drawn_array_is_its_own_box() -> None:
    """Every drawn array is one ``lv-array-box`` group holding its own carrier,
    so the controller keeps one index per drawn copy."""
    svg = _svg(_array(_SHOWN))
    assert svg.count('class="lv-array-box"') == 1
    box = svg[svg.index('class="lv-array-box"') :]
    for part in ("lv-array-col", "lv-array-index", "lv-array-scrollbar", "lv-len"):
        assert part in box
