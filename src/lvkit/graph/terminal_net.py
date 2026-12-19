"""A terminal as the net the netlist names it.

A node's output is ``<node>#<n>.<terminal>``; a structure's border is
``<structure>#<uid>.<border>`` (``flat-sequence#3429.out28``). The diff writes a
wire end in this form when its bare terminal name would not tell two ends apart.
"""

from __future__ import annotations

from ..models import TunnelTerminal
from .core import InMemoryVIGraph, uid_of
from .models import StructureNode
from .netlist_build import _border_of_gn, _border_terminal_gn, _term_ref
from .netlist_models import FeedbackRef, NodeTerminal, StructureTerminal
from .netlist_structure_io import inner_faces


def terminal_net_ref(
    graph: InMemoryVIGraph, terminal_id: str
) -> NodeTerminal | StructureTerminal | FeedbackRef | None:
    """The net a terminal of a node or structure is. A tunnel is named by its
    structure's border: an input tunnel by the border its inner face hands in,
    an output tunnel (from outside, or its inner face) by the output the
    structure hands out. ``None`` for a terminal of the VI itself and for a
    border the netlist gives no net of its own."""
    term = graph.get_terminal(terminal_id)
    owner = graph.get_graph_node(graph.terminal_node_id(terminal_id))
    if term is None or owner is None:
        return None
    if not isinstance(owner, StructureNode):
        return _term_ref(uid_of(owner.id), term)
    if isinstance(term, TunnelTerminal) and term.direction == "input":
        if term.boundary == "outer":
            faces = inner_faces(owner, term)
            if not faces:
                return None
            term = faces[0]
        elif term.paired_id is not None:
            paired = graph.get_terminal(term.paired_id)
            if paired is None:
                return None
            term = paired
    border = _border_of_gn(graph, owner, term, stop_at_tunnels=True)
    return None if border is None else _border_terminal_gn(border, owner, term)
