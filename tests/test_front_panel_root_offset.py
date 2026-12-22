"""A pane's objects are read in one frame, the pane's content frame: a control is
stored in it, and a free label, decoration, grouper or Subpanel is stored in it
minus the pane's top-left, which the parser adds (``parser/fp_structure.py``). The
picture is drawn in that frame and the saved window is a box over it
(``render/front_panel/geometry.py``). A tiny heap per case."""

from __future__ import annotations

from pathlib import Path

from lvkit.diff.panel import diff_panels
from lvkit.parser.fp_structure import read_panel_layout
from lvkit.parser.models import (
    ParsedFPControl,
    ParsedFPDecoration,
    ParsedFPGrouper,
    ParsedFPPane,
    ParsedFPSplitter,
    ParsedFrontPanel,
)
from lvkit.parser.xml_trees import parsed_xml
from lvkit.render.front_panel.geometry import build_boxes, window_rect

from .test_fp_structure import _cosm, _fpdco, _grouper, _pane, _panel, _splitter

_CTRL = _fpdco(5, "(37, 99, 60, 190)", "stdNum")


def _plain(
    tmp_path: Path, top: int, left: int, *objects: str, origin: str = ""
) -> ParsedFrontPanel:
    bounds = f"({top}, {left}, {top + 100}, {left + 200})"
    return _panel(tmp_path, _pane("paneHierarchy", bounds, *objects, origin=origin))


def _placed(panel: ParsedFrontPanel) -> dict[str, tuple[float, ...]]:
    return {
        str(getattr(box.obj, "uid", "")): box.bounds
        for box in build_boxes(panel, window_frame=False)
    }


def _pane_of(panel: ParsedFrontPanel) -> ParsedFPPane:
    assert isinstance(panel.layout, ParsedFPPane)
    return panel.layout


def test_a_non_control_is_read_in_the_content_frame_and_a_control_as_stored(
    tmp_path: Path,
) -> None:
    panel = _plain(tmp_path, 48, 0, _cosm(7, "(-48, 121, -11, 124)", -503), _CTRL)
    pane = _pane_of(panel)
    assert pane.window_offset == (0, 48)
    deco, ctrl = pane.objects
    assert isinstance(deco, ParsedFPDecoration)
    assert deco.bounds == (0, 121, 37, 124)
    assert isinstance(ctrl, ParsedFPControl)
    assert ctrl.bounds == (37, 99, 60, 190)


def test_the_left_is_added_too_and_the_scroll_moves_only_the_window_box(
    tmp_path: Path,
) -> None:
    panel = _plain(tmp_path, 10, 20, _cosm(7, "(-10, -20, -5, -15)"), origin="(3, 4)")
    assert _pane_of(panel).window_offset == (20, 10)
    assert _placed(panel)["7"] == (0.0, 0.0, 5.0, 5.0)
    assert window_rect(build_boxes(panel)) == (-3.0, -4.0, 197.0, 96.0)


def test_a_save_that_only_moved_the_window_is_the_same_picture_and_no_change(
    tmp_path: Path,
) -> None:
    """The JKI save: the root's top 0 -> 46 and every non-control -46."""
    before = _plain(tmp_path, 0, 0, _cosm(7, "(10, 20, 60, 24)", -503), _CTRL)
    after = _plain(tmp_path, 46, 0, _cosm(7, "(-36, 20, 14, 24)", -503), _CTRL)
    assert _placed(before) == _placed(after)
    assert diff_panels(before, after).remaining() == []


def test_a_save_that_only_scrolled_moves_only_the_window_box(tmp_path: Path) -> None:
    before = _plain(tmp_path, 0, 0, _cosm(7, "(10, 20, 60, 24)"), _CTRL)
    after = _plain(
        tmp_path, 0, 0, _cosm(7, "(10, 20, 60, 24)"), _CTRL, origin="(14, 30)"
    )
    assert _placed(before) == _placed(after)
    assert window_rect(build_boxes(before)) == (0.0, 0.0, 200.0, 100.0)
    assert window_rect(build_boxes(after)) == (-14.0, -30.0, 186.0, 70.0)
    assert diff_panels(before, after).remaining() == []


def test_a_groups_children_stored_relative_to_it_follow_it(tmp_path: Path) -> None:
    group = _grouper(20, "(-48, 100, 0, 200)", _fpdco(5, "(37, 99, 60, 190)", "stdNum"))
    panel = _plain(tmp_path, 48, 0, group)
    panel.lv_version = "9.0.0"
    (grouper,) = _pane_of(panel).objects
    assert isinstance(grouper, ParsedFPGrouper)
    assert grouper.bounds == (0, 100, 48, 200)
    assert _placed(panel)["5"] == (199.0, 37.0, 290.0, 60.0)


def test_a_splitter_leaf_adds_its_offset_down_the_tree(tmp_path: Path) -> None:
    """Like JKI leaf 11: root top 48, the second leaf 300 right of the first."""
    first = _pane("topOrLeft", "(0, 0, 200, 300)", _cosm(1, "(-48, 5, -40, 9)"))
    second = _pane(
        "botOrRight",
        "(0, 300, 200, 700)",
        _cosm(2, "(-48, 5, -40, 9)"),
        _fpdco(3, "(10, 10, 30, 50)", "stdNum"),
    )
    panel = _panel(
        tmp_path,
        _splitter("paneHierarchy", "(48, 0, 248, 700)", "3EF5C28F", first, second),
    )
    split = panel.layout
    assert isinstance(split, ParsedFPSplitter)
    assert isinstance(split.first, ParsedFPPane)
    assert isinstance(split.second, ParsedFPPane)
    assert split.first.window_offset == (0, 48)
    assert split.second.window_offset == (300, 48)
    assert split.first.objects[0].bounds == (0, 5, 8, 9)
    assert split.second.objects[0].bounds == (0, 305, 8, 309)
    assert split.second.objects[1].bounds == (10, 10, 30, 50)
    assert window_rect(build_boxes(panel)) == (0.0, 0.0, 700.0, 200.0)


def test_before_labview_8_6_a_groups_non_control_children_are_in_the_pane_frame(
    tmp_path: Path,
) -> None:
    """A child of a grouper in a VI saved before 8.6 is stored in the pane's
    space, so a decoration there is shifted by the pane's top-left like a free one
    and a control is not."""
    group = _grouper(
        20,
        "(-48, 100, 0, 200)",
        _cosm(7, "(-48, 5, -40, 9)"),
        _fpdco(5, "(37, 99, 60, 190)", "stdNum"),
    )
    _panel(tmp_path, _pane("paneHierarchy", "(48, 0, 148, 200)", group))
    layout, _ = read_panel_layout(
        parsed_xml(tmp_path / "vi_FPHb.xml"), {}, container_local=False
    )
    assert isinstance(layout, ParsedFPPane)
    (grouper,) = layout.objects
    assert isinstance(grouper, ParsedFPGrouper)
    assert grouper.bounds == (0, 100, 48, 200)
    (deco,) = grouper.objects
    assert deco.bounds == (0, 5, 8, 9)
