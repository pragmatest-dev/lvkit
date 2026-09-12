"""Compose a standalone diff SVG from a ChangeMap + two rendered VI SVGs.

A PURE builder (no VI load, no disk): given a change-map and two already-rendered
single-VI SVGs, it composes ONE self-contained SVG suitable for embedding inline
in a PR/MR comment — where an ``<img>``-loaded SVG renders (and SMIL/CSS animates)
but cannot run script or take pointer events. That inert-but-visual context is why
this is a separate builder from ``build_diff_viewer`` (the interactive HTML page).

Modes (``--svg-mode`` on the CLI, ``mode=`` here):
  overlay    one diagram (the AFTER side) with changed nodes highlighted and
             numbered; removed nodes drawn as ghosts. Most compact — the comment
             default, one full-size diagram at max signal density.
  split      before | after, side by side, each highlighted on its own side.
  crossfade  before and after stacked, SMIL-fading A<->B in place, each with its
             own highlights — the animated "cinemagraph".

Highlight rectangles come straight from ``ChangeMap`` bounds, which are already in
each rendered SVG's viewBox pixel space (see ``graph.diff.ElementChange.bounds``),
so there is no coordinate scraping. Caveat: a REMOVED node's bounds are BASE-side;
in ``overlay`` they are drawn over the AFTER diagram, which is only exact when the
two versions share the diagram origin (the usual case). ``split`` sidesteps this —
each side is drawn in its own space.
"""

from __future__ import annotations

import re

from ..graph.diff import ChangeMap

__all__ = ["build_diff_svg", "SVG_MODES"]

SVG_MODES = ("overlay", "split", "crossfade")

# Semantic diff colors (added / removed / modified), shared with the viewer's
# palette intent: green add, red remove, amber modify.
_COLOR = {
    "added": "#1a7f37",
    "removed": "#cf222e",
    "modified": "#c85a08",
}
_GAP = 32  # px gutter between the two panels in split/crossfade


def _dims(svg: str) -> tuple[float, float]:
    """(width, height) of a rendered SVG — from the ROOT ``<svg>`` tag's
    width/height attrs, else its viewBox. Only the root opening tag is scanned:
    a render SVG nests icon ``<svg viewBox="0 0 32 32">`` glyphs, and a document-
    wide search would wrongly pick one of those up.
    """
    root = svg[: svg.find(">") + 1]
    w = re.search(r'\bwidth="([\d.]+)', root)
    h = re.search(r'\bheight="([\d.]+)', root)
    if w and h:
        return float(w.group(1)), float(h.group(1))
    vb = re.search(r'\bviewBox="[\d.-]+ [\d.-]+ ([\d.]+) ([\d.]+)"', root)
    if vb:
        return float(vb.group(1)), float(vb.group(2))
    return 0.0, 0.0


def _as_inner(svg: str, x: float, y: float, w: float, h: float) -> str:
    """Reposition a full SVG document as a nested inner ``<svg>`` at (x, y), sized
    w×h. A nested ``<svg>`` establishes its own viewport, keeping the child's own
    viewBox/coordinates — no transform math. Explicit width/height are REQUIRED:
    a nested svg without them defaults to 100% of the parent (our render SVGs carry
    only a viewBox, no width/height), which would make both panels overflow.
    """
    return re.sub(
        r"<svg\b", f'<svg x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}"',
        svg, count=1,
    )


def _highlights(changes: list[dict], sides: dict[str, str]) -> str:
    """A ``<g>`` of highlight rects + numbered badges for the given changes.

    ``sides`` maps each change-kind-of-interest to the bounds field to read:
    ``{"added": "bounds", "modified": "bounds", "removed": "bounds"}`` for the
    after side; ``{"removed": "bounds", "modified": "bounds_before"}`` for before.
    Changes with no usable bounds are skipped (still listed in the comment text).
    """
    parts: list[str] = ['<g class="lv-diff-hl" fill="none">']
    for i, c in enumerate(changes, start=1):
        field = sides.get(c["change"])
        if field is None:
            continue
        b = c.get(field)
        if not b:
            continue
        x1, y1, x2, y2 = b
        color = _COLOR[c["change"]]
        pad = 3.0
        parts.append(
            f'<rect x="{x1 - pad:.1f}" y="{y1 - pad:.1f}" '
            f'width="{x2 - x1 + 2 * pad:.1f}" height="{y2 - y1 + 2 * pad:.1f}" '
            f'rx="3" stroke="{color}" stroke-width="2" '
            f'fill="{color}" fill-opacity="0.10"/>'
        )
        parts.append(
            f'<circle cx="{x1:.1f}" cy="{y1:.1f}" r="8" fill="{color}"/>'
            f'<text x="{x1:.1f}" y="{y1 + 3:.1f}" text-anchor="middle" '
            f'font-family="monospace" font-size="10" fill="#fff">{i}</text>'
        )
    parts.append("</g>")
    return "\n".join(parts)


def _inject(svg: str, group: str) -> str:
    """Insert a highlight ``<g>`` just before the SVG's final ``</svg>``."""
    cut = svg.rfind("</svg>")
    return svg[:cut] + group + svg[cut:] if cut != -1 else svg


_AFTER_SIDE = {"added": "bounds", "modified": "bounds", "removed": "bounds"}
_BEFORE_SIDE = {"removed": "bounds", "modified": "bounds_before"}


def build_diff_svg(
    change_map: ChangeMap,
    before_svg: str,
    after_svg: str,
    *,
    mode: str = "overlay",
) -> str:
    """Compose the standalone diff SVG for one VI pair in ``mode``.

    ``before_svg``/``after_svg`` are full rendered single-VI SVG documents (from
    ``render_vi(..., interactive=False)``). Returns one self-contained SVG string.
    """
    if mode not in SVG_MODES:
        raise ValueError(f"unknown svg mode {mode!r}; expected one of {SVG_MODES}")
    changes = list(change_map.to_dict()["changes"])

    if mode == "overlay":
        return _inject(after_svg, _highlights(changes, _AFTER_SIDE))

    wa, ha = _dims(before_svg)
    wb, hb = _dims(after_svg)

    if mode == "split":
        before = _inject(
            _as_inner(before_svg, 0, 0, wa, ha), _highlights(changes, _BEFORE_SIDE)
        )
        after = _inject(
            _as_inner(after_svg, wa + _GAP, 0, wb, hb),
            _highlights(changes, _AFTER_SIDE),
        )
        total_w, total_h = wa + _GAP + wb, max(ha, hb)
        divider = (
            f'<line x1="{wa + _GAP / 2:.1f}" y1="0" x2="{wa + _GAP / 2:.1f}" '
            f'y2="{total_h:.1f}" stroke="#c3c9d2" stroke-width="1"/>'
        )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w:.0f}" '
            f'height="{total_h:.0f}" viewBox="0 0 {total_w:.0f} {total_h:.0f}" '
            f'role="img" aria-label="VI diff (before | after)">'
            f"{before}{divider}{after}</svg>"
        )

    # crossfade — both stacked at the same origin, SMIL opacity ping-pong.
    total_w, total_h = max(wa, wb), max(ha, hb)
    before = _inject(
        _as_inner(before_svg, 0, 0, wa, ha), _highlights(changes, _BEFORE_SIDE)
    )
    after = _inject(
        _as_inner(after_svg, 0, 0, wb, hb), _highlights(changes, _AFTER_SIDE)
    )
    fade = (
        '<animate attributeName="opacity" values="{v}" dur="4s" '
        'repeatCount="indefinite" calcMode="spline" '
        'keyTimes="0;0.4;0.6;1" keySplines="0.4 0 0.2 1;0 0 1 1;0.4 0 0.2 1"/>'
    )
    before_g = f'<g opacity="1">{before}{fade.format(v="1;1;0;0")}</g>'
    after_g = f'<g opacity="0">{after}{fade.format(v="0;0;1;1")}</g>'
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w:.0f}" '
        f'height="{total_h:.0f}" viewBox="0 0 {total_w:.0f} {total_h:.0f}" '
        f'role="img" aria-label="VI diff (before/after crossfade)">'
        f"{before_g}{after_g}</svg>"
    )
