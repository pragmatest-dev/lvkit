"""What a VI Server reference constant references.

A Control Reference constant (``class="ctlRefConst"``) delivers a reference, not
a value. It references the VI that holds the diagram ("This VI"), the
application ("This Application") or one front-panel control. The class of a
generic reference is decoded from its type (``LVType.server_class``); a control
is the front-panel terminal the constant's ``ddo`` resolves to. The label the
author gave the constant is neither.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeGuard

from ..models import FPTerminal, Terminal
from ..parser.constants import NODE_CLASS_CTL_REF_CONST
from ..refnum_kinds import ServerClass
from .core import uid_of
from .models import AnyGraphNode, LocalVariableNode
from .netlist_models import ControlRef, ReferenceTarget, ReferenceTargetKind

if TYPE_CHECKING:
    from .core import InMemoryVIGraph


def is_reference_constant(node: AnyGraphNode) -> TypeGuard[LocalVariableNode]:
    """Whether ``node`` is a Control Reference constant that delivers a reference
    (a Local Variable shares its graph node type)."""
    return (
        isinstance(node, LocalVariableNode)
        and node.node_type == NODE_CLASS_CTL_REF_CONST
        and not node.is_write
    )


def shared_front_panel_uid(
    terminal: Terminal | None, label: str, shared_labels: frozenset[str]
) -> str | None:
    """The front-panel uid of ``terminal`` when its ``label`` is in ``shared_labels``
    (another control or indicator has it): the uid that tells them apart."""
    if isinstance(terminal, FPTerminal) and label in shared_labels:
        return terminal.fp_dco_uid
    return None


def reference_target(
    graph: InMemoryVIGraph,
    node: LocalVariableNode,
    shared_labels: frozenset[str] = frozenset(),
) -> ReferenceTarget:
    """What the reference constant ``node`` references."""
    if node.control_terminal_id is not None:
        control = graph.get_terminal(node.control_terminal_id)
        if control is not None and control.name:
            return ReferenceTarget(
                ReferenceTargetKind.CONTROL,
                ControlRef(
                    name=control.name,
                    terminal_uid=uid_of(control.id),
                    front_panel_uid=shared_front_panel_uid(
                        control, control.name, shared_labels
                    ),
                ),
            )
        return ReferenceTarget(ReferenceTargetKind.UNKNOWN)
    server_class = next(
        (t.lv_type.server_class for t in node.terminals if t.lv_type), None
    )
    if server_class == ServerClass.VI:
        return ReferenceTarget(ReferenceTargetKind.THIS_VI)
    if server_class == ServerClass.APPLICATION:
        return ReferenceTarget(ReferenceTargetKind.THIS_APPLICATION)
    return ReferenceTarget(ReferenceTargetKind.UNKNOWN)


def variable_target(
    graph: InMemoryVIGraph, node: LocalVariableNode, shared_labels: frozenset[str]
) -> ReferenceTarget:
    """The control a Local Variable reads or writes: the front-panel control its
    index resolved to, else unknown. Its terminal uid is kept only when its label is
    in ``shared_labels`` (another control or indicator has it): the label names it
    otherwise."""
    if node.control_name is None:
        return ReferenceTarget(ReferenceTargetKind.UNKNOWN)
    uid = (
        uid_of(node.control_terminal_id)
        if node.control_terminal_id is not None and node.control_name in shared_labels
        else None
    )
    control = (
        graph.get_terminal(node.control_terminal_id)
        if node.control_terminal_id is not None
        else None
    )
    return ReferenceTarget(
        ReferenceTargetKind.CONTROL,
        ControlRef(
            name=node.control_name,
            terminal_uid=uid,
            front_panel_uid=shared_front_panel_uid(
                control, node.control_name, shared_labels
            ),
        ),
    )


def reference_phrase(target: ReferenceTarget) -> str:
    """A reference constant in LabVIEW's words, for text that names the wire's
    source: ``This VI reference``, ``Tree control reference``."""
    if target.kind is ReferenceTargetKind.CONTROL:
        assert target.control is not None
        return f"{target.control.name} control reference"
    if target.kind is ReferenceTargetKind.UNKNOWN:
        return "reference constant"
    return f"{target.kind.value} reference"
