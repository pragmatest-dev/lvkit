"""The panes of the front panel a VI's events name (spec §2, ``pane#<uid>``)."""

from __future__ import annotations

from .models import FrontPanelPane
from .netlist_events import PaneEventSource
from .netlist_models import NetlistItem, NetlistScope


def named_pane_uids(items: list[NetlistItem]) -> set[str]:
    """The uid of every pane an event of ``items`` (a body, structures included)
    names as its source."""
    found: set[str] = set()
    for item in items:
        if not isinstance(item, NetlistScope):
            continue
        for frame in item.frames:
            found.update(
                e.source.uid
                for e in frame.events
                if isinstance(e.source, PaneEventSource)
            )
            found |= named_pane_uids(frame.body)
    return found


def named_panes(
    items: list[NetlistItem], panes: list[FrontPanelPane]
) -> list[FrontPanelPane]:
    """The panes of the panel that an event of ``items`` names, in the panel's
    order."""
    named = named_pane_uids(items)
    return [pane for pane in panes if pane.uid in named]
