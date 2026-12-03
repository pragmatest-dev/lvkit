"""Front-panel placement: every object of the panel's tree at its box in the
saved window's coordinates.

The parser keeps every position as stored (``ParsedFrontPanel.layout``); this
module is the one place that turns them into window positions:

* a plain pane's object sits at its stored position shifted by the pane's scroll
  ``origin``; the saved window is the rect ``(0, 0, pane width, pane height)``
  (the pane's own top-left is the window's place on the screen, not part of the
  mapping);
* the root splitter's top-left is its screen position too, so its local space
  starts at ``(0, 0)``; each child's ``bounds`` is in its parent splitter's local
  space, and a leaf pane's objects are clipped to the pane;
* a grouper's children, and the objects of every page of a tab control, are
  stored relative to the container's top-left, except in a VI saved before
  LabVIEW 9.0, where they are stored in the space of the pane that holds the
  container;
* a pane's own colour fills the canvas when it is the panel's first pane, and
  its own rect when it is a pane of a splitter;
* the root's own top-left is added to the position of every object that is not a
  control (free labels, decorations, groupers, Subpanels), whose stored positions
  are that far off the window's (a grouper's children relative to it follow it);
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
    """One placed object: ``bounds`` is its rect in window coordinates and
    ``clip`` the rect it is clipped to (None when unclipped). ``extent`` is the
    rect it paints in when that reaches outside ``bounds`` (a tab control's tab
    row), None otherwise. ``path`` is the tab pages the object is inside, as
    ``(tab control uid, page index)`` from the outermost; ``hidden`` marks an
    object that starts hidden (itself or through its container). ``local`` is the
    object's rect in the space of the holder it is stored in (the pane, or the
    group or tab control when its children are stored relative to it), as stored
    but with the root's top-left added for an object that is not a control: the
    place the window's position and the pane's scroll do not move. A list of boxes
    is in drawing order, first drawn first."""

    obj: FPPlaced
    bounds: Rect  # (x1, y1, x2, y2)
    clip: Rect | None = None
    extent: Rect | None = None
    path: PagePath = ()
    hidden: bool = False
    local: Rect | None = None


@dataclass(frozen=True)
class FPGrouperBox:
    """A grouper's own rect in window coordinates and the tab pages it is inside
    (it has no box of its own: its objects are boxes); ``local`` as in
    :class:`FPBox`."""

    grouper: ParsedFPGrouper
    bounds: Rect
    path: PagePath = ()
    local: Rect | None = None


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
    def __init__(self, container_local: bool, root_offset: Offset = (0.0, 0.0)) -> None:
        self._container_local = container_local
        self._root_offset = root_offset
        self.boxes: list[FPBox] = []
        self.groupers: list[FPGrouperBox] = []
        self.panes: list[tuple[ParsedFPPane, Rect]] = []

    def place_node(
        self, node: ParsedFPPane | ParsedFPSplitter, offset: Offset, clipped: bool
    ) -> None:
        """Place a pane or splitter whose local space starts at ``offset`` in
        window coordinates. ``clipped`` is True for a pane of a splitter."""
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
        self.panes.append((node, pane_rect))
        shift = (offset[0] + node.origin[0], offset[1] + node.origin[1])
        self._place_objects(
            node.objects, shift, pane_rect if clipped else None, extra=self._root_offset
        )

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
        extra: Offset = (0.0, 0.0),
    ) -> None:
        """``shift`` turns the objects' stored positions into window positions;
        ``extra`` is added to it for every object that is not a control (the
        root's top-left, see :func:`_root_offset`); ``path`` is the tab pages they
        are inside and ``hidden`` whether their container starts hidden."""
        for obj in reversed(objects):
            is_control = isinstance(obj, ParsedFPControl)
            rect = _shifted(
                obj.bounds,
                shift if is_control else (shift[0] + extra[0], shift[1] + extra[1]),
            )
            hide = hidden or obj.starts_hidden
            local = _shifted(obj.bounds, (0.0, 0.0) if is_control else extra)
            if isinstance(obj, ParsedFPGrouper):
                self.groupers.append(FPGrouperBox(obj, rect, path, local))
                self._place_objects(
                    obj.objects,
                    self._inner_shift(rect, shift),
                    clip,
                    path,
                    hide,
                    self._inner_extra(extra),
                )
                continue
            if isinstance(obj, ParsedFPControl):
                extent = _tab_extent(obj, rect)
                self.boxes.append(FPBox(obj, rect, clip, extent, path, hide, local))
                for index, page in enumerate(obj.tab_pages):
                    self._place_objects(
                        page.objects,
                        self._inner_shift(rect, shift),
                        clip,
                        (*path, (obj.uid, index)),
                        hide,
                        self._inner_extra(extra),
                    )
            elif isinstance(obj, ParsedFPSubPanel):
                extent = subpanel_extent(obj, rect)
                self.boxes.append(FPBox(obj, rect, clip, extent, path, hide, local))
            else:
                self.boxes.append(FPBox(obj, rect, clip, None, path, hide, local))

    def _inner_extra(self, outer: Offset) -> Offset:
        """The ``extra`` of a container's children: none when they are stored
        relative to the container (which carries it), else the pane's."""
        return (0.0, 0.0) if self._container_local else outer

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
    layout = front_panel.layout
    if layout is None:
        return None
    top, left, bottom, right = layout.bounds
    if right <= left or bottom <= top:
        return None
    return (0.0, 0.0, float(right - left), float(bottom - top))


def _root_offset(layout: ParsedFPPane | ParsedFPSplitter) -> Offset:
    """The root's top-left in its own bounds. A pane's free labels, decorations,
    groups and Subpanels (every object that is not a control) are stored that far
    off the position the window shows them at, and its controls are not."""
    top, left = layout.bounds[0], layout.bounds[1]
    return (float(left), float(top))


def _placer(
    front_panel: ParsedFrontPanel, layout: ParsedFPPane | ParsedFPSplitter
) -> _Placer:
    placer = _Placer(front_panel.children_in_container_space, _root_offset(layout))
    placer.place_node(layout, (0.0, 0.0), clipped=False)
    return placer


def build_boxes(
    front_panel: ParsedFrontPanel, window_frame: bool = True
) -> list[FPBox]:
    """Every object of ``front_panel`` at its box in window coordinates, in
    drawing order, ending with the saved window's frame when ``window_frame``. A
    panel with no object tree draws its controls at their stored bounds."""
    layout = front_panel.layout
    if layout is None:
        return [
            FPBox(
                ctrl,
                stored_rect(ctrl.bounds),
                hidden=ctrl.starts_hidden,
                local=stored_rect(ctrl.bounds),
            )
            for ctrl in front_panel.controls
        ]
    placer = _placer(front_panel, layout)
    boxes = placer.boxes
    window = _window(front_panel) if window_frame else None
    if window is not None:
        boxes.append(FPBox(FPWindowFrame(), window))
    return boxes


def build_groupers(front_panel: ParsedFrontPanel) -> list[FPGrouperBox]:
    """Every grouper of ``front_panel`` at its rect in window coordinates (the
    placement :func:`build_boxes` uses), outer groupers first."""
    layout = front_panel.layout
    if layout is None:
        return []
    return _placer(front_panel, layout).groupers


def build_panes(front_panel: ParsedFrontPanel) -> list[tuple[ParsedFPPane, Rect]]:
    """Every leaf pane of ``front_panel`` with its rect in window coordinates, in
    the tree's order (first side first)."""
    layout = front_panel.layout
    if layout is None:
        return []
    return _placer(front_panel, layout).panes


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
    :func:`extent_bounds`). NOT ``ParsedFrontPanel.panel_bounds`` (zero-sized in 7%
    of files, and smaller than the controls' extent when the panel is scrolled)."""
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
