"""Hidden objects and tab pages on a front panel's picture, built from tiny
hand-made heaps: a hidden object is placed and drawn in a ``lv-hidden`` group
(invisible until a page asks), the viewBox holds the shown objects and the window,
the root names the box of every object; a tab control's pages are frames."""

from __future__ import annotations

import re
from pathlib import Path

from lvkit.parser.models import (
    ParsedFPControl,
    ParsedFPPane,
    ParsedFPPart,
    ParsedFPSubPanel,
    ParsedFPTabPage,
    ParsedFrontPanel,
)
from lvkit.render.front_panel import render_front_panel_svg
from lvkit.render.front_panel.geometry import (
    build_boxes,
    content_bounds,
    extent_bounds,
)

from .test_fp_structure import (
    _cosm,
    _fpdco,
    _grouper,
    _label,
    _plain,
)

_HIDDEN = 8


def _hidden_fpdco(uid: int, bounds: str) -> str:
    """A control whose own ddo ``objFlags`` set the hidden bit."""
    return (
        f'<SL__arrayElement class="fPDCO" uid="{uid}">'
        f'<ddo class="stdBool" uid="{uid + 1000}"><objFlags>{_HIDDEN}</objFlags>'
        f"<bounds>{bounds}</bounds></ddo></SL__arrayElement>"
    )


def _hidden_cosm(uid: int, bounds: str) -> str:
    return _cosm(uid, bounds).replace(
        "<bounds>", f"<objFlags>{_HIDDEN}</objFlags><bounds>", 1
    )


def _subpanel(uid: int, bounds: str, flags: int) -> str:
    return (
        f'<SL__arrayElement class="stdSubPanel" uid="{uid}">'
        f"<objFlags>{flags}</objFlags><bounds>{bounds}</bounds>"
        '<partsList elements="0"></partsList></SL__arrayElement>'
    )


def _view_box(svg: str) -> tuple[float, ...]:
    found = re.search(r'viewBox="([^"]*)"', svg)
    assert found
    return tuple(float(v) for v in found.group(1).split())


def _attr(svg: str, name: str) -> tuple[float, ...]:
    found = re.search(rf'data-{name}="([^"]*)"', svg)
    assert found, name
    return tuple(float(v) for v in found.group(1).split())


def _hidden_groups(svg: str) -> int:
    return svg.count('<g class="lv-hidden">')


def test_a_hidden_control_is_placed_marked_and_drawn_in_a_hidden_group(
    tmp_path: Path,
) -> None:
    panel = _plain(
        tmp_path,
        _fpdco(5, "(10, 20, 30, 40)"),
        _hidden_fpdco(6, "(250, 350, 280, 390)"),
    )
    boxes = build_boxes(panel)
    by_uid = {b.obj.uid: b for b in boxes if isinstance(b.obj, ParsedFPControl)}
    assert [by_uid["5"].hidden, by_uid["6"].hidden] == [False, True]
    assert panel.controls[1].starts_hidden is True
    svg = render_front_panel_svg(panel)
    assert _hidden_groups(svg) == 1
    # the window is (0, 0, 400, 300): the hidden control at the corner stays
    # inside it, so the viewBox is the window padded
    assert _view_box(svg) == (-12.0, -12.0, 424.0, 324.0)
    assert _attr(svg, "lv-window") == (0.0, 0.0, 400.0, 300.0)
    assert _attr(svg, "lv-extent") == (-12.0, -12.0, 412.0, 312.0)


def test_a_hidden_object_outside_the_window_is_only_in_the_extent(
    tmp_path: Path,
) -> None:
    panel = _plain(
        tmp_path,
        _fpdco(5, "(10, 20, 30, 40)"),
        _hidden_fpdco(6, "(500, 600, 540, 700)"),
    )
    boxes = build_boxes(panel)
    assert content_bounds(boxes) == (-12.0, -12.0, 412.0, 312.0)
    assert extent_bounds(boxes) == (-12.0, -12.0, 712.0, 552.0)
    svg = render_front_panel_svg(panel)
    assert _view_box(svg) == (-12.0, -12.0, 424.0, 324.0)
    assert _attr(svg, "lv-extent") == (-12.0, -12.0, 712.0, 552.0)


def test_a_hidden_free_label_is_drawn_in_a_hidden_group(tmp_path: Path) -> None:
    panel = _plain(
        tmp_path,
        _label(7, "(500, 600, 520, 700)", "Secret", flags=_HIDDEN),
        _label(8, "(10, 10, 30, 90)", "Shown"),
    )
    svg = render_front_panel_svg(panel)
    assert _hidden_groups(svg) == 1
    group = svg[svg.index('<g class="lv-hidden">') :]
    assert ">Secret<" in group[: group.index("</g>")]
    assert ">Shown<" in svg
    assert _attr(svg, "lv-extent")[2] == 712.0


def test_a_hidden_decoration_is_drawn_in_a_hidden_group(tmp_path: Path) -> None:
    panel = _plain(tmp_path, _hidden_cosm(9, "(500, 600, 520, 700)"))
    svg = render_front_panel_svg(panel)
    assert _hidden_groups(svg) == 1
    assert _view_box(svg) == (-12.0, -12.0, 424.0, 324.0)
    assert _attr(svg, "lv-extent") == (-12.0, -12.0, 712.0, 532.0)


def test_a_hidden_subpanel_is_drawn_in_a_hidden_group(tmp_path: Path) -> None:
    panel = _plain(
        tmp_path,
        _subpanel(11, "(500, 600, 560, 700)", _HIDDEN),
        _subpanel(12, "(10, 10, 50, 90)", 4),
    )
    layout_objects = panel.layout.objects  # type: ignore[union-attr]
    subpanels = [o for o in layout_objects if isinstance(o, ParsedFPSubPanel)]
    assert [s.starts_hidden for s in subpanels] == [True, False]
    svg = render_front_panel_svg(panel)
    assert _hidden_groups(svg) == 1
    assert _attr(svg, "lv-extent")[2] == 712.0


def test_everything_in_a_hidden_container_is_hidden(tmp_path: Path) -> None:
    hidden_group = _grouper(
        9, "(100, 100, 200, 200)", _fpdco(5, "(0, 0, 10, 10)")
    ).replace("<bounds>", f"<objFlags>{_HIDDEN}</objFlags><bounds>", 1)
    panel = _plain(tmp_path, hidden_group, _fpdco(6, "(0, 0, 10, 10)"))
    boxes = build_boxes(panel)
    flags = {b.obj.uid: b.hidden for b in boxes if isinstance(b.obj, ParsedFPControl)}
    assert flags == {"5": True, "6": False}


def test_a_hidden_cluster_field_is_drawn_faded_not_dropped() -> None:
    from lvkit.parser.layout import ClusterFieldGeom, ClusterGeom

    geom = ClusterGeom(
        width=100.0,
        height=100.0,
        fields=(
            ClusterFieldGeom("A", (0.0, 0.0, 40.0, 100.0), None),
            ClusterFieldGeom("B", (50.0, 0.0, 100.0, 100.0), None),
        ),
    )
    field_a = ParsedFPControl("1", "A", "stdNum", (0, 0, 100, 40))
    field_b = ParsedFPControl("2", "B", "stdNum", (0, 50, 100, 100), starts_hidden=True)
    cluster = ParsedFPControl(
        "3",
        "Group",
        "stdClust",
        (0, 0, 200, 200),
        children=[field_a, field_b],
        cluster_geom=geom,
    )
    panel = ParsedFrontPanel(controls=[cluster], panel_bounds=(0, 0, 300, 300))
    svg = render_front_panel_svg(panel)
    assert _hidden_groups(svg) == 1
    inside = svg[svg.index('<g class="lv-hidden">') :]
    inside = inside[: inside.index("</g>")]
    assert "<rect" in inside


def test_a_control_with_a_hidden_label_draws_it_faded() -> None:
    label = ParsedFPPart(16, "label", (-18, 0, -2, 60))
    ctrl = ParsedFPControl(
        "1",
        "Name",
        "stdNum",
        (50, 50, 70, 130),
        parts=[label],
        label_visible=False,
    )
    svg = render_front_panel_svg(
        ParsedFrontPanel(controls=[ctrl], panel_bounds=(0, 0, 300, 300))
    )
    assert _hidden_groups(svg) == 1
    group = svg[svg.index('<g class="lv-hidden">') :]
    assert ">Name<" in group[: group.index("</g>")]
    shown = ParsedFPControl(
        "1", "Name", "stdNum", (50, 50, 70, 130), parts=[label], label_visible=True
    )
    svg = render_front_panel_svg(
        ParsedFrontPanel(controls=[shown], panel_bounds=(0, 0, 300, 300))
    )
    assert _hidden_groups(svg) == 0
    assert ">Name<" in svg


def test_the_hidden_style_hides_and_the_toggle_class_shows_faded(
    tmp_path: Path,
) -> None:
    svg = render_front_panel_svg(_plain(tmp_path, _fpdco(5, "(0, 0, 10, 10)")))
    assert ".lv-hidden{display:none}" in svg
    assert ".lv-show-hidden .lv-hidden{display:inline;opacity:.35}" in svg


def _tab_panel() -> ParsedFrontPanel:
    """A tab control of three pages, the third shown, one object on each page."""
    row = ParsedFPPart(part_id=93, part_class="cosm", bounds=(-25, 0, 4, 120))
    pages = [
        ParsedFPTabPage(
            name,
            (5, 5, 95, 195),
            [ParsedFPControl(uid, name, "stdBool", (10, 10, 30, 50))],
        )
        for name, uid in (("One", "61"), ("Two", "62"), ("Three", "63"))
    ]
    tab = ParsedFPControl(
        uid="50",
        name="Tabs",
        control_type="tabControl",
        bounds=(100, 50, 200, 250),
        parts=[
            ParsedFPPart(part_id=28, part_class="multiCosm", bounds=(0, 0, 100, 200)),
            ParsedFPPart(
                part_id=8018,
                part_class="tabArray",
                bounds=(0, 0, 100, 200),
                parts=[row],
            ),
        ],
        tab_pages=pages,
        tab_selected=2,
    )
    return ParsedFrontPanel(
        controls=[tab],
        panel_bounds=(0, 0, 400, 400),
        layout=ParsedFPPane(bounds=(0, 0, 400, 400), origin=(0, 0), objects=[tab]),
    )


def test_every_tab_page_is_a_frame_group_with_its_objects() -> None:
    svg = render_front_panel_svg(_tab_panel())
    groups = re.findall(r'<g class="(lv-frame[^"]*)" data-path="([^"]*)">', svg)
    # the control's own group holds one group per page with that page's tab drawn
    # as the shown one; then one group per page holds the page's objects. Only
    # the page shown (2) is not hidden.
    assert groups == [
        ("lv-frame lv-frame-hidden", "50:0"),
        ("lv-frame lv-frame-hidden", "50:1"),
        ("lv-frame", "50:2"),
        ("lv-frame lv-frame-hidden", "50:0"),
        ("lv-frame lv-frame-hidden", "50:1"),
        ("lv-frame", "50:2"),
    ]
    carrier = re.search(r"<g [^>]*data-lv-frames[^>]*>", svg)
    assert carrier
    assert 'data-lv-struct="50"' in carrier.group(0)
    assert 'data-lv-frames="0;1;2"' in carrier.group(0)
    assert 'data-lv-default="2"' in carrier.group(0)
    clicks = re.findall(
        r'class="lv-clickable" data-lv-struct="50" data-lv-value="(\d)"', svg
    )
    assert clicks == ["0", "1", "2", "0", "1", "2"]


def test_a_page_s_objects_are_placed_with_its_page_in_their_path() -> None:
    boxes = build_boxes(_tab_panel())
    paths = {b.obj.uid: b.path for b in boxes if isinstance(b.obj, ParsedFPControl)}
    assert paths == {
        "50": (),
        "61": (("50", 0),),
        "62": (("50", 1),),
        "63": (("50", 2),),
    }


def test_the_frame_script_is_present_when_interactive_and_absent_when_not(
    tmp_path: Path,
) -> None:
    panel = _tab_panel()
    interactive = render_front_panel_svg(panel, title="Tabs")
    assert "<script>" in interactive
    assert 'id="lv-Tabs-' in interactive
    static = render_front_panel_svg(panel, title="Tabs", interactive=False)
    assert "<script" not in static
    assert 'data-lv-frames="0;1;2"' in static
    plain = render_front_panel_svg(_plain(tmp_path, _fpdco(5, "(0, 0, 10, 10)")))
    assert "<script" not in plain
