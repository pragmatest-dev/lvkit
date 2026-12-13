"""Nodes of a class lvkit has no handler for.

The generic capture in ``parser/vi.py`` keeps such a node as a plain
``ParsedNode``, so it is a box with its terminals and its wires connect; the
nodes on its diagrams are shown beside it. This module names which nodes those
are, so the load reports each class once and every view names them alike.
"""

from __future__ import annotations

from ..._data import shipped_node_types
from ..models import ParsedNode, ParsedUnhandledNode
from ..node_types import NODE_HANDLERS


def is_unhandled_class(node_type: str) -> bool:
    """Whether lvkit has no handler for nodes of this class: the parser has none
    registered for it and the catalog's ``node_types`` has no entry that
    converts it (no entry, or one that carries a ``gap_reason``)."""
    if node_type in NODE_HANDLERS:
        return False
    entry = shipped_node_types().get(node_type)
    return entry is None or "gap_reason" in entry


def extract_unhandled_nodes(nodes: list[ParsedNode]) -> list[ParsedUnhandledNode]:
    """The nodes of ``nodes`` of an unhandled class, in order."""
    return [
        ParsedUnhandledNode(uid=n.uid, node_type=n.node_type)
        for n in nodes
        if is_unhandled_class(n.node_type)
    ]
