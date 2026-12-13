"""Node-specific code generators.

generate(node, ctx) is the single entry point. isinstance dispatch narrows
the GraphNode subtype, dispatches to the appropriate module function.
No classes — each module exposes generate(node, ctx) + helpers.
"""

from __future__ import annotations

from collections.abc import Callable

from lvkit.conversion_gap import ConversionGap
from lvkit.graph.core import _graph_node_to_op_kind
from lvkit.graph.models import (
    AnyGraphNode,
    CaseStructureNode,
    ConstantNode,
    DisableStructureNode,
    EventStructureNode,
    FormulaNode,
    GlobalVariableNode,
    InPlaceNode,
    LocalVariableNode,
    LoopNode,
    PrimitiveNode,
    SequenceNode,
    SharedVariableNode,
    VINode,
)
from lvkit.parser.constants import NODE_CLASS_EXPRESSION

from .. import error_flow
from ..context import CodeGenContext
from ..errors import CodeGenError, UnknownNodeError
from ..fragment import CodeFragment
from ..gaps import catch_gap
from ..native_failure import CatalogFailures, catch_failures
from ..source_map import mark

# Import modules (not classes) for dispatch
from . import (
    call_chain,
    case,
    compound,
    constant,
    ctrl_val,
    decimate,
    disable,
    event,
    event_register,
    expression,
    ext_func,
    feedback,
    first_call,
    formula,
    global_variable,
    in_place,
    interleave,
    invoke_node,
    local_variable,
    loop,
    nmux,
    notifier_ops,
    primitive,
    printf,
    property_node,
    queue_ops,
    run_vi,
    scanf,
    sequence,
    shared_variable,
    subvi,
    timed,
    unit_cast,
    user_events,
    vi_reference,
    xnode,
)


def generate(node: AnyGraphNode, ctx: CodeGenContext) -> CodeFragment:
    """Generate code for a graph node, run only when no error came in on its
    error in (``error_flow.guard``). A node that cannot be converted (a
    ``ConversionGap``) is recorded as a gap and generates the ``raise`` that
    stands where it would run (see ``gaps.py``)."""
    with catch_gap(node, ctx) as caught:
        fragment = _generate(node, ctx)
        if ctx.map_statements:
            mark(fragment.statements, node)
        return error_flow.guard(node, fragment, ctx)
    assert caught.fragment is not None
    if ctx.map_statements:
        mark(caught.fragment.statements, node)
    return caught.fragment


def _generate(node: AnyGraphNode, ctx: CodeGenContext) -> CodeFragment:
    """Dispatch a graph node to the module that generates it.

    isinstance-based dispatch on the typed ``GraphNode`` subtype, calling the
    right module. A ``PrimitiveNode`` fans out to property/invoke/primitive
    by its own fields (``.properties``/``.method_name``/plain primitive).
    """
    circular = ctx.circular_nodes.get(node.id)
    if circular is not None:
        raise ConversionGap(circular, node)
    # Structures first (StructureNode subtypes). DisableStructureNode is NOT a
    # CaseStructureNode subclass: it has no runtime selector.
    if isinstance(node, InPlaceNode):
        return in_place.generate(node, ctx)
    if isinstance(node, CaseStructureNode):
        return case.generate(node, ctx)
    if isinstance(node, LoopNode):
        return loop.generate(node, ctx)
    if isinstance(node, DisableStructureNode):
        return disable.generate(node, ctx)
    if isinstance(node, SequenceNode):
        return sequence.generate(node, ctx)
    if isinstance(node, EventStructureNode):
        return event.generate(node, ctx)
    if isinstance(node, VINode):
        if node.node_type == "callByRefNode":
            return vi_reference.generate_call(node, ctx)
        return subvi.generate(node, ctx)
    if isinstance(node, FormulaNode):
        if node.node_type == NODE_CLASS_EXPRESSION:
            return expression.generate(node, ctx)
        return formula.generate(node, ctx)
    if isinstance(node, GlobalVariableNode):
        return global_variable.generate(node, ctx)
    if isinstance(node, SharedVariableNode):
        return shared_variable.generate(node, ctx)
    if isinstance(node, PrimitiveNode):
        # A Feedback Node is a PrimitiveNode carrying feedback attrs on the
        # graph: its read side and its write side are separate nodes.
        if ctx.is_feedback_node(node):
            return feedback.generate(node, ctx)
        if node.properties:
            return property_node.generate(node, ctx)
        if run_vi.is_run_vi(node):
            return run_vi.generate(node, ctx)
        if ctrl_val.is_ctrl_val(node):
            return ctrl_val.generate(node, ctx)
        if node.method_name:
            return invoke_node.generate(node, ctx)
        fragment = _generate_primitive(node, ctx)
        entry = ctx.primitive_catalog.get_by_id(node.prim_id) if node.prim_id else None
        if entry is None:
            return fragment
        # The packages the node's code imports, for the package's
        # requirements.txt.
        ctx.require_packages(entry.get("requires", ()))
        # The catalog marks a primitive NI runs even when an error came in, and
        # the failures of its operation that are its error out.
        if entry.get("runs_on_error", False):
            fragment.runs_on_error = True
        return catch_failures(node, fragment, CatalogFailures.of_primitive(entry), ctx)
    if isinstance(node, ConstantNode):
        return constant.generate(node, ctx)
    if isinstance(node, LocalVariableNode):
        return local_variable.generate(node, ctx)
    return _generate_unknown(node)


# node_type -> codegen function, for a primitive node. The bodies already
# live in per-type modules (compound/nmux/printf); this registry replaces the
# inlined match so a new prim node type registers here instead of editing a
# switch. The default (primitive.generate) is the "GenericHandler" of this stage.
_PrimGen = Callable[[PrimitiveNode, CodeGenContext], CodeFragment]
_PRIM_CODEGEN: dict[str, _PrimGen] = {
    "cpdArith": compound.generate_compound_arith,
    "aBuild": compound.generate_array_build,
    "concat": compound.generate_concat_strings,
    "aInit": compound.generate_array_init,
    "aReplace": compound.generate_array_replace,
    "aInsert": compound.generate_array_insert,
    "aReshape": compound.generate_array_reshape,
    "nMux": nmux.generate,
    "mux": nmux.generate,
    "demux": nmux.generate,
    "printf": printf.generate,
    "scanf": scanf.generate,
    "extFunc": ext_func.generate,
    "xNode": xnode.generate,
    "xDataNode": timed.generate_data_node,
    "eventRegNode": event_register.generate_register,
    "decimate": decimate.generate,
    "interLeave": interleave.generate,
    "uCast": unit_cast.generate,
}


def _generate_primitive(
    node: PrimitiveNode,
    ctx: CodeGenContext,
) -> CodeFragment:
    """Secondary dispatch for a PrimitiveNode by node_type."""
    # Queue Operations (Obtain/Enqueue/Dequeue/Get Queue Status) are
    # generic `class="prim"` XML nodes distinguished only by prim_id
    # (verified against JKI-VI-Tester samples) -- node_type alone can't
    # tell them apart, so dispatch by prim_id before the node_type registry.
    if node.node_type == "prim" and node.prim_id in queue_ops.QUEUE_PRIM_IDS:
        return queue_ops.generate(node, ctx)
    # Notifier Operations are generic `class="prim"` nodes too -- see
    # nodes/notifier_ops.py.
    if node.node_type == "prim" and node.prim_id in notifier_ops.NOTIFIER_PRIM_IDS:
        return notifier_ops.generate(node, ctx)
    # First Call? (1083) is likewise a generic `class="prim"` node
    # distinguished only by prim_id -- see nodes/first_call.py.
    if node.node_type == "prim" and node.prim_id == first_call.FIRST_CALL_PRIM_ID:
        return first_call.generate(node, ctx)
    # Call Chain is a generic `class="prim"` node too -- see nodes/call_chain.py.
    if node.node_type == "prim" and node.prim_id == call_chain.CALL_CHAIN_PRIM_ID:
        return call_chain.generate(node, ctx)
    # The user event functions are generic `class="prim"` nodes too -- see
    # nodes/user_events.py.
    if node.node_type == "prim" and node.prim_id in user_events.USER_EVENT_PRIM_IDS:
        return user_events.generate(node, ctx)
    # Open VI Reference and Close Reference are generic `class="prim"` nodes
    # too -- see nodes/vi_reference.py.
    if node.node_type == "prim":
        if node.prim_id == vi_reference.OPEN_VI_REFERENCE_PRIM_ID:
            return vi_reference.generate_open(node, ctx)
        if node.prim_id == vi_reference.CLOSE_REFERENCE_PRIM_ID:
            return CodeFragment.empty()
    handler = _PRIM_CODEGEN.get(node.node_type or "", primitive.generate)
    return handler(node, ctx)


def _generate_unknown(node: AnyGraphNode) -> CodeFragment:
    """A node type with no generator is a gap."""
    kind = _graph_node_to_op_kind(node)
    raise UnknownNodeError(f"Unknown node type {kind}", node)


__all__ = [
    "CodeGenError",
    "UnknownNodeError",
    "generate",
]
