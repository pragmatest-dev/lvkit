"""A front-panel Variant control, drawn from its own heap parts.

The frame (``partID`` 9) is a bevel around the display area inside it
(``partID`` 11) (``modern.draw_inset_bevel``), the area filled with its stored
background, so the edge shows on any fill. A Variant whose heap has neither part
is the plain box of ``leaf.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

from ....parser.layout import Rect
from ....parser.models import ParsedFPControl
from ...backend import Backend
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

_AREA_PART_ID = 11


@dataclass(frozen=True)
class VariantControlGlyph(ControlGlyph):
    """The ``*_local`` rects are relative to the value box (origin
    ``value_origin``, size ``native_size``). ``fill`` is the area's stored
    color; None (not stored) is drawn in the theme's value fill."""

    value_origin: tuple[float, float]
    native_size: tuple[float, float]
    frame_local: Rect | None = None
    area_local: Rect | None = None
    fill: str | None = None

    def value_bounds(self, bounds: Rect) -> Rect:
        return value_box_bounds(bounds, self.value_origin, self.native_size)

    def draw(self, backend: Backend, bounds: Rect, theme: Theme) -> None:
        frame = scale_local(self.frame_local, self.native_size, bounds)
        area = scale_local(self.area_local, self.native_size, bounds)
        fill = self.fill or theme.fp_value_fill
        if frame is not None and area is not None:
            modern.draw_inset_bevel(backend, frame, area, fill)
        else:
            only = frame or area
            if only is not None:
                backend.rect(
                    *only, fill=fill, stroke=theme.struct_border, stroke_width=1.0
                )


def variant_control(ctrl: ParsedFPControl) -> VariantControlGlyph | None:
    """``ctrl``'s Variant glyph, laid out from its frame and display-area parts;
    None when it has neither."""
    frame_part = find_part(ctrl, FRAME_PART_ID)
    area_part = find_part(ctrl, _AREA_PART_ID)
    if frame_part is None and area_part is None:
        return None
    x1, y1, x2, y2 = value_extent(ctrl)
    origin = (x1, y1)
    return VariantControlGlyph(
        value_origin=origin,
        native_size=(x2 - x1, y2 - y1),
        frame_local=local_part_rect(ctrl, FRAME_PART_ID, origin),
        area_local=local_part_rect(ctrl, _AREA_PART_ID, origin),
        fill=modern.inset_fill(area_part, frame_part, ""),
    )
