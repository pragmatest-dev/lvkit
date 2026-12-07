"""The connector-pane pattern of a VI's subVI calls (spec §7a, ``pattern=``).

Every call of a subVI stores the callee's connector pane as the calling VI
recorded it (``VINode.connector_pattern_id``). A ``uses:`` entry states the
pattern of the first call of its callee, in uid order; a call that recorded
another one, and a call with no entry (Call By Reference), states its own on its
node line.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from .core import _node_order_key
from .models import VINode
from .netlist_models import DependencyKind, NetlistDependency

if TYPE_CHECKING:
    from .core import InMemoryVIGraph


def entry_patterns(graph: InMemoryVIGraph, vi_name: str) -> dict[str, int | None]:
    """The pattern each callee's ``uses:`` entry states, by the callee's qualified
    name: the one its first call (in uid order) records."""
    patterns: dict[str, int | None] = {}
    calls = sorted(
        (n for n in graph.iter_nodes(vi_name) if isinstance(n, VINode)),
        key=lambda n: _node_order_key(n.id),
    )
    for node in calls:
        identity = graph.call_qualified_name(node) or node.name
        if identity is not None and identity not in patterns:
            patterns[identity] = node.connector_pattern_id
    return patterns


def stated_patterns(dependencies: Iterable[NetlistDependency]) -> dict[str, int]:
    """The pattern each subVI entry of ``dependencies`` states, by identity."""
    return {
        d.qualified: d.pattern
        for d in dependencies
        if d.kind is DependencyKind.SUBVI and d.pattern is not None
    }
