"""A front-panel Variant control, drawn from its own heap parts.

The frame (``partID`` 9) and the display area inside it (``partID`` 11) are each
drawn as a rect in the fill and edge colors the heap stores for them. A Variant
whose heap has neither part is the plain box of ``leaf.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

from ....parser.layout import Rect
from ....parser.models import ParsedFPControl
from ...backend import Backend
from ...glyphs.nodes.local_rect import scale_local
from ...style import Theme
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
    ``value_origin``, size ``native_size``). A color the heap does not store is
    None and is drawn in the theme's value fill and border."""

    value_origin: tuple[float, float]
    native_size: tuple[float, float]
    frame_local: Rect | None = None
    area_local: Rect | None = None
    frame_fill: str | None = None
    frame_edge: str | None = None
    area_fill: str | None = None
    area_edge: str | None = None

    def value_bounds(self, bounds: Rect) -> Rect:
        return value_box_bounds(bounds, self.value_origin, self.native_size)

    def draw(self, backend: Backend, bounds: Rect, theme: Theme) -> None:
        for local, fill, edge in (
            (self.frame_local, self.frame_fill, self.frame_edge),
            (self.area_local, self.area_fill, self.area_edge),
        ):
            rect = scale_local(local, self.native_size, bounds)
            if rect is not None:
                backend.rect(
                    *rect,
                    fill=fill or theme.fp_value_fill,
                    stroke=edge or theme.struct_border,
                    stroke_width=1.0,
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
        frame_fill=frame_part.bg_color if frame_part is not None else None,
        frame_edge=frame_part.fg_color if frame_part is not None else None,
        area_fill=area_part.bg_color if area_part is not None else None,
        area_edge=area_part.fg_color if area_part is not None else None,
    )
