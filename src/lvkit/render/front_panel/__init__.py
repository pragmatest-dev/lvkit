"""Faithful front-panel rendering: a new VIEW of the graph (per
``ARCHITECTURE.md``'s invariant — every view is a projection of the SAME
graph), a peer of the existing block-diagram renderer (``render/scene.py`` /
``render/__init__.py``), not a branch inside it.

Entry points: ``render_vi_front_panel(graph, vi_name)`` for a VI's own panel,
``render_ctl_front_panel(graph, ctl_key)`` for a standalone ``.ctl`` typedef's
panel. Both read ``ParsedFrontPanel`` through the graph
(``get_vi_front_panel`` / ``get_typedef_front_panel``) — never re-parsing the
heap themselves, matching how every other view in this codebase only ever
reads the graph.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from ...parser.models import ParsedFPControl, ParsedFrontPanel
from .. import (
    _ARRAY_CONTROLLER_JS,
    _BASE_CSS,
    _FRAME_CONTROLLER_JS,
    ThemeMode,
    resolve_theme_mode,
    scripted_root,
)
from ..backend import SvgBackend
from ..style import DEFAULT_THEME, Theme
from .compose import draw_front_panel
from .geometry import (
    FPBox,
    build_boxes,
    content_bounds,
    extent_bounds,
    panel_background,
    window_rect,
)

if TYPE_CHECKING:
    from ...graph.core import InMemoryVIGraph


def render_front_panel_svg(
    front_panel: ParsedFrontPanel,
    *,
    title: str | None = None,
    theme: Theme = DEFAULT_THEME,
    theme_mode: ThemeMode = "light",
    window_frame: bool = True,
    interactive: bool = True,
) -> str:
    """Render one already-parsed ``ParsedFrontPanel`` to a self-contained SVG
    string. The shared entry point both ``render_vi_front_panel`` and
    ``render_ctl_front_panel`` reduce to, once each has found its
    ``ParsedFrontPanel`` on the graph.

    ``theme_mode`` selects light / dark / auto exactly as the block-diagram
    renderer does (``resolve_theme_mode``): ``"dark"``/``"auto"`` draw with a
    css-var theme and embed the dark ``--lv-*`` palette. A color the panel itself
    records (a frame's fill / outline) is drawn as recorded in every mode.

    Emits the SAME base ``<style>`` (``_BASE_CSS``) the block-diagram
    renderer emits -- the array element column's ``lv-disabled-mask``
    wash (an empty array's "unset" rows) only draws right when
    ``.lv-disabled-mask{opacity:.5}`` is actually present; without it the
    mask is a fully OPAQUE rect, hiding the real content it's meant to dim.
    The other rules (``.lv-clickable`` cursor, the frame/menu classes) are
    harmless no-ops here -- nothing in a front-panel SVG has those classes
    except the array index spinner's own click targets.

    ``window_frame`` draws the saved window's edge as a thin frame and keeps it
    in the canvas; a ``.ctl`` control's panel has no window worth showing.

    A hidden object is drawn in a ``lv-hidden`` group, invisible until the page
    adds ``lv-show-hidden`` to the root; the root carries ``data-lv-window`` (the
    window frame's box, when drawn) and ``data-lv-extent`` (every object, hidden
    ones included) so a page can frame either. A tab control's pages are frames:
    with ``interactive`` the SVG carries the frame controller that switches them
    by a click on a tab, and a panel with an array (a cluster's included) carries
    the block diagram's array controller, so a click on an array's index spinner
    scrolls its elements (its saved default values, then the grayed rows past its
    end) and updates the index; without ``interactive`` (a diff viewer drives
    them itself) it carries no script."""
    theme, extra_css = resolve_theme_mode(theme_mode, theme)
    boxes = build_boxes(front_panel, window_frame)
    bounds = content_bounds(boxes)
    backend = SvgBackend()
    # A front panel's background is the colour its first pane records; a panel
    # that records none sits on LabVIEW's grey panel canvas (``fp_panel``), not
    # the page/diagram white (``canvas``); ``fp_panel`` already has a dark-mode
    # counterpart (theme_web.py), so this stays theme-consistent.
    backend.rect(*bounds, fill=panel_background(front_panel) or theme.fp_panel)
    draw_front_panel(boxes, backend, theme)
    style = _BASE_CSS + _HIDDEN_CSS + extra_css
    attrs = _box_attrs(boxes)
    scripts = []
    if any(box.path for box in boxes):
        scripts.append(_FRAME_CONTROLLER_JS)
    if _has_array([box.obj for box in boxes]):
        scripts.append(_ARRAY_CONTROLLER_JS)
    if interactive and scripts:
        script, root_id = scripted_root(scripts, backend, title or "front-panel")
        return backend.render(
            bounds,
            title=title,
            script=script,
            root_id=root_id,
            style=style,
            extra_attrs=attrs,
        )
    return backend.render(bounds, title=title, style=style, extra_attrs=attrs)


def _has_array(objects: Sequence[object]) -> bool:
    """True when any placed control (``build_boxes`` places those on tab pages
    and in groupers too), or any field of a cluster among them, is an array."""
    return any(
        isinstance(obj, ParsedFPControl)
        and (obj.control_type == "indArr" or _has_array(obj.children))
        for obj in objects
    )


# A hidden object is not drawn until a page asks for it.
_HIDDEN_CSS = (
    ".lv-hidden{display:none}"
    ".lv-show-hidden .lv-hidden{display:inline;opacity:.35}"
)


def _box_attrs(boxes: list[FPBox]) -> dict[str, str]:
    """The root attributes naming the saved window's box and the box of every
    object, as ``x1 y1 x2 y2``."""
    attrs: dict[str, str] = {}
    window = window_rect(boxes)
    if window is not None:
        attrs["lv-window"] = " ".join(f"{v:g}" for v in window)
    extent = extent_bounds(boxes)
    if extent is not None:
        attrs["lv-extent"] = " ".join(f"{v:g}" for v in extent)
    return attrs


def render_vi_front_panel(
    graph: InMemoryVIGraph,
    vi_name: str,
    *,
    theme: Theme = DEFAULT_THEME,
    theme_mode: ThemeMode = "light",
    interactive: bool = True,
) -> str | None:
    """Render the VI ``vi_name``'s OWN front panel (every control, not just
    the connector-pane subset) to a self-contained SVG string. None when the
    VI's graph node carries no front panel (shouldn't happen for a real VI,
    but mirrors ``render_vi``'s fail-closed contract for missing geometry)."""
    front_panel = graph.get_vi_front_panel(vi_name)
    if front_panel is None:
        return None
    return render_front_panel_svg(
        front_panel,
        title=graph.vi_display_name(vi_name),
        theme=theme,
        theme_mode=theme_mode,
        interactive=interactive,
    )


def render_ctl_front_panel(
    graph: InMemoryVIGraph,
    ctl_key: str,
    *,
    theme: Theme = DEFAULT_THEME,
    theme_mode: ThemeMode = "light",
    interactive: bool = True,
) -> str | None:
    """Render the standalone ``.ctl`` typedef at graph key ``ctl_key``'s OWN
    front panel to a self-contained SVG string. None when the typedef carries no
    front panel; ValueError when ``ctl_key`` isn't a loaded typedef."""
    front_panel = graph.get_typedef_front_panel(ctl_key)
    if front_panel is None:
        return None
    return render_front_panel_svg(
        front_panel,
        title=graph.get_typedef(ctl_key).name,
        theme=theme,
        theme_mode=theme_mode,
        window_frame=False,
        interactive=interactive,
    )
