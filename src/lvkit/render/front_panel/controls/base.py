"""What every front-panel control glyph shares: reading a control's heap parts,
and the optional ``value_bounds`` hook a glyph uses when its drawn box is
smaller than its heap ``bounds``.
"""

from __future__ import annotations

from typing import Protocol

from ....parser.layout import Rect
from ....parser.models import ParsedFPControl, ParsedFPPart
from ...glyph import Glyph

# The frame every framed control (a cluster, an array) is drawn inside.
FRAME_PART_ID = 9

# The two parts that carry the text shown above a control: its label and its
# caption. A part of class ``label`` with any other id (a string's field, 11) is
# part of the control's value.
LABEL_PART_ID = 16
CAPTION_PART_ID = 82


class PartOwner(Protocol):
    """Anything that holds heap parts in its own coordinate space and has a box:
    a control, or a part with sub-parts of its own (an array's index display, an
    array's element). The part readers below take one, so a control's parts and
    a part's sub-parts are read by the same code."""

    @property
    def parts(self) -> list[ParsedFPPart]: ...

    @property
    def bounds(self) -> tuple[int, int, int, int]: ...


class ControlGlyph:
    """Base for a front-panel control glyph whose drawn box is not its whole
    heap ``bounds``. ``value_bounds`` maps the control's full heap box (what a
    top-level control is placed at) to the box the glyph actually draws into
    (what a cluster hands a nested field). The default is the whole box."""

    def value_bounds(self, bounds: Rect) -> Rect:
        return bounds


def value_bounds(glyph: Glyph, bounds: Rect) -> Rect:
    """``bounds`` narrowed to ``glyph``'s drawn box, when it declares one."""
    if isinstance(glyph, ControlGlyph):
        return glyph.value_bounds(bounds)
    return bounds


def control_value_bounds(ctrl: ParsedFPControl, glyph: Glyph, bounds: Rect) -> Rect:
    """The box ``glyph`` draws into for a top-level ``ctrl`` placed at the
    full heap box ``bounds``. A glyph that narrows itself does; every other
    glyph gets the control's value extent -- the union of its non-label parts --
    so it never paints over the label part inside its heap box."""
    if isinstance(glyph, ControlGlyph):
        return glyph.value_bounds(bounds)
    ex1, ey1, ex2, ey2 = value_extent(ctrl)
    return (bounds[0] + ex1, bounds[1] + ey1, bounds[0] + ex2, bounds[1] + ey2)


def frame_colors(ctrl: PartOwner) -> tuple[str | None, str | None]:
    """The control's frame (``partID`` 9) literal ``(fill, outline)`` colors;
    each is None when the heap records no literal color for it."""
    part = find_part(ctrl, FRAME_PART_ID)
    if part is None:
        return None, None
    return part.bg_color, part.fg_color


def stored_rect(bounds: tuple[float, float, float, float]) -> Rect:
    """A stored ``(top, left, bottom, right)`` as a ``Rect``, which is ``(x1, y1,
    x2, y2)`` = ``(left, top, right, bottom)``."""
    top, left, bottom, right = bounds
    return (float(left), float(top), float(right), float(bottom))


def part_rect_of(part: ParsedFPPart) -> Rect:
    """A heap part's rect (``ParsedFPPart.bounds`` is stored bounds)."""
    return stored_rect(part.bounds)


def find_part(ctrl: PartOwner, part_id: int) -> ParsedFPPart | None:
    return next((p for p in ctrl.parts if p.part_id == part_id), None)


def part_rect(ctrl: PartOwner, part_id: int) -> Rect | None:
    """The control-local rect of the ``partID`` part; ``None`` when this
    control's heap carries no such part."""
    part = find_part(ctrl, part_id)
    return part_rect_of(part) if part is not None else None


def part_hidden(ctrl: PartOwner, part_id: int) -> bool:
    """True when the ``partID`` part is flagged hidden, or absent."""
    part = find_part(ctrl, part_id)
    return True if part is None else part.hidden


def value_extent(ctrl: PartOwner) -> Rect:
    """The control-local box a cluster places this control into: the union of
    its non-label, non-hidden parts, clamped to the heap box --
    ``layout._const_value_box`` applied to the parsed parts. It excludes the
    caption strip (drawn separately) so a top-level control and a nested
    field share one box. Hidden parts (a slide's disabled digital display, a
    graph's disabled legend/cursor-palette/tree chrome) are real corpus data,
    not artwork -- they occupy no visible area and are routinely recorded at
    coordinates far outside the control's own box (negative, or past its far
    edge), which corrupts this union's min/max if they are not excluded --
    confirmed on real corpus controls where an excluded hidden part was
    exactly what was silently painting over the label above it."""
    top, left, bottom, right = ctrl.bounds
    width, height = float(right - left), float(bottom - top)
    rects = [
        part_rect_of(p)
        for p in ctrl.parts
        if p.part_id is not None
        and p.part_id not in (LABEL_PART_ID, CAPTION_PART_ID)
        and not p.hidden
    ]
    if not rects:
        return (0.0, 0.0, width, height)
    return (
        max(0.0, min(r[0] for r in rects)),
        max(0.0, min(r[1] for r in rects)),
        min(width, max(r[2] for r in rects)),
        min(height, max(r[3] for r in rects)),
    )


def local_part_rect(
    ctrl: PartOwner, part_id: int, origin: tuple[float, float]
) -> Rect | None:
    """The ``partID`` part's rect relative to the value box's ``origin``."""
    part = find_part(ctrl, part_id)
    if part is None:
        return None
    x1, y1, x2, y2 = part_rect_of(part)
    ox, oy = origin
    return (x1 - ox, y1 - oy, x2 - ox, y2 - oy)


def value_box_bounds(
    bounds: Rect, origin: tuple[float, float], size: tuple[float, float]
) -> Rect:
    """The value box inside ``bounds`` (a control's full heap box)."""
    x1, y1, _x2, _y2 = bounds
    ox, oy = origin
    w, h = size
    return (x1 + ox, y1 + oy, x1 + ox + w, y1 + oy + h)
