"""Draw every placed front-panel object: a control's own label or caption and
its resolved value glyph, a free label, a decoration, a Subpanel, a splitter bar
and the saved window's frame. A box inside a tab page is drawn in a ``lv-frame``
group of that page (hidden, with ``lv-frame-hidden``, unless it is the page
shown), a hidden object in a ``lv-hidden`` group, and every object in a group
carrying its uid as ``data-fp-uid``. Recursion into a cluster's
fields or an array's element is the resolved glyph's OWN job
(``ClusterConstantGlyph``/``ArrayControlGlyph``, see ``controls/``), not this
module's.
"""

from __future__ import annotations

from dataclasses import replace

from ...parser.models import (
    ParsedFPControl,
    ParsedFPDecoration,
    ParsedFPLabel,
    ParsedFPSubPanel,
)
from ..backend import Backend
from ..style import Theme
from .controls import control_value_bounds, draw_label, resolve_glyph
from .controls.decoration import draw_decoration
from .controls.free_label import draw_free_label
from .controls.subpanel import draw_subpanel
from .controls.tab import PagePath, TabControlGlyph, page_path_text
from .geometry import FPBox, FPPaneBackground, FPSplitterBar, FPWindowFrame


def draw_front_panel(boxes: list[FPBox], backend: Backend, theme: Theme) -> None:
    shown_pages = {
        box.obj.uid: (box.obj.tab_selected or 0)
        for box in boxes
        if isinstance(box.obj, ParsedFPControl) and box.obj.tab_pages
    }
    open_path: PagePath = ()
    for box in boxes:
        if box.path != open_path:
            if open_path:
                backend.end_group()
            if box.path:
                backend.begin_group(
                    cls=_page_class(box.path, shown_pages),
                    data={"path": page_path_text(box.path)},
                )
            open_path = box.path
        if box.clip is not None:
            backend.begin_group(clip=box.clip)
        if box.hidden:
            backend.begin_group(cls="lv-hidden")
        uid = _object_uid(box)
        if uid is not None:
            backend.begin_group(data={"fp-uid": uid})
        _draw_box(box, backend, theme)
        if uid is not None:
            backend.end_group()
        if box.hidden:
            backend.end_group()
        if box.clip is not None:
            backend.end_group()
    if open_path:
        backend.end_group()


def _object_uid(box: FPBox) -> str | None:
    """The uid of the panel object ``box`` places (a control, free label,
    decoration or Subpanel; a splitter bar, pane fill or window frame has none):
    the ``data-fp-uid`` a page finds the object by."""
    obj = box.obj
    if isinstance(
        obj, ParsedFPControl | ParsedFPLabel | ParsedFPDecoration | ParsedFPSubPanel
    ):
        return obj.uid
    return None


def _page_class(path: PagePath, shown_pages: dict[str, int]) -> str:
    """The class of the group of the tab pages ``path``: hidden unless every page
    on it is the one its tab control shows."""
    visible = all(shown_pages.get(uid, 0) == index for uid, index in path)
    return "lv-frame" if visible else "lv-frame lv-frame-hidden"


def _draw_box(box: FPBox, backend: Backend, theme: Theme) -> None:
    obj = box.obj
    if isinstance(obj, ParsedFPControl):
        glyph = resolve_glyph(obj, theme)
        if isinstance(glyph, TabControlGlyph):
            glyph = replace(glyph, path=box.path)
        bounds = control_value_bounds(obj, glyph, box.bounds)
        draw_label(obj, box.bounds, bounds, backend, theme, faded=box.hidden)
        glyph.draw(backend, bounds, theme)
    elif isinstance(obj, ParsedFPLabel):
        draw_free_label(obj, box.bounds, backend, theme)
    elif isinstance(obj, ParsedFPDecoration):
        draw_decoration(obj, box.bounds, backend, theme)
    elif isinstance(obj, ParsedFPSubPanel):
        draw_subpanel(obj, box.bounds, backend, theme)
    elif isinstance(obj, FPPaneBackground):
        backend.rect(*box.bounds, fill=obj.color)
    elif isinstance(obj, FPSplitterBar):
        backend.rect(*box.bounds, fill=theme.struct_border)
    elif isinstance(obj, FPWindowFrame):
        x1, y1, x2, y2 = box.bounds
        backend.rect(
            x1, y1, x2, y2, fill="none", stroke=theme.struct_border, stroke_width=1.0
        )
