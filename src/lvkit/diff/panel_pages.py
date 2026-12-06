"""The pages of a tab control, and where an object sits among them.

What LabVIEW represents: a tab control holds pages, one shown at a time; a page
has no uid (the file keeps only its caption and colours), so a page is known by
its position in its tab control, and an object inside a page by the chain of
``(tab control uid, page index)`` from the outermost (``PagePath``).
"""

from __future__ import annotations

from dataclasses import dataclass

from ..graph.diff_frames import FrameStep, Location
from ..graph.lvnet_scalar import lvnet_literal_token
from ..parser.models import ParsedFPControl
from ..render.front_panel.controls.tab import PagePath


def page_names(path: PagePath, controls: dict[str, ParsedFPControl]) -> str:
    """The page captions along ``path``, outermost first, ``a > b``."""
    names: list[str] = []
    for uid, index in path:
        tab = controls.get(uid)
        if tab is not None and index < len(tab.tab_pages):
            names.append(lvnet_literal_token(tab.tab_pages[index].name))
        else:
            names.append(str(index))
    return " > ".join(names)


def page_location(path: PagePath, controls: dict[str, ParsedFPControl]) -> Location:
    """``path`` as the frame location the viewer reveals (tab control uid, page
    index, caption)."""
    steps: list[FrameStep] = []
    for uid, index in path:
        tab = controls.get(uid)
        name = (
            tab.tab_pages[index].name
            if tab is not None and index < len(tab.tab_pages)
            else str(index)
        )
        steps.append(FrameStep(uid, index, (name,)))
    return tuple(steps)


@dataclass(frozen=True)
class PageChange:
    """One page of a matched tab control that was added, removed or renamed;
    ``before`` / ``after`` are its captions (None on the side it is not on)."""

    index: int
    before: str | None
    after: str | None


def page_changes(tab_a: ParsedFPControl, tab_b: ParsedFPControl) -> list[PageChange]:
    """Added, removed and renamed pages of a matched tab control, matched by
    position."""
    pages_a, pages_b = tab_a.tab_pages, tab_b.tab_pages
    out: list[PageChange] = []
    for index in range(max(len(pages_a), len(pages_b))):
        before = pages_a[index].name if index < len(pages_a) else None
        after = pages_b[index].name if index < len(pages_b) else None
        if before != after:
            out.append(PageChange(index, before, after))
    return out
