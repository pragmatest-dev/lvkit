"""Nodes of a class lvkit has no handler for.

The generic capture in ``parser/vi.py`` keeps such a node as a plain
``ParsedNode`` so its wires connect. A node of one of these classes that holds
diagrams (a Timed Loop, a Timed Sequence frame) owns every node on them; they
are stamped with it as their container so no view or generated code treats them
as top-level.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..constants import OPERATION_NODE_CLASSES
from ..models import ParsedNode, ParsedUnhandledNode
from ..node_types import NODE_HANDLERS
from .base import frame_inner_node_uids


def is_unhandled_class(node_type: str) -> bool:
    """Whether lvkit has no handler for nodes of this class."""
    return node_type not in NODE_HANDLERS and node_type not in OPERATION_NODE_CLASSES


def extract_unhandled_nodes(
    root: ET.Element, nodes: list[ParsedNode]
) -> list[ParsedUnhandledNode]:
    """The nodes of ``nodes`` of an unhandled class, in order, each with the
    uids on every diagram inside it (nested structures included)."""
    unhandled = {n.uid: n for n in nodes if is_unhandled_class(n.node_type)}
    if not unhandled:
        return []
    found: dict[str, ParsedUnhandledNode] = {}
    for elem in root.iter():
        uid = elem.get("uid")
        if (
            uid in unhandled
            and uid not in found
            and elem.get("class") == unhandled[uid].node_type
        ):
            inner: list[str] = []
            for diag in elem.findall(".//diagramList/SL__arrayElement"):
                inner.extend(frame_inner_node_uids(diag))
            found[uid] = ParsedUnhandledNode(
                uid=uid,
                node_type=unhandled[uid].node_type,
                inner_node_uids=list(dict.fromkeys(inner)),
            )
    return [found[n.uid] for n in nodes if n.uid in found]
