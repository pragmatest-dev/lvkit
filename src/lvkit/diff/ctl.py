"""Diff two versions of a ``.ctl`` control: its front panel alone.

What LabVIEW represents: a ``.ctl`` (custom control or type definition) owns only a
front panel -- no block diagram, no connector pane, no VI properties -- so its diff
is the panel diff and nothing else, every change in the panel picture.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..graph.diff import (
    ChangeMap,
    NetlistDiffRow,
    front_panel_rows,
    panel_element_change,
    panel_order,
    rows_to_text,
)
from .panel import diff_panels

if TYPE_CHECKING:
    from ..graph.core import InMemoryVIGraph


def ctl_diff_uid(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    key_a: str,
    key_b: str,
) -> ChangeMap:
    """The change-map of two versions of a ``.ctl`` control: its front panel's
    changes alone, in panel order."""
    panel = diff_panels(
        graph_a.get_typedef_front_panel(key_a),
        graph_b.get_typedef_front_panel(key_b),
    )
    cmap = ChangeMap(
        changes=[panel_element_change(pc) for pc in panel.remaining()],
        fp_frame_pairs=panel.frame_pairs,
    )
    cmap.changes.sort(key=panel_order)
    return cmap


def format_ctl_diff(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    key_a: str,
    key_b: str,
) -> str:
    """The ``lvkit diff`` TEXT report of two ``.ctl`` controls: the ``Front
    panel:`` group of their changes, field by field. Empty string means none."""
    cmap = ctl_diff_uid(graph_a, graph_b, key_a, key_b)
    return "\n".join(rows_to_text(front_panel_rows(cmap.changes, 0)))


def ctl_diff_rows(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    key_a: str,
    key_b: str,
) -> list[NetlistDiffRow]:
    """The structured rows :func:`format_ctl_diff` renders, for the viewer's
    tree."""
    cmap = ctl_diff_uid(graph_a, graph_b, key_a, key_b)
    return front_panel_rows(cmap.changes, 0)


def ctl_diff_to_dict(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    key_a: str,
    key_b: str,
) -> dict[str, Any]:
    """The full ``.ctl`` diff as a JSON-ready dict: the change-map plus the
    ``"before"`` / ``"after"`` identification pair ``diff_to_dict`` gives."""
    result = ctl_diff_uid(graph_a, graph_b, key_a, key_b).to_dict()
    result["before"] = {"name": graph_a.get_typedef(key_a).name, "path": key_a}
    result["after"] = {"name": graph_b.get_typedef(key_b).name, "path": key_b}
    return result
