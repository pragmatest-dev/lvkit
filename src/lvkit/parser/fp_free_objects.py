"""The panes and free labels of a front panel's object tree
(``ParsedFrontPanel.layout``), in the order the panel's object lists hold them.

A free label is a text object of an object list: a pane's, a tab page's, a
grouper's or a cluster's own pane. A control's own label is a part of the control
and a Subpanel's caption a part of the Subpanel, so neither is one.
"""

from __future__ import annotations

from collections.abc import Iterator

from .models import (
    ParsedFPControl,
    ParsedFPGrouper,
    ParsedFPLabel,
    ParsedFPObject,
    ParsedFPPane,
    ParsedFPSplitter,
)


def panes(layout: ParsedFPPane | ParsedFPSplitter | None) -> Iterator[ParsedFPPane]:
    """Every pane of the panel (the leaves of its splitters), first to last."""
    if isinstance(layout, ParsedFPPane):
        yield layout
    elif isinstance(layout, ParsedFPSplitter):
        yield from panes(layout.first)
        yield from panes(layout.second)


def free_labels(
    layout: ParsedFPPane | ParsedFPSplitter | None,
) -> Iterator[ParsedFPLabel]:
    """Every free label of the panel, in object-list order."""
    for pane in panes(layout):
        yield from _labels_of(pane.objects)


def _labels_of(objects: list[ParsedFPObject]) -> Iterator[ParsedFPLabel]:
    for obj in objects:
        if isinstance(obj, ParsedFPLabel):
            yield obj
        elif isinstance(obj, ParsedFPGrouper):
            yield from _labels_of(obj.objects)
        elif isinstance(obj, ParsedFPControl):
            for page in obj.tab_pages:
                yield from _labels_of(page.objects)
            yield from _labels_of(obj.cluster_objects)
