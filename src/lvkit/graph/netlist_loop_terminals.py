"""The terminals a loop declares on lines of its own (spec §8): the For Loop's
count ``N``, the conditional terminal ``condition``, the iteration terminal ``i`` and
its shift registers. The input and output tunnels are built with every other
structure's (``netlist_structure_io.build_tunnel_terminals``).
"""

from __future__ import annotations

from collections.abc import Sequence

from ..models import Terminal, Tunnel, TunnelTerminal
from ..parser.constants import TUNNEL_CLASS_LMAX, TUNNEL_CLASS_PARALLEL
from .border_kind import BorderKind
from .core import uid_of
from .models import LoopNode
from .netlist_models import (
    DefaultValue,
    NetRef,
    ScopeTerminal,
    ScopeTerminalSide,
    StructureTerminal,
    TunnelType,
)
from .netlist_structure_io import StructureWires, tunnel_type_of
from .structure_terminal_types import fixed_terminal_type

# The kinds ``LoopNode.hidden_border_terminals`` names its border terminals by.
_HIDDEN_KIND = {"N": "N", "P": "P", "condition": "cond", "i": "i"}


def _declared(terminal: str, *faces: Terminal | None) -> TunnelType:
    """The type of a loop terminal: its face's, else the one LabVIEW fixes for it."""
    found = tunnel_type_of(*faces)
    if found.lv_type is not None:
        return found
    fixed = fixed_terminal_type(terminal)
    return TunnelType(fixed) if fixed is not None else found


def build_loop_head_terminals(
    wires: StructureWires, node: LoopNode, *, conditional: bool
) -> list[ScopeTerminal]:
    """``N`` (a For Loop's count, with the wire into it), ``P`` (a parallel For
    Loop's parallel instances, likewise), ``condition`` (when the loop
    has a conditional terminal) and ``i``; each hidden when Visible Items hides it."""
    uid = uid_of(node.id)
    hidden = node.hidden_border_terminals
    terminals: list[ScopeTerminal] = []
    count = next(
        (
            t
            for t in node.terminals
            if isinstance(t, TunnelTerminal)
            and t.tunnel_type == TUNNEL_CLASS_LMAX
            and t.boundary == "outer"
        ),
        None,
    )
    if count is not None:
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.COUNT, None),
                direction=ScopeTerminalSide.IN,
                declared=_declared("N", count),
                hidden=_HIDDEN_KIND["N"] in hidden,
                source=wires.wire_or_default(count.id, None, count),
            )
        )
    parallel = next(
        (
            t
            for t in node.terminals
            if isinstance(t, TunnelTerminal)
            and t.tunnel_type == TUNNEL_CLASS_PARALLEL
            and t.boundary == "outer"
        ),
        None,
    )
    if parallel is not None:
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.PARALLEL_INSTANCES, None),
                direction=ScopeTerminalSide.IN,
                declared=_declared("P", parallel),
                hidden=_HIDDEN_KIND["P"] in hidden,
                source=wires.wire_or_default(parallel.id, None, parallel),
            )
        )
    if conditional:
        face = next(
            (t for t in node.terminals if t.id == node.stop_condition_terminal), None
        )
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.CONDITION, None),
                direction=ScopeTerminalSide.IN,
                declared=_declared("condition", face),
                hidden=_HIDDEN_KIND["condition"] in hidden,
            )
        )
    iteration = next(
        (t for t in node.terminals if t.id == node.iteration_terminal), None
    )
    if node.iteration_terminal is not None:
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.ITERATION, None),
                direction=ScopeTerminalSide.OUT,
                declared=_declared("i", iteration),
                hidden=_HIDDEN_KIND["i"] in hidden,
            )
        )
    return terminals


def _initializer(
    wires: StructureWires, term_by_id: dict[str, Terminal], left: Tunnel
) -> NetRef | DefaultValue:
    """The wire into a left shift register element's outer face; the type default
    when the element is not initialized."""
    return wires.wire_or_default(
        left.outer_terminal_uid if left.sr_initialized else None,
        term_by_id.get(left.outer_terminal_uid),
        term_by_id.get(left.inner_terminal_uid),
    )


def build_shift_register_terminals(
    wires: StructureWires,
    node: LoopNode,
    groups: Sequence[tuple[list[Tunnel], Tunnel | None]],
) -> list[ScopeTerminal]:
    """One terminal per shift register: its type, its initializer (the type default
    when the register is not initialized), its depth and, when stacked, the
    initializers of its extra left elements."""
    uid = uid_of(node.id)
    term_by_id = {t.id: t for t in node.terminals}
    terminals: list[ScopeTerminal] = []
    for k, (lefts, _right) in enumerate(groups):
        first = lefts[0]
        terminals.append(
            ScopeTerminal(
                net=StructureTerminal(uid, BorderKind.SHIFT_REGISTER, k),
                direction=ScopeTerminalSide.IN,
                declared=tunnel_type_of(
                    term_by_id.get(first.outer_terminal_uid),
                    term_by_id.get(first.inner_terminal_uid),
                ),
                source=_initializer(wires, term_by_id, first),
                depth=len(lefts),
                back=tuple(_initializer(wires, term_by_id, left) for left in lefts[1:]),
            )
        )
    return terminals
