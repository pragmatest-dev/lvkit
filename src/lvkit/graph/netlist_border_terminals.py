"""The terminals a Stacked Sequence and an In Place Element structure declare on
lines of their own (spec §8): a sequence local, and the border nodes' values.
``sequence-local local<k> : <type> (frame=<i>)``, ``out get<k> : <type>`` (what a
border node supplies to the body), ``in put<k> : <type>`` (what the body writes into
one) and ``tunnel out<k> : <type>`` (a port the structure's result leaves by).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from ..models import Terminal
from .border_kind import BorderKind
from .core import uid_of
from .models import SequenceNode
from .netlist_models import ScopeTerminal, StructureTerminal
from .netlist_structure_io import tunnel_type_of


def build_sequence_local_terminals(
    node: SequenceNode,
    get_terminal: Callable[[str], Terminal | None],
    frames: Mapping[StructureTerminal, int],
) -> list[ScopeTerminal]:
    """One terminal per sequence local of ``node``, declared with the type its
    terminals carry; ``frames`` is the frame whose wire line writes each local (or
    says why it cannot be read)."""
    uid = uid_of(node.id)
    terminals: list[ScopeTerminal] = []
    for k, link in enumerate(node.sequence_locals):
        net = StructureTerminal(uid, BorderKind.SEQUENCE_LOCAL, k)
        faces = (get_terminal(t) for t in link.frame_terminals)
        terminals.append(
            ScopeTerminal(
                net=net,
                direction="out",
                declared=tunnel_type_of(*faces),
                frame=frames.get(net),
            )
        )
    return terminals


def build_in_place_terminals(
    uid: str,
    reads: Sequence[Terminal],
    writes: Sequence[Terminal],
    outputs: Sequence[Terminal],
) -> list[ScopeTerminal]:
    """The border terminals of an In Place Element structure: the values its border
    nodes supply to the body (``reads``), the values the body writes into them
    (``writes``) and the structure's output ports (``outputs``), each declared with
    its type."""
    terminals: list[ScopeTerminal] = []
    for kind, direction, found in (
        (BorderKind.IN_PLACE_GET, "out", reads),
        (BorderKind.IN_PLACE_PUT, "in", writes),
        (BorderKind.IN_PLACE_OUTPUT, "out", outputs),
    ):
        for k, terminal in enumerate(found):
            terminals.append(
                ScopeTerminal(
                    net=StructureTerminal(uid, kind, k),
                    direction=direction,
                    declared=tunnel_type_of(terminal),
                )
            )
    return terminals
