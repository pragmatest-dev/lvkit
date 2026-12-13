"""Nodes of a class lvkit has no handler for.

The generic capture in ``parser/vi.py`` keeps a node of a class the parser has no
handler for as a plain ``ParsedNode``, so it is a box with its terminals and its
wires connect; the nodes on its diagrams are shown beside it. This module lists
those nodes, and decides from a run's catalog which of their classes lvkit
converts, so the load reports each class that is not converted once and every
view names it alike.
"""

from __future__ import annotations

from ...primitive_resolver import PrimitiveResolver
from ..models import ParsedGenericNode, ParsedNode
from ..node_types import NODE_HANDLERS, get_display_name


def is_unhandled_class(node_type: str, catalog: PrimitiveResolver) -> bool:
    """Whether lvkit has no handler for nodes of this class: the parser has none
    registered for it and ``catalog`` (the run's, project entries included) has no
    ``node_types`` entry that converts it (no entry, or one that carries a
    ``gap_reason``)."""
    if node_type in NODE_HANDLERS:
        return False
    entry = catalog.resolve_by_node_type(node_type)
    return entry is None or entry.gap_reason is not None


def unhandled_node_label(node_type: str, catalog: PrimitiveResolver) -> str:
    """How every view and message names a node of a class lvkit has no handler
    for: LabVIEW's name with the stored class in backticks (``Name
    (`class`)``), or the stored class alone in backticks (``scriptNode``) when
    ``catalog`` has no name for it."""
    name = get_display_name(node_type, catalog)
    return f"`{node_type}`" if name == node_type else f"{name} (`{node_type}`)"


def extract_generic_nodes(nodes: list[ParsedNode]) -> list[ParsedGenericNode]:
    """The nodes of ``nodes`` of a class the parser has no handler for, in
    order."""
    return [
        ParsedGenericNode(uid=n.uid, node_type=n.node_type)
        for n in nodes
        if n.node_type not in NODE_HANDLERS
    ]
