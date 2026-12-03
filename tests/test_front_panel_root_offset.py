"""The root's top-left shifts the stored position of every object that is not a
control (free labels, decorations, groups); controls are stored as they are
(``render/front_panel/geometry.py``). A tiny panel per case."""

from __future__ import annotations

from lvkit.parser.models import (
    ParsedFPControl,
    ParsedFPDecoration,
    ParsedFPGrouper,
    ParsedFPPane,
    ParsedFrontPanel,
)
from lvkit.render.front_panel.geometry import build_boxes, build_groupers


def _panel(top: int, left: int, objects: list, origin=(0, 0)) -> ParsedFrontPanel:
    return ParsedFrontPanel(
        controls=[o for o in objects if isinstance(o, ParsedFPControl)],
        panel_bounds=(top, left, top + 100, left + 200),
        layout=ParsedFPPane(
            bounds=(top, left, top + 100, left + 200), origin=origin, objects=objects
        ),
    )


def _ctrl() -> ParsedFPControl:
    return ParsedFPControl(
        uid="5", name="x", control_type="stdNum", bounds=(37, 99, 60, 190)
    )


def _deco(bounds=(-48, 121, -11, 124)) -> ParsedFPDecoration:
    return ParsedFPDecoration(
        uid="7", bounds=bounds, image_res_id=-503, fg_color=None, bg_color=None
    )


def _placed(panel: ParsedFrontPanel) -> dict[str, tuple[float, ...]]:
    return {
        str(getattr(box.obj, "uid", "")): box.bounds
        for box in build_boxes(panel, window_frame=False)
    }


def test_a_decoration_is_shifted_by_the_roots_top_left_and_a_control_is_not() -> None:
    placed = _placed(_panel(48, 0, [_deco(), _ctrl()]))
    assert placed["7"] == (121.0, 0.0, 124.0, 37.0)
    assert placed["5"] == (99.0, 37.0, 190.0, 60.0)


def test_a_root_at_the_origin_shifts_nothing() -> None:
    placed = _placed(_panel(0, 0, [_deco((0, 121, 37, 124)), _ctrl()]))
    assert placed["7"] == (121.0, 0.0, 124.0, 37.0)


def test_the_left_is_added_too_and_the_pane_scroll_after_it() -> None:
    placed = _placed(_panel(10, 20, [_deco((0, 0, 5, 5))], origin=(3, 4)))
    assert placed["7"] == (23.0, 14.0, 28.0, 19.0)


def test_a_groups_children_stored_relative_to_it_follow_it() -> None:
    inner = _ctrl()
    group = ParsedFPGrouper("20", (-48, 100, 0, 200), [inner])
    panel = _panel(48, 0, [group])
    panel.lv_version = "9.0.0"
    assert build_groupers(panel)[0].bounds == (100.0, 0.0, 200.0, 48.0)
    assert _placed(panel)["5"] == (199.0, 37.0, 290.0, 60.0)
