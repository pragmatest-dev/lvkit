"""The border nodes of an In Place Element structure (spec §7): which stored node
classes lvkit maps to NI's border node names, and which half of its pair a border
node is.

A border node is two nodes in the file, the left half (``read``) and the right half
(``write``), stored with one pair object (``<poser uid>``). NI's In Place Element
page names each pair; both halves carry that name.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..models import (
    MAP_ACCESS_NODE_TYPE,
    InPlaceBorderSide,
    Terminal,
    TunnelTerminal,
    inplace_border_side,
)
from .lvnet_handles import UNMAPPED_NAME
from .models import AnyGraphNode, InPlaceNode
from .models import PrimitiveNode as GraphPrimitiveNode

if TYPE_CHECKING:
    from .core import InMemoryVIGraph

_MATCH_NODE_TYPE = "decomposeMatchNode"

# The stored class of a border node and the name NI gives its pair (the In Place
# Element Structure page, docs-be.ni.com/api/bundle/labview-api-ref/page/structures/
# in-place-element-structure.html).
BORDER_NODE_NAMES: dict[str, str] = {
    "decomposeArrayNode": "Array Index / Replace Elements",
    "decomposeClusterNode": "Unbundle / Bundle Elements",
    "decomposeDataValRefNode": "Data Value Reference Read / Write Element",
    MAP_ACCESS_NODE_TYPE: "Map Get / Replace Value",
    _MATCH_NODE_TYPE: "In Place In / Out Element",
}


# What a border node of a class lvkit does not map is named.
UNMAPPED_BORDER_NODE_NAME = UNMAPPED_NAME


def is_border_node(graph: InMemoryVIGraph, node: AnyGraphNode) -> bool:
    """Whether ``node`` is a border node of an In Place Element structure: one of
    the classes lvkit maps, or any node of the structure the file stores with a pair
    object."""
    if not isinstance(node, GraphPrimitiveNode):
        return False
    return node.node_type in BORDER_NODE_NAMES or (
        graph.get_poser_uid(node.id) is not None
        and isinstance(graph.get_graph_node(node.parent or ""), InPlaceNode)
    )


def border_node_name(node: GraphPrimitiveNode) -> str | None:
    """NI's name of the border node ``node`` is half of; ``None`` for a class lvkit
    does not map."""
    return BORDER_NODE_NAMES.get(node.node_type or "")


def border_side(
    node: GraphPrimitiveNode, parent: AnyGraphNode | None
) -> InPlaceBorderSide | None:
    """Which half of its pair ``node`` is, told by the terminals it carries; ``None``
    when the file does not say. A whole-value border node (In Place In / Out
    Element) has one input and one output on both halves: the half whose input holds
    the data of one of the structure's input ports is the left half, the half whose
    output holds the data of one of its output ports the right half."""
    node_type = node.node_type or ""
    if node_type != _MATCH_NODE_TYPE:
        return inplace_border_side(node_type, node.terminals)
    if not isinstance(parent, InPlaceNode):
        return None
    ports = {port.dco_uid for port in parent.terminals if port.dco_uid is not None}
    for terminal in node.terminals:
        if terminal.dco_uid in ports:
            return (
                InPlaceBorderSide.READ
                if terminal.direction == "input"
                else InPlaceBorderSide.WRITE
            )
    return None


def structure_port_of(
    parent: AnyGraphNode | None, terminal: Terminal
) -> Terminal | None:
    """The structure's own port that carries the same data as the border-node
    ``terminal`` (the same data-flow id): the file links a border node to the outside
    through it, not by a wire. ``None`` when ``terminal`` names none, or ``parent`` is
    no In Place Element structure."""
    if not isinstance(parent, InPlaceNode) or terminal.dco_uid is None:
        return None
    return next(
        (
            port
            for port in parent.terminals
            if port.dco_uid == terminal.dco_uid
            and port.direction == terminal.direction
            and not isinstance(port, TunnelTerminal)
        ),
        None,
    )


def border_terminal_of_port(
    graph: InMemoryVIGraph, parent: InPlaceNode, port: Terminal
) -> tuple[GraphPrimitiveNode, Terminal] | None:
    """The border node and its terminal a structure ``port`` is the outside face of,
    or ``None`` when ``port`` is no border port. A write-side border node's output
    faces out through such a port."""
    if port.dco_uid is None or isinstance(port, TunnelTerminal):
        return None
    for uid in parent.children:
        child = graph.get_graph_node(uid)
        if not isinstance(child, GraphPrimitiveNode) or not is_border_node(
            graph, child
        ):
            continue
        for terminal in child.terminals:
            if terminal.dco_uid == port.dco_uid and terminal.direction == "output":
                return child, terminal
    return None


def border_output_leaves(
    graph: InMemoryVIGraph, node: AnyGraphNode, terminal: Terminal
) -> bool:
    """Whether a border node's output ``terminal`` leaves the structure through one of
    its ports, which the file links by data-flow id, not by a wire: a port that
    carries one of the structure's results, or one a wire on the outside leaves."""
    parent = graph.get_graph_node(node.parent or "")
    if not is_border_node(graph, node) or not isinstance(parent, InPlaceNode):
        return False
    return any(
        port.dco_uid == terminal.dco_uid
        and not isinstance(port, TunnelTerminal)
        and (port.direction == "output" or bool(graph.outgoing_edges(port.id)))
        for port in parent.terminals
        if terminal.dco_uid is not None
    )
