"""Graph builders for OPERATION nodes (formula box, primitives, cpdArith,
property/invoke). Unlike structure builders, these consume the ordinary
``node_terminals`` + ``description`` built in the pre-dispatch block, so their
``build`` takes them as arguments. Bodies lifted verbatim from the old
_add_vi_to_graph fBox / else branches (byte-identical output).

Dispatch: NODE_BUILD_HANDLERS keyed by node_type, else DEFAULT_NODE_BUILD_HANDLER
(the generic primitive/operation handler — the "GenericHandler" of this stage).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import replace
from typing import Any

from lvkit.models import Terminal
from lvkit.parser.link_table import SharedVariableRecordFailure
from lvkit.parser.node_types import (
    CallByRefNode,
    CpdArithNode,
    EventRegNode,
    ExtFuncNode,
    InvokeNode,
    PropertyNode,
    SharedVariableAccess,
    SharedVariableTerminal,
    SubVINode,
    UnitCastNode,
    XNodeNode,
)
from lvkit.parser.node_types import (
    FormulaNode as ParserFormulaNode,
)
from lvkit.parser.node_types import (
    PrimitiveNode as ParserPrimitiveNode,
)
from lvkit.parser.node_types import (
    SharedVariableNode as ParserSharedVariableNode,
)
from lvkit.parser.type_resolution import recorded_call_pane

from ..models import AnyGraphNode, SharedVariableLibrary, SharedVariableNode, VINode
from ..models import FormulaNode as GraphFormulaNode
from ..models import PrimitiveNode as GraphPrimitiveNode
from .context import GraphBuildContext

# Node types that represent a SubVI call (dynamic or static). Single source of
# truth — construction.py imports this (it also drives name/description
# resolution and _connect_subvi_calls).
SUBVI_CALL_NODE_TYPES: frozenset[str] = frozenset(
    {
        "iUse",
        "polyIUse",
        "dynIUse",
        "callParentDynIUse",
        "callByRefNode",
    }
)


class NodeBuildHandler(ABC):
    """Builds one kind of operation graph node from a parsed node + its already
    built ordinary terminals."""

    @abstractmethod
    def build(
        self,
        node: Any,
        node_name: str | None,
        q_node_uid: str,
        node_terminals: list[Terminal],
        description: str | None,
        ctx: GraphBuildContext,
    ) -> AnyGraphNode: ...


class FormulaBuildHandler(NodeBuildHandler):
    def build(self, node, node_name, q_node_uid, node_terminals, description, ctx):
        # The "fBox" and "exprNode" classes are only ever parsed into a
        # ParserFormulaNode; anything else means the parser dispatch is broken
        # — fail loud rather than silently drop the script.
        if not isinstance(node, ParserFormulaNode):
            raise TypeError(
                f"{node.node_type} node {q_node_uid!r} is {type(node).__name__}, "
                "expected ParserFormulaNode (script would be lost)"
            )
        return GraphFormulaNode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=node_terminals,
            description=description,
            script=node.script,
        )


def _unreadable_reason(
    failures: list[SharedVariableRecordFailure], uid: int
) -> str | None:
    """Why a Shared Variable node with no decoded record has no library: the
    reason of the failed record that lists its uid, else of the first failed
    record that failed before listing any uid (it may have been the node's);
    ``None`` when no record failed that could be the node's."""
    for failure in failures:
        if failure.node_uids is not None and uid in failure.node_uids:
            return failure.reason
    for failure in failures:
        if failure.node_uids is None:
            return failure.reason
    return None


class SharedVariableBuildHandler(NodeBuildHandler):
    """A Shared Variable node: each terminal is placed at its ``terminal_ID`` and
    named when the ID is a known one (``SharedVariableTerminal``); a terminal
    with another ID keeps only its number. The node's library is the one the
    link-table record listing the node's uid names."""

    def build(self, node, node_name, q_node_uid, node_terminals, description, ctx):
        if not isinstance(node, ParserSharedVariableNode):
            raise TypeError(
                f"sharedVariable node {q_node_uid!r} is {type(node).__name__}, "
                "expected ParserSharedVariableNode (the variable name would be lost)"
            )
        for raw_uid, terminal_id in node.terminal_ids.items():
            terminal = next(
                (t for t in node_terminals if t.id == ctx.qid(raw_uid)), None
            )
            if terminal is None:
                continue
            terminal.index = terminal_id
            try:
                terminal.name = SharedVariableTerminal(terminal_id).label
            except ValueError:
                pass  # an ID that is not confirmed keeps its number
            terminal.display_name = terminal.name
            ctx.term_lookup[raw_uid] = ctx.term_lookup[raw_uid].model_copy(
                update={"index": terminal_id, "name": terminal.name}
            )
        node_terminals.sort(key=lambda t: t.index)
        link = ctx.shared_variable_links.get(node.uid)
        library = (
            SharedVariableLibrary(
                qualified_name=link.library_qualified_name,
                kind=link.kind,
                persistent_id=link.persistent_id,
                network_path=link.network_path,
            )
            if link is not None
            else None
        )
        unreadable = (
            _unreadable_reason(ctx.shared_variable_failures, int(node.uid))
            if link is None
            else None
        )
        return SharedVariableNode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node.variable_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=node_terminals,
            description=description,
            variable_name=node.variable_name,
            library=library,
            library_unreadable=unreadable,
            is_write=node.access is SharedVariableAccess.WRITE,
        )


class PrimitiveBuildHandler(NodeBuildHandler):
    """Default handler — primitive / cpdArith / property / invoke / generic."""

    def build(self, node, node_name, q_node_uid, node_terminals, description, ctx):
        prim_kwargs: dict[str, Any] = {}
        if isinstance(node, ParserPrimitiveNode):
            prim_kwargs["prim_id"] = node.prim_res_id
            prim_kwargs["prim_index"] = node.prim_index
            prim_kwargs["obj_flags"] = node.obj_flags
        if isinstance(node, CpdArithNode):
            prim_kwargs["operation"] = node.operation
        if isinstance(node, (PropertyNode, InvokeNode, EventRegNode)):
            prim_kwargs["object_name"] = node.object_name
            prim_kwargs["object_method_id"] = node.object_method_id
            # Property/Invoke nodes share the SAME implicit-binding fields
            # (task #51/#55) -- EventRegNode has neither, so it's excluded
            # here rather than duplicating this pair per elif branch below.
            if isinstance(node, (PropertyNode, InvokeNode)):
                prim_kwargs["bound_control_uid"] = node.bound_control_uid
                prim_kwargs["bound_control_dco_uid"] = node.bound_control_dco_uid
                prim_kwargs["bound_control_type"] = node.bound_control_type
            if isinstance(node, PropertyNode):
                prim_kwargs["properties"] = node.properties
                prim_kwargs["property_value_terminal_ids"] = [
                    ctx.qid(uid) for uid in node.dco_terminal_uids
                ]
            elif isinstance(node, InvokeNode):
                prim_kwargs["method_name"] = node.method_name
                prim_kwargs["method_code"] = node.method_code
                prim_kwargs["invoke_row_terminal_ids"] = [
                    ctx.qid(uid) for uid in node.row_terminal_uids
                ]
            elif isinstance(node, EventRegNode):
                prim_kwargs["event_row_terminal_ids"] = [
                    ctx.qid(uid) for uid in node.event_row_terminal_uids
                ]
                prim_kwargs["event_row_codes"] = node.event_row_codes
        elif isinstance(node, ExtFuncNode):
            prim_kwargs["ext_func_rows"] = [
                (r.top, r.bottom, r.has_input, r.has_output, r.fixed) for r in node.rows
            ]
            prim_kwargs["ext_func"] = replace(
                node.call,
                path_in_terminal_id=(
                    ctx.qid(node.call.path_in_terminal_id)
                    if node.call.path_in_terminal_id
                    else None
                ),
                row_terminal_ids=tuple(
                    (ctx.qid(input_uid) if input_uid else None, ctx.qid(output_uid))
                    for input_uid, output_uid in node.call.row_terminal_ids
                ),
            )
        elif isinstance(node, UnitCastNode):
            prim_kwargs["unit"] = node.unit
        elif isinstance(node, XNodeNode):
            # An XNode (#107) carries no object_method_id/bound-control
            # concept -- just its own real class + (for "Invoke Method")
            # method name, both already fully decoded by the parser. Reuses
            # the SAME object_name/method_name fields Property/Invoke nodes
            # use for their own header/drawer text (render/nodes.py's
            # _xnode_glyph reads them the same way _invoke_node_glyph does).
            prim_kwargs["object_name"] = node.class_name
            prim_kwargs["method_name"] = node.method_name
            prim_kwargs["xnode_terminal_names"] = node.state_terminal_names
            prim_kwargs["xnode_resource_name"] = node.resource_name
            prim_kwargs["xnode_terminal_y_fracs"] = node.terminal_y_fracs
            prim_kwargs["xnode_terminal_boxes"] = node.terminal_boxes
            prim_kwargs["xnode_library_path"] = node.library_path
            prim_kwargs["error_ring"] = node.error_ring
            if node.state_type is not None:
                prim_kwargs["xnode_state_data"] = node.state_data
                prim_kwargs["xnode_state_type"] = node.state_type

        return GraphPrimitiveNode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=node_terminals,
            description=description,
            **prim_kwargs,
        )


def callee_keys(
    node_type: str | None,
    uid: str,
    iuse_to_callee_key: dict[str, str],
    poly_to_callee_key: dict[str, str],
) -> tuple[str | None, str | None]:
    """``(callee_key, variant_key)`` of a SubVI call node (see ``VINode``).

    The caller's link table names, for a polymorphic call, the polymorphic VI
    and the variant the call resolves to; for any other call, the VI it calls.
    A polymorphic call whose only record names the polymorphic VI itself records
    no variant."""
    recorded = iuse_to_callee_key.get(uid)
    if node_type == "polyIUse":
        poly = poly_to_callee_key.get(uid)
        return poly, recorded if recorded != poly else None
    return recorded, None


class SubVIBuildHandler(NodeBuildHandler):
    """SubVI call (iUse/poly/dyn/callParent/callByRef) → VINode."""

    def build(self, node, node_name, q_node_uid, node_terminals, description, ctx):
        poly_variant = None
        if isinstance(node, SubVINode) and node.poly_variant_name:
            poly_variant = node.poly_variant_name
        # ``qualified_name`` is the callee's FULLY QUALIFIED NAME (e.g.
        # "TestCase.lvclass:CallTestMethod.vi"), for display. ``iuse_to_qname`` is
        # parsed from the caller's OWN LIbd/BDHP (same source as
        # ``subvi_qualified_names``), so it is already class-qualified,
        # load-mode-independent, and deterministic. For a DYNAMIC-DISPATCH call it
        # is the DECLARING PARENT class's method (e.g.
        # "TestResult.lvclass:addError.vi") — the honest static edge, since the
        # runtime override isn't statically knowable. Falls back to the bare
        # node_name only when the iUse map has no entry.
        #
        # The callee's identity is ``callee_key``: the file path the loader
        # resolved from THIS caller's own recorded link for the call.
        qualified_name = ctx.iuse_to_qname.get(node.uid) or node_name
        callee_key, variant_key = callee_keys(
            node.node_type, node.uid, ctx.iuse_to_callee_key, ctx.poly_to_callee_key
        )
        recorded_pane = recorded_call_pane(
            ctx.type_map,
            node.connector_tm_type_id
            if isinstance(node, SubVINode | CallByRefNode)
            else None,
        )
        return VINode(
            id=q_node_uid,
            vi_path=ctx.vi_name,
            name=node_name,
            label=node.label,
            label_visible=node.label_visible,
            caption=node.caption,
            node_type=node.node_type,
            terminals=node_terminals,
            description=description,
            connector_pattern_id=(
                recorded_pane.pane_pattern if recorded_pane is not None else None
            ),
            poly_variant_name=poly_variant,
            poly_selector_disabled=(
                node.poly_selector_disabled if isinstance(node, SubVINode) else ()
            ),
            qualified_path=ctx.iuse_to_qpath.get(node.uid),
            qualified_name=qualified_name,
            callee_key=callee_key,
            variant_key=variant_key,
            is_embedded_instance=node.uid in ctx.instance_call_uids,
            call_save_style=(
                node.save_style if isinstance(node, CallByRefNode) else None
            ),
        )


_subvi_handler = SubVIBuildHandler()

NODE_BUILD_HANDLERS: dict[str, NodeBuildHandler] = {
    "fBox": FormulaBuildHandler(),
    "exprNode": FormulaBuildHandler(),
    "sharedVariable": SharedVariableBuildHandler(),
    **{nt: _subvi_handler for nt in SUBVI_CALL_NODE_TYPES},
}
DEFAULT_NODE_BUILD_HANDLER: NodeBuildHandler = PrimitiveBuildHandler()
