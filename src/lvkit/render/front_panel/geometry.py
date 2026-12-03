"""Front-panel placement: every object of the panel's tree at its box.

The parser reads every object of a pane in the pane's content frame
(``ParsedFrontPanel.layout``, ``ParsedFPPane.window_offset``); this module turns
that into the picture, whose coordinates are the content frame:

* a plain pane's objects sit at their content position, with no scroll shift;
  the saved window is the box ``(-origin, pane size)`` over the content, so a
  window that moves, resizes or scrolls moves only that box;
* a leaf pane of a splitter is placed at its offset down the splitter tree (a
  child's ``bounds`` is in its parent splitter's local space, the root's own
  top-left is its screen position), with its own scroll applied (the leaves tile
  one window) and its objects clipped to the pane; the window is the root's
  rect ``(0, 0, root width, root height)``;
* a grouper's children, and the objects of every page of a tab control, are
  stored relative to the container's top-left, except in a VI saved before
  LabVIEW 9.0, where they are in the space of the pane that holds the
  container;
* a pane's own colour fills the canvas when it is the panel's first pane, and
  its own rect when it is a pane of a splitter;
* every object list is stored front first, so it is placed last to first;
* an object whose hidden bit is set is placed like any other and marked hidden,
  as is everything inside a hidden grouper or tab control; a box inside a tab
  page carries the page in its ``path``.

A cluster's or array's INTERIOR (its fields / element) is placed by the resolved
glyph itself (``ClusterConstantGlyph`` and ``ArrayControlGlyph``, via
``controls.resolve_glyph``), which maps its own heap-local geometry onto the box
it is handed.
"""

from __future__ import annotations

from dataclasses import dataclass

from ...parser.layout import Rect
from ...parser.models import (
    ParsedFPControl,
    ParsedFPDecoration,
    ParsedFPGrouper,
    ParsedFPLabel,
    ParsedFPObject,
    ParsedFPPane,
    ParsedFPSplitter,
    ParsedFPSubPanel,
    ParsedFrontPanel,
)
from .controls.base import stored_rect
from .controls.subpanel import subpanel_extent
from .controls.tab import PagePath, tab_row_rect

# Thickness of the band drawn between the two panes of a splitter.
_BAR_WIDTH = 2.0

Offset = tuple[float, float]


@dataclass(frozen=True)
class FPWindowFrame:
    """The saved window's edge."""


@dataclass(frozen=True)
class FPSplitterBar:
    """The band between the two panes of a splitter."""


@dataclass(frozen=True)
class FPPaneBackground:
    """The fill of a pane of a splitter."""

    color: str


FPPlaced = (
    ParsedFPControl
    | ParsedFPLabel
    | ParsedFPDecoration
    | ParsedFPSubPanel
    | FPWindowFrame
    | FPSplitterBar
    | FPPaneBackground
)


@dataclass(frozen=True)
class FPBox:
    """One placed object: ``bounds`` is its rect in the picture's coordinates and
    ``clip`` the rect it is clipped to (None when unclipped). ``extent`` is the
    rect it paints in when that reaches outside ``bounds`` (a tab control's tab
    row), None otherwise. ``path`` is the tab pages the object is inside, as
    ``(tab control uid, page index)`` from the outermost; ``hidden`` marks an
    object that starts hidden (itself or through its container). A list of boxes
    is in drawing order, first drawn first."""

    obj: FPPlaced
    bounds: Rect  # (x1, y1, x2, y2)
    clip: Rect | None = None
    extent: Rect | None = None
    path: PagePath = ()
    hidden: bool = False


@dataclass(frozen=True)
class FPGrouperBox:
    """A grouper's own rect in the picture's coordinates and the tab pages it is
    inside (it has no box of its own: its objects are boxes)."""

    grouper: ParsedFPGrouper
    bounds: Rect
    path: PagePath = ()


def _shifted(bounds: tuple[int, int, int, int], shift: Offset) -> Rect:
    x1, y1, x2, y2 = stored_rect(bounds)
    return (x1 + shift[0], y1 + shift[1], x2 + shift[0], y2 + shift[1])


def _intersect(a: Rect, b: Rect) -> Rect | None:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    return (x1, y1, x2, y2) if x1 <= x2 and y1 <= y2 else None


def _tab_extent(ctrl: ParsedFPControl, rect: Rect) -> Rect | None:
    """The rect a tab control paints in: its box and its tab row, which can lie
    outside the box. None for any other control."""
    row = tab_row_rect(ctrl) if ctrl.control_type == "tabControl" else None
    if row is None:
        return None
    return (
        min(rect[0], rect[0] + row[0]),
        min(rect[1], rect[1] + row[1]),
        max(rect[2], rect[0] + row[2]),
        max(rect[3], rect[1] + row[3]),
    )


class _Placer:
    def __init__(self, container_local: bool) -> None:
        self._container_local = container_local
        self.boxes: list[FPBox] = []
        self.groupers: list[FPGrouperBox] = []

    def place_node(
        self, node: ParsedFPPane | ParsedFPSplitter, offset: Offset, clipped: bool
    ) -> None:
        """Place a pane or splitter whose local space starts at ``offset`` in the
        picture. ``clipped`` is True for a pane of a splitter, whose scroll is
        applied and whose objects are clipped to it."""
        if isinstance(node, ParsedFPSplitter):
            self._place_splitter(node, offset)
            return
        top, left, bottom, right = node.bounds
        pane_rect: Rect = (
            offset[0],
            offset[1],
            offset[0] + (right - left),
            offset[1] + (bottom - top),
        )
        if clipped and node.background is not None:
            self.boxes.append(FPBox(FPPaneBackground(node.background), pane_rect))
        shift = (
            (offset[0] + node.origin[0], offset[1] + node.origin[1])
            if clipped
            else offset
        )
        self._place_objects(node.objects, shift, pane_rect if clipped else None)

    def _place_splitter(self, node: ParsedFPSplitter, offset: Offset) -> None:
        for child in (node.first, node.second):
            child_top, child_left = child.bounds[0], child.bounds[1]
            self.place_node(
                child, (offset[0] + child_left, offset[1] + child_top), clipped=True
            )
        self._place_bar(node, offset)

    def _place_bar(self, node: ParsedFPSplitter, offset: Offset) -> None:
        first = _shifted(node.first.bounds, offset)
        second = _shifted(node.second.bounds, offset)
        if node.side_by_side:
            x = (first[2] + second[0]) / 2
            bar: Rect = (
                x - _BAR_WIDTH / 2,
                min(first[1], second[1]),
                x + _BAR_WIDTH / 2,
                max(first[3], second[3]),
            )
        else:
            y = (first[3] + second[1]) / 2
            bar = (
                min(first[0], second[0]),
                y - _BAR_WIDTH / 2,
                max(first[2], second[2]),
                y + _BAR_WIDTH / 2,
            )
        self.boxes.append(FPBox(FPSplitterBar(), bar))

    def _place_objects(
        self,
        objects: list[ParsedFPObject],
        shift: Offset,
        clip: Rect | None,
        path: PagePath = (),
        hidden: bool = False,
    ) -> None:
        """``shift`` turns the objects' content positions into picture positions;
        ``path`` is the tab pages they are inside and ``hidden`` whether their
        container starts hidden."""
        for obj in reversed(objects):
            rect = _shifted(obj.bounds, shift)
            hide = hidden or obj.starts_hidden
            if isinstance(obj, ParsedFPGrouper):
                self.groupers.append(FPGrouperBox(obj, rect, path))
                self._place_objects(
                    obj.objects, self._inner_shift(rect, shift), clip, path, hide
                )
                continue
            if isinstance(obj, ParsedFPControl):
                extent = _tab_extent(obj, rect)
                self.boxes.append(FPBox(obj, rect, clip, extent, path, hide))
                for index, page in enumerate(obj.tab_pages):
                    self._place_objects(
                        page.objects,
                        self._inner_shift(rect, shift),
                        clip,
                        (*path, (obj.uid, index)),
                        hide,
                    )
            elif isinstance(obj, ParsedFPSubPanel):
                extent = subpanel_extent(obj, rect)
                self.boxes.append(FPBox(obj, rect, clip, extent, path, hide))
            else:
                self.boxes.append(FPBox(obj, rect, clip, None, path, hide))

    def _inner_shift(self, container: Rect, outer: Offset) -> Offset:
        if self._container_local:
            return (container[0], container[1])
        return outer


def panel_background(front_panel: ParsedFrontPanel) -> str | None:
    """The colour of the panel's first pane (the top-left leaf of its splitters),
    None when it records none."""
    node = front_panel.layout
    while isinstance(node, ParsedFPSplitter):
        node = node.first
    return node.background if node is not None else None


def _window(front_panel: ParsedFrontPanel) -> Rect | None:
    """The saved window's box in the picture: the pane's size at ``-origin`` over
    the content of a plain pane, the root's rect when the panel is split."""
    layout = front_panel.layout
    if layout is None:
        return None
    top, left, bottom, right = layout.bounds
    if right <= left or bottom <= top:
        return None
    width, height = float(right - left), float(bottom - top)
    if isinstance(layout, ParsedFPSplitter):
        return (0.0, 0.0, width, height)
    x, y = 0.0 - layout.origin[0], 0.0 - layout.origin[1]
    return (x, y, x + width, y + height)


@dataclass(frozen=True)
class Placement:
    """One placement pass over a panel: every object's box in drawing order (no
    window frame), the groupers (outer first) and the saved window's box (None
    when the panel has none)."""

    boxes: list[FPBox]
    groupers: list[FPGrouperBox]
    window: Rect | None


def place_panel(front_panel: ParsedFrontPanel) -> Placement:
    """Place ``front_panel`` once. A panel with no object tree draws its controls
    at their stored bounds."""
    layout = front_panel.layout
    if layout is None:
        return Placement(
            [
                FPBox(
                    ctrl,
                    stored_rect(ctrl.bounds),
                    hidden=ctrl.starts_hidden,
                )
                for ctrl in front_panel.controls
            ],
            [],
            None,
        )
    placer = _Placer(front_panel.children_in_container_space)
    placer.place_node(layout, (0.0, 0.0), clipped=False)
    return Placement(placer.boxes, placer.groupers, _window(front_panel))


def build_boxes(
    front_panel: ParsedFrontPanel, window_frame: bool = True
) -> list[FPBox]:
    """Every object of ``front_panel`` at its box in the picture's coordinates, in
    drawing order, ending with the saved window's frame when ``window_frame``."""
    placement = place_panel(front_panel)
    boxes = list(placement.boxes)
    if window_frame and placement.window is not None:
        boxes.append(FPBox(FPWindowFrame(), placement.window))
    return boxes


def build_groupers(front_panel: ParsedFrontPanel) -> list[FPGrouperBox]:
    """Every grouper of ``front_panel`` at its rect in the picture (the
    placement :func:`build_boxes` uses), outer groupers first."""
    return place_panel(front_panel).groupers


def _extent(boxes: list[FPBox]) -> Rect | None:
    """The bounding box over ``boxes`` (each cut to its clip), None for none."""
    rects = [
        (
            (box.extent or box.bounds)
            if box.clip is None
            else _intersect(box.extent or box.bounds, box.clip)
        )
        for box in boxes
    ]
    placed = [r for r in rects if r is not None]
    if not placed:
        return None
    xs = [x for r in placed for x in (r[0], r[2])]
    ys = [y for r in placed for y in (r[1], r[3])]
    return (min(xs), min(ys), max(xs), max(ys))


def content_bounds(boxes: list[FPBox], pad: float = 12.0) -> Rect:
    """The bounding box over every object the panel shows (cut to its clip) and the
    window frame, padded -- the SVG viewBox. Hidden objects are not in it (see
    :func:`extent_bounds`). NOT ``ParsedFrontPanel.panel_bounds`` (zero-sized in 4.3% of
    7,239 distinct panels, and smaller than the controls' extent when the panel is
    scrolled)."""
    shown = _extent([box for box in boxes if not box.hidden])
    if shown is None:
        return (0.0, 0.0, 100.0, 100.0)
    return (shown[0] - pad, shown[1] - pad, shown[2] + pad, shown[3] + pad)


def extent_bounds(boxes: list[FPBox], pad: float = 12.0) -> Rect | None:
    """The bounding box over every object, hidden ones included (cut to its clip),
    padded; None for a panel with no object."""
    every = _extent(boxes)
    if every is None:
        return None
    return (every[0] - pad, every[1] - pad, every[2] + pad, every[3] + pad)


def window_rect(boxes: list[FPBox]) -> Rect | None:
    """The saved window's frame box, None when the panel draws none."""
    return next(
        (box.bounds for box in boxes if isinstance(box.obj, FPWindowFrame)), None
    )
