"""What an unwired input of a call shows as its default (lvnet §4.1).

One source per callee. A function in the catalog (a primitive or a vi.lib VI)
records the default on its catalog terminal: a documented value (``default``) or a
documented behaviour (``default_behavior``). A project VI records it on its own
connector pane (the control's saved default, the value its ``uses:`` entry shows).
A value is shown only when it fits the terminal's actual type at the call; one that
does not is reported and the input shows the bare ``default``, as does an input
nothing records a default for.
"""

from __future__ import annotations

import ast
import logging

from ..control_properties import method_parameters
from ..lv_type_codes import (
    INTEGER_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    is_boolean_type_name,
    is_string_type_name,
)
from ..models import (
    LVType,
    LVTypeKind,
    ScalarValue,
    Terminal,
    TerminalDirection,
    keeps_default_bytes,
)
from ..primitive_resolver import PrimitiveResolver
from ..terminal_default import (
    DefaultBehavior,
    DefaultData,
    TerminalDefault,
    default_for_wiring,
)
from ..vilib_resolver import VILibResolver
from .core import InMemoryVIGraph
from .index_array_plan import IndexUse, plan_index_array
from .lvnet_scalar import lvnet_typed_scalar, string_text_of_literal
from .models import AnyGraphNode, PrimitiveNode, VINode
from .netlist_models import DefaultValue, UnknownDefault
from .netlist_value import pane_saved_default
from .terminal_layout import LaidOutTerminal, lay_out_node
from .type_default_value import (
    default_structured_value,
    fixed_default,
    unstored_default,
)
from .typed_default import typed_default

BARE = "?"
_logger = logging.getLogger(__name__)


def instance_saved_default(node: AnyGraphNode, terminal: Terminal) -> ScalarValue:
    """What an unwired input of a call of an embedded instance holds: the saved
    default of the instance's control at that slot, else its type's default
    (``VINode.instance_defaults``). None when the call is not of an instance, the
    instance has no control there, or the type has no scalar default."""
    if not isinstance(node, VINode) or node.instance_defaults is None:
        return None
    if terminal.index not in node.instance_defaults:
        return None
    saved = node.instance_defaults[terminal.index]
    if saved is not None:
        return lvnet_typed_scalar(
            string_text_of_literal(saved, terminal.lv_type), terminal.lv_type
        )
    lv_type = terminal.lv_type
    if lv_type is None or lv_type.kind != LVTypeKind.PRIMITIVE:
        return None
    underlying = lv_type.underlying_type or ""
    if is_boolean_type_name(underlying):
        return False
    if underlying in INTEGER_TYPE_NAMES:
        return 0
    if underlying in REAL_FLOAT_TYPE_NAMES:
        return 0.0
    if is_string_type_name(underlying):
        return ""
    return None


def _catalog_terminals(
    primitives: PrimitiveResolver, vilib: VILibResolver, node: AnyGraphNode
) -> list[TerminalDefault] | None:
    """The catalog terminals of the function ``node`` calls, or None when the
    catalog has no entry for it."""
    if isinstance(node, PrimitiveNode):
        if node.properties or node.method_name:
            return None
        resolver = primitives
        if node.prim_id:
            entry = resolver.resolve(prim_id=node.prim_id)
        elif node.node_type:
            entry = resolver.resolve_by_node_type(node.node_type)
        else:
            return None
        return list(entry.terminals) if entry is not None else None
    if isinstance(node, VINode):
        vi = None
        if node.poly_variant_name:
            vi = vilib.resolve_poly_variant(node.name or "", node.poly_variant_name)
        vi = vi or vilib.resolve_by_name(node.name or "")
        return list(vi.terminals) if vi is not None else None
    return None


def _catalog_terminal(
    catalog: list[TerminalDefault], node: AnyGraphNode, terminal: Terminal
) -> tuple[TerminalDefault | None, LaidOutTerminal | None, list[LaidOutTerminal]]:
    """The catalog terminal ``terminal`` is, or repeats on a node resized to its
    array types, and where the node places it."""
    laid_out = lay_out_node(catalog, node.terminals) or []  # type: ignore[arg-type]
    placed = next((t for t in laid_out if t.index == terminal.index), None)
    slot = placed.slot if placed is not None else terminal.index
    for candidate in catalog:
        if getattr(candidate, "index", None) == slot:
            return candidate, placed, laid_out
    return None, placed, laid_out


def _behavior(
    entry: TerminalDefault,
    placed: LaidOutTerminal | None,
    laid_out: list[LaidOutTerminal],
) -> DefaultBehavior | None:
    """What an unwired copy of ``entry`` holds when that is a documented behaviour:
    for a copy that repeats, the later-dimension one when its set has several
    dimensions (an unwired dimension is taken whole), else the later-set one,
    else the terminal's own."""
    if placed is not None:
        in_set = [
            t
            for t in laid_out
            if t.slot == placed.slot and t.set_number == placed.set_number
        ]
        if len(in_set) > 1 and entry.later_dimension_default_behavior is not None:
            return entry.later_dimension_default_behavior
        if placed.set_number > 0 and entry.later_set_default_behavior is not None:
            return entry.later_set_default_behavior
    return entry.default_behavior


def unwired_behavior(
    primitives: PrimitiveResolver,
    vilib: VILibResolver,
    node: AnyGraphNode,
    terminal: Terminal,
) -> DefaultBehavior | None:
    """The documented behaviour an unwired input of ``node`` has, or None when the
    catalog documents a value or nothing. Shared by lvnet and the code generator,
    so the two agree."""
    catalog = _catalog_terminals(primitives, vilib, node)
    if catalog is None:
        return None
    entry, placed, laid_out = _catalog_terminal(catalog, node, terminal)
    return _behavior(entry, placed, laid_out) if entry is not None else None


def pane_default(terminal: Terminal) -> ScalarValue:
    """The default a VI's own connector-pane terminal records, as a typed value (the
    value its ``uses:`` entry shows and a call of it shows on an unwired input)."""
    return lvnet_typed_scalar(
        string_text_of_literal(terminal.default_value, terminal.lv_type),
        terminal.lv_type,
    )


def _pane_terminal_at(
    graph: InMemoryVIGraph, node: VINode, index: int | None
) -> Terminal | None:
    """The input the called project VI has at connector-pane slot ``index``."""
    callee = graph.loaded_callee_key(node)
    if callee is None:
        return None
    for candidate in graph.pane_terminals(callee, TerminalDirection.INPUT):
        if candidate.index == index:
            return candidate
    return None


def _method_parameter_default(node: AnyGraphNode, terminal: Terminal) -> DefaultData:
    """The default ``control_properties.json`` records for the Invoke Node
    parameter ``terminal`` is, or None when ``node`` is not an Invoke Node of a
    listed method, ``terminal`` is not a parameter's input, or the parameter's
    default is not a plain value. The parameter is read off the node's own rows:
    row 0 is the method, row ``k`` (from 1) is parameter ``k - 1``, each row an
    input then an output (``invoke_row_terminal_ids``)."""
    if not isinstance(node, PrimitiveNode):
        return None
    parameters = method_parameters(node.method_code)
    if parameters is None or terminal.id not in node.invoke_row_terminal_ids:
        return None
    row, side = divmod(node.invoke_row_terminal_ids.index(terminal.id), 2)
    if row < 1 or side or row > len(parameters):
        return None
    value = ast.literal_eval(parameters[row - 1][1])
    return value if isinstance(value, bool | int | float | str) else None


def instance_default(
    graph: InMemoryVIGraph, node: AnyGraphNode, terminal: Terminal, function: str
) -> DefaultValue:
    """The default an unwired input of ``node`` shows: the documented value or
    ``(<behaviour>)`` from the catalog, or the called project VI's pane default,
    else what the input's type fixes (``fixed_default``), else unknown."""
    label = terminal.type_descriptor() or BARE
    lv_type = terminal.lv_type
    fixed = fixed_default(lv_type)
    bare = DefaultValue(
        value=UnknownDefault.UNKNOWN if fixed is None else fixed,
        type_descriptor=label,
        lv_type=lv_type,
    )
    planned = _index_array_default(graph, node, terminal, label)
    if planned is not None:
        return planned
    value: DefaultData = None
    name = terminal.name
    catalog = _catalog_terminals(graph.primitive_catalog, graph.vilib_catalog, node)
    if catalog is not None:
        entry, placed, laid_out = _catalog_terminal(catalog, node, terminal)
        if entry is None:
            return bare
        behavior = _behavior(entry, placed, laid_out)
        if behavior is not None:
            return DefaultValue(value=behavior, type_descriptor=label, lv_type=lv_type)
        if entry.default_of_type:
            held = default_structured_value(lv_type)
            if held is None:
                return bare
            return DefaultValue(value=held, type_descriptor=label, lv_type=lv_type)
        wired = {
            t.index
            for t in node.terminals
            if t.direction == "input" and graph.incoming_edges(t.id)
        }
        value, name = default_for_wiring(entry, wired), getattr(entry, "name", name)
    if value is None and isinstance(node, VINode):
        pane = _pane_terminal_at(graph, node, terminal.index)
        if pane is not None and keeps_default_bytes(pane.lv_type):
            held = pane_saved_default(pane)
            if isinstance(held, dict | list):
                return DefaultValue(value=held, type_descriptor=label, lv_type=lv_type)
        if pane is not None:
            value, name = pane_default(pane), pane.name
            if value is None and pane.default_value is None:
                kept = unstored_default(pane.lv_type)
                if kept is not None:
                    return DefaultValue(
                        value=kept, type_descriptor=label, lv_type=lv_type
                    )
    if value is None:
        value = _method_parameter_default(node, terminal)
    saved = instance_saved_default(node, terminal)
    if saved is not None:
        value = saved
    if value is None:
        return bare
    typed = typed_default(value, lv_type)
    if typed is None:
        if catalog is not None or _is_scalar_type(lv_type):
            _logger.warning(
                "%s: the default %r of input %r is not a value of its type %s; "
                "shown as the bare default",
                function,
                value,
                name,
                label,
            )
        return bare
    return DefaultValue(
        value=typed.structured,
        type_descriptor=label,
        lv_type=lv_type,
    )


def _index_array_default(
    graph: InMemoryVIGraph | None,
    node: AnyGraphNode,
    terminal: Terminal,
    label: str,
) -> DefaultValue | None:
    """The default of an unwired index of an Index Array on a multi-dimensional
    array, from the plan the generated code follows; the bare default when there is
    no plan (the code is a gap); None for any other input."""
    if not isinstance(node, PrimitiveNode) or node.node_type != "aIndx":
        return None
    array = next((t for t in node.terminals if t.index == 0), None)
    if (
        array is None
        or array.lv_type is None
        or array.lv_type.kind != LVTypeKind.ARRAY
        or (array.lv_type.dimensions or 1) < 2
        or terminal.direction != "input"
        or terminal.index == 0
    ):
        return None
    plan = plan_index_array(
        node.terminals,
        lambda t: graph is not None and bool(graph.incoming_edges(t.id)),
    )
    lv_type = terminal.lv_type
    if plan is None or terminal not in plan.indices:
        return DefaultValue(
            value=UnknownDefault.UNKNOWN, type_descriptor=label, lv_type=lv_type
        )
    if plan.use_of(terminal) == IndexUse.ZERO:
        return DefaultValue(value="0", type_descriptor=label, lv_type=lv_type)
    return DefaultValue(
        value=DefaultBehavior.ENTIRE_DIMENSION, type_descriptor=label, lv_type=lv_type
    )


def _is_scalar_type(lv_type: LVType | None) -> bool:
    return lv_type is not None and lv_type.kind in (
        LVTypeKind.PRIMITIVE,
        LVTypeKind.ENUM,
        LVTypeKind.RING,
    )


def catalog_terminal_label(
    primitives: PrimitiveResolver,
    vilib: VILibResolver,
    node: AnyGraphNode,
    terminal: Terminal,
) -> str | None:
    """The label the catalog gives ``terminal`` of ``node`` (NI's label), or None
    when the catalog has no such terminal."""
    catalog = _catalog_terminals(primitives, vilib, node)
    if catalog is None:
        return None
    entry, _, _ = _catalog_terminal(catalog, node, terminal)
    return getattr(entry, "name", None) if entry is not None else None
