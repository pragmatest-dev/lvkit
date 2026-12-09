"""The terminals a Stacked Sequence and an In Place Element structure declare on
lines of their own (spec §8): a sequence local, and an output port.
``sequence-local local<k> : <type> with (frame=<i>)`` and ``tunnel out<k> : <type>`` (a
port the structure's result leaves by), and the value the body drives onto each
port.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from ..models import Terminal
from .border_kind import BorderKind
from .core import uid_of
from .models import SequenceNode
from .netlist_models import (
    FrameOutputDrive,
    NetRef,
    ScopeTerminal,
    ScopeTerminalSide,
    StructureTerminal,
)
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
                direction=ScopeTerminalSide.OUT,
                declared=tunnel_type_of(*faces),
                frame=frames.get(net),
            )
        )
    return terminals


def build_in_place_terminals(
    uid: str, outputs: Sequence[Terminal]
) -> list[ScopeTerminal]:
    """The terminals an In Place Element structure declares: its output ports (the
    ports its result leaves by), each declared with its type."""
    return [
        ScopeTerminal(
            net=StructureTerminal(uid, BorderKind.IN_PLACE_OUTPUT, k),
            direction=ScopeTerminalSide.OUT,
            declared=tunnel_type_of(terminal),
        )
        for k, terminal in enumerate(outputs)
    ]


def build_in_place_output_drives(
    uid: str,
    outputs: Sequence[Terminal],
    inner_source: Callable[[Terminal], NetRef | None],
) -> list[FrameOutputDrive]:
    """The value the body drives onto each output port of an In Place Element
    structure (``inner_source`` is the net feeding the port from inside, ``None``
    when nothing does: no line for it)."""
    drives: list[FrameOutputDrive] = []
    for k, terminal in enumerate(outputs):
        value = inner_source(terminal)
        if value is not None:
            drives.append(
                FrameOutputDrive(
                    net=StructureTerminal(uid, BorderKind.IN_PLACE_OUTPUT, k),
                    value=value,
                    position=0,
                )
            )
    return drives
