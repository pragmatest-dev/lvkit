"""``WhileLoopGlyph`` — the While-Loop's opaque rounded body + loop-back arrow."""

from __future__ import annotations

from ...backend import Backend
from ...style import Theme
from .base import THICK_FRAME_BORDER_W, Rect, StructureBodyGlyph

# A matching corner radius -- read from the reference.
WHILE_RADIUS = 5.75


class WhileLoopGlyph(StructureBodyGlyph):
    """A rounded-rectangle loop with an OPAQUE body and a THICK GREY border
    (vs the For loop's thin near-black stacked cards), plus the bottom-right
    loop-back arrowhead that marks it as a While loop."""

    border_width = THICK_FRAME_BORDER_W
    radius = WHILE_RADIUS

    def draw_body(self, backend: Backend, bounds: Rect, theme: Theme) -> None:
        x1, y1, x2, y2 = bounds
        backend.rect(
            x1, y1, x2, y2, rx=self.radius, fill=self.bg_color or theme.canvas,
            stroke=None,
        )

    def draw_outline(self, backend: Backend, bounds: Rect, theme: Theme) -> None:
        x1, y1, x2, y2 = bounds
        c = theme.while_border
        w = self.border_width
        backend.rect(
            x1, y1, x2, y2, rx=self.radius, fill="none", stroke=c, stroke_width=w
        )
        # The While-loop cue at the bottom-right: a 45-45-90 arrowhead with the
        # RIGHT ANGLE at the top, a 45 at the bottom-right corner and a 45 to its
        # left (hypotenuse bottom-right → up-left), sitting flush at the outer
        # corner (the backend insets the box rect, so the border's outer edge is
        # the bounds), plus a short GAP in the right border just above it, so it
        # reads as a loop-back. The arrow is unstroked, so it is NOT auto-inset.
        a = w * 1.75  # arrow leg, scaled with the border
        ax, ay = x2, y2
        backend.polygon([(ax, ay - a), (ax, ay), (ax - a, ay - a)], fill=c, stroke=None)
        gap = w * 0.5  # erase a short border segment above the arrow, back to the fill
        backend.rect(
            x2 - w, ay - a - gap, x2 + w, ay - a,
            fill=self.bg_color or theme.canvas, stroke=None,
        )


# The width of a Timed Loop's light-blue band outside its grey border.
TIMED_BAND_W = 4.0


class TimedLoopGlyph(WhileLoopGlyph):
    """A Timed Loop: the While Loop's thick grey border inside a light-blue band,
    with no loop-back arrow (NI's Timed Loop page image)."""

    def draw_outline(self, backend: Backend, bounds: Rect, theme: Theme) -> None:
        x1, y1, x2, y2 = bounds
        backend.rect(
            x1,
            y1,
            x2,
            y2,
            rx=self.radius,
            fill="none",
            stroke=theme.timed_band,
            stroke_width=TIMED_BAND_W * 2,
        )
        inset = TIMED_BAND_W
        backend.rect(
            x1 + inset,
            y1 + inset,
            x2 - inset,
            y2 - inset,
            rx=self.radius,
            fill="none",
            stroke=theme.while_border,
            stroke_width=self.border_width,
        )
