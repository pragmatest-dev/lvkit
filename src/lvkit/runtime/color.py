"""NI vi.lib Color to RGB VI, as NI's public page describes it
(labview-api-ref, ``vi-lib/utility/colorconv-llb/color-to-rgb-vi.html``)."""

from __future__ import annotations

from typing import NamedTuple


class ResolvedColor(NamedTuple):
    """What Color to RGB returns."""

    resolved_color: int
    r: int
    g: int
    b: int


def color_to_rgb(color: int) -> ResolvedColor:
    """The red, green and blue components (0 to 255) of an RGB ``color``
    (``0x00RRGGBB``), and the color itself. A symbolic or system color (any
    value above ``0x00FFFFFF``) names a color the operating system resolves, so
    it has no components here."""
    value = int(color)
    if not 0 <= value <= 0xFFFFFF:
        raise ValueError(
            f"color 0x{value:08X} is a symbolic or system color; only RGB colors "
            "(0x00RRGGBB) resolve to components"
        )
    return ResolvedColor(value, (value >> 16) & 0xFF, (value >> 8) & 0xFF, value & 0xFF)
