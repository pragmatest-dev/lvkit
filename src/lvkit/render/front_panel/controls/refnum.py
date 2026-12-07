"""A front-panel refnum control (a User Event, a Queue, ...) drawn from its own heap
parts: its frame (``partID`` 9) is a bevel around the viewport (``partID`` 28)
(``modern.draw_inset_bevel``), the kind icon is drawn at the rect of its icon part
(``partID`` 1) at the part's own size, and the registered data's cluster, when the
heap holds one, is drawn inside the viewport. A refnum whose heap has no frame, no
viewport or a hidden one is the plain ``RefnumGlyph`` of ``leaf.py``."""

from __future__ import annotations

from dataclasses import dataclass

from ....parser.layout import Rect
from ....parser.models import ParsedFPControl
from ...backend import Backend
from ...glyph import Glyph, RefnumGlyph
from ...glyphs.nodes.local_rect import scale_local
from ...style import Theme
from . import modern
from .base import (
    FRAME_PART_ID,
    ControlGlyph,
    find_part,
    local_part_rect,
    value_box_bounds,
    value_extent,
)
from .cluster import VIEWPORT_PART_ID

_ICON_PART_ID = 1


@dataclass(frozen=True)
class RefnumControlGlyph(ControlGlyph):
    """The ``*_local`` rects are relative to the value box (origin
    ``value_origin``, size ``native_size``). ``payload`` is the registered data's
    cluster, drawn to fit ``viewport_local``; None when the heap holds none."""

    value_origin: tuple[float, float]
    native_size: tuple[float, float]
    frame_local: Rect
    viewport_local: Rect
    icon_local: Rect | None
    icon: RefnumGlyph
    fill: str
    payload: Glyph | None = None

    def value_bounds(self, bounds: Rect) -> Rect:
        return value_box_bounds(bounds, self.value_origin, self.native_size)

    def draw(self, backend: Backend, bounds: Rect, theme: Theme) -> None:
        frame = scale_local(self.frame_local, self.native_size, bounds)
        viewport = scale_local(self.viewport_local, self.native_size, bounds)
        if frame is not None and viewport is not None:
            modern.draw_inset_bevel(backend, frame, viewport, self.fill)
            if self.payload is not None:
                self.payload.draw(backend, viewport, theme)
        icon = scale_local(self.icon_local, self.native_size, bounds)
        if icon is not None:
            self.icon.draw(backend, icon, theme)


def refnum_control(
    ctrl: ParsedFPControl, payload: Glyph | None, theme: Theme
) -> RefnumControlGlyph | None:
    """``ctrl``'s refnum glyph, laid out from its frame, viewport and icon parts;
    None when it has no shown frame or no shown viewport."""
    frame_part = find_part(ctrl, FRAME_PART_ID)
    viewport_part = find_part(ctrl, VIEWPORT_PART_ID)
    if (
        frame_part is None
        or viewport_part is None
        or frame_part.hidden
        or viewport_part.hidden
    ):
        return None
    x1, y1, x2, y2 = value_extent(ctrl)
    origin = (x1, y1)
    frame = local_part_rect(ctrl, FRAME_PART_ID, origin)
    viewport = local_part_rect(ctrl, VIEWPORT_PART_ID, origin)
    if frame is None or viewport is None:
        return None
    icon_part = find_part(ctrl, _ICON_PART_ID)
    kind = ctrl.lv_type.ref_type if ctrl.lv_type is not None else None
    return RefnumControlGlyph(
        value_origin=origin,
        native_size=(x2 - x1, y2 - y1),
        frame_local=frame,
        viewport_local=viewport,
        icon_local=(
            local_part_rect(ctrl, _ICON_PART_ID, origin)
            if icon_part is not None and not icon_part.hidden
            else None
        ),
        icon=RefnumGlyph(kind, theme.struct_border),
        fill=modern.inset_fill(viewport_part, frame_part, theme.fp_panel),
        payload=payload,
    )
