"""What a Timed Loop or Timed Sequence owns: its four data nodes, their roles and the
Input Node's stored state.

The file stores the structure's data nodes as XNodes (class ``xDataNode``): the
Input and Output Nodes sit beside the structure, the Left and Right Data Nodes
inside each frame. The structure's tags name them (``TimedParts``); every view
asks the functions here which node is which, so no view derives it again.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..conversion_gap import ConversionGap
from ..models import (
    LVType,
    LVTypeKind,
    StructuredValue,
    TerminalDirection,
    TimingSourceKind,
    TunnelTerminal,
    XDataNodeRole,
    unique_names,
)
from ..parser.constants import TUNNEL_CLASS_TIMING
from ..parser.models import ParsedConstant
from .construction import decode_constant
from .core import InMemoryVIGraph
from .lvnet_value_write import value_text
from .models import (
    AnyGraphNode,
    LoopNode,
    PrimitiveNode,
    SequenceNode,
)
from .netlist_models import HandleText, ValueText
from .netlist_value import pane_holds_type_default
from .structure_words import TIMED_LOOP_WORD, TIMED_SEQUENCE_WORD, structure_handle

# The cluster inside the state that holds the clock and the schedule.
_TIMING_FIELD = "Timing"
_SOURCE_NAME = "Source Name"
_SOURCE_TYPE = "Source Type"


@dataclass(frozen=True)
class TimedOwner:
    """The structure a data node belongs to and the role it plays there."""

    structure: LoopNode | SequenceNode
    role: XDataNodeRole

    @property
    def handle(self) -> HandleText:
        """The structure's handle as lvnet's ``object=`` writes it."""
        word = (
            TIMED_LOOP_WORD
            if isinstance(self.structure, LoopNode)
            else TIMED_SEQUENCE_WORD
        )
        return HandleText(structure_handle(word, _uid(self.structure.id)))


def _uid(node_id: str) -> str:
    return node_id.rsplit("::", 1)[-1]


def timed_owners(nodes: list[AnyGraphNode]) -> dict[str, TimedOwner]:
    """The owner and role of each data node, by node id, for the structures among
    ``nodes``."""
    owners: dict[str, TimedOwner] = {}
    for node in nodes:
        if not isinstance(node, LoopNode | SequenceNode) or node.timing is None:
            continue
        parts = node.timing
        owners[parts.config_node] = TimedOwner(node, XDataNodeRole.INPUT)
        owners[parts.output_node] = TimedOwner(node, XDataNodeRole.OUTPUT)
        for frame in parts.frames:
            owners[frame.left_node] = TimedOwner(node, XDataNodeRole.LEFT_DATA)
            owners[frame.right_node] = TimedOwner(node, XDataNodeRole.RIGHT_DATA)
    return owners


def decoded_state(node: PrimitiveNode) -> tuple[StructuredValue, LVType] | None:
    """The state a data node stores, decoded by its stored type, and that type;
    ``None`` when the node stores no state."""
    if node.xnode_state_data is None or node.xnode_state_type is None:
        return None
    held = decode_constant(
        ParsedConstant(uid=node.id, type_desc="", value=node.xnode_state_data),
        lv_type=node.xnode_state_type,
    )
    if held.structured is None:
        raise ConversionGap(f"the state of data node {node.id} is not read", node)
    return held.structured, node.xnode_state_type  # type: ignore[return-value]


def _non_default(value: StructuredValue, lv_type: LVType | None) -> StructuredValue:
    """``value`` with every cluster field that holds its type's default left out, at
    every depth (an array keeps all its elements)."""
    if lv_type is None:
        return value
    if isinstance(value, dict) and lv_type.kind is LVTypeKind.CLUSTER:
        fields = lv_type.fields or []
        held: dict[str, StructuredValue] = {}
        for field, key in zip(fields, unique_names(f.name for f in fields)):
            if key not in value or pane_holds_type_default(value[key], field.type):
                continue
            held[key] = _non_default(value[key], field.type)
        return held
    if isinstance(value, list) and lv_type.element_type is not None:
        return [_non_default(v, lv_type.element_type) for v in value]
    return value


def configuration_text(node: PrimitiveNode) -> ValueText | None:
    """The state of an Input Node as the text of a cluster value: every field not at
    its type's default, ``?(reason="...")`` when it cannot be read; ``None`` for a
    node that stores no state or one that holds the defaults."""
    state = decoded_state(node)
    if state is None:
        return None
    value, lv_type = state
    held = _non_default(value, lv_type)
    if not held:
        return None
    return ValueText(value_text(held, lv_type))


def configured_default(
    node: PrimitiveNode, terminal_name: str
) -> tuple[StructuredValue, LVType | None] | None:
    """The value the Input Node's state holds for the field of its ``Timing``
    cluster that a shown input terminal is named after, with that field's type;
    ``None`` when it has none."""
    state = decoded_state(node)
    if state is None or not isinstance(state[0], dict):
        return None
    timing = state[0].get(_TIMING_FIELD)
    timing_type = next(
        (f.type for f in state[1].fields or [] if f.name == _TIMING_FIELD), None
    )
    if not isinstance(timing, dict) or timing_type is None:
        return None
    field_type = next(
        (f.type for f in timing_type.fields or [] if f.name == terminal_name), None
    )
    if terminal_name not in timing:
        return None
    return timing[terminal_name], field_type


def timing_source_kind(node: PrimitiveNode) -> TimingSourceKind | None:
    """The kind of clock the Input Node's state names, ``None`` when the node stores
    no state, the state does not say, or the kind is not one lvkit knows."""
    state = decoded_state(node)
    if state is None or not isinstance(state[0], dict):
        return None
    timing = state[0].get(_TIMING_FIELD)
    if not isinstance(timing, dict):
        return None
    stored = timing.get(_SOURCE_TYPE)
    try:
        return TimingSourceKind(stored)
    except ValueError:
        return None


def check_timing_chain(graph: InMemoryVIGraph, owners: dict[str, TimedOwner]) -> None:
    """Check that the file wires each data node's hidden Timing terminal the way the
    text implies without writing a wire: the Input Node's into the structure's
    timing input, the structure's timing output into the Output Node's. The reader
    joins them from ``object=`` and ``role=``; a file that wires them otherwise
    could not be read back, so it is an lvkit error."""
    for node_id, owner in owners.items():
        if owner.role not in (XDataNodeRole.INPUT, XDataNodeRole.OUTPUT):
            continue
        node = graph.get_graph_node(node_id)
        if node is None:
            continue
        structure = owner.structure
        timing = {
            t.direction: t.id
            for t in structure.terminals
            if isinstance(t, TunnelTerminal)
            and t.tunnel_type == TUNNEL_CLASS_TIMING
            and t.boundary == "outer"
        }
        for t in node.terminals:
            if not t.hidden:
                continue
            if owner.role is XDataNodeRole.INPUT and t.direction == "output":
                joined = {e.terminal_id for e in graph.outgoing_edges(t.id)}
                expected = {timing.get(TerminalDirection.INPUT)}
            elif owner.role is XDataNodeRole.OUTPUT and t.direction == "input":
                joined = {e.terminal_id for e in graph.incoming_edges(t.id)}
                expected = {timing.get(TerminalDirection.OUTPUT)}
            else:
                continue
            if joined != expected:
                raise ValueError(
                    f"the hidden terminal {t.id!r} of the {owner.role.value} node of "
                    f"{structure.id!r} is not wired to the structure's timing "
                    f"terminal: found {sorted(map(str, joined))}"
                )
