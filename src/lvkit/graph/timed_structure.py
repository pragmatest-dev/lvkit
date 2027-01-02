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
    SequenceKind,
    StructuredValue,
    Terminal,
    TerminalDirection,
    TimingField,
    TimingSourceKind,
    TunnelTerminal,
    XDataNodeRole,
    unique_names,
)
from ..parser.constants import TUNNEL_CLASS_TIMING
from ..parser.models import ParsedConstant
from .construction import decode_constant
from .core import InMemoryVIGraph
from .lvnet_scalar import string_text_of_literal
from .lvnet_value_write import undecoded_text, value_text
from .models import (
    AnyGraphNode,
    LoopNode,
    PrimitiveNode,
    SequenceNode,
)
from .netlist_models import (
    DefaultValue,
    HandleText,
    UnknownDefault,
    ValueText,
    XDataNodeSettings,
)
from .netlist_value import pane_holds_type_default
from .structure_words import structure_handle, structure_word

# The places of the state's fields in its stored cluster: the ``Timing`` cluster that
# holds the clock and the schedule, then the lists ``Size`` and ``Hidden`` of the
# fields shown and hidden, and two settings kept beside the cluster, ``Target Specific
# Data`` (an FPGA target's options) and ``G Only Data``. They are found by place, not
# by label. The rest says which inputs the node shows and which are wired, as its
# terminals and wires do, and which data node it is.
_TIMING_AT = 0
_LISTS_AT = (1, 2)
_SETTINGS_AT = (6, 7)


@dataclass(frozen=True)
class TimedOwner:
    """The structure a data node belongs to and the role it plays there."""

    structure: LoopNode | SequenceNode
    role: XDataNodeRole

    @property
    def handle(self) -> HandleText:
        """The structure's handle as lvnet's ``object=`` writes it."""
        word = (
            structure_word("timed")
            if isinstance(self.structure, LoopNode)
            else structure_word("sequence", sequence_kind=SequenceKind.TIMED)
        )
        return HandleText(structure_handle(word, _uid(self.structure.id)))


def _uid(node_id: str) -> str:
    return node_id.rsplit("::", 1)[-1]


def data_node_title(role: XDataNodeRole | None, label: str | None) -> str | None:
    """LabVIEW's name for a data node with no label of its own (``Input Node``);
    ``None`` for one its label names, and for a node that has no role."""
    return role.title if role is not None and not label else None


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


@dataclass(frozen=True)
class DataNodeState:
    """What a data node stores: its state decoded by its stored type, or why that
    could not be done and the bytes the file holds (``stored``, as hex text); all
    ``None`` for a node that stores no state."""

    value: StructuredValue | None = None
    lv_type: LVType | None = None
    unreadable: str | None = None
    stored: str | None = None


def read_state(node: PrimitiveNode) -> DataNodeState:
    """The state ``node`` stores, decoded by its stored type; the reason when the
    stored bytes do not decode."""
    if node.xnode_state_data is None or node.xnode_state_type is None:
        return DataNodeState()
    held = decode_constant(
        ParsedConstant(uid=node.id, type_desc="", value=node.xnode_state_data),
        lv_type=node.xnode_state_type,
    )
    if held.structured is None:
        return DataNodeState(
            unreadable="the state the node stores does not decode",
            stored=node.xnode_state_data,
        )
    return DataNodeState(
        held.structured,  # type: ignore[arg-type]
        node.xnode_state_type,
    )


def decoded_state(node: PrimitiveNode) -> tuple[StructuredValue, LVType] | None:
    """The state a data node stores, decoded by its stored type, and that type;
    ``None`` when the node stores no state; a ``ConversionGap`` when it cannot be
    read (code generation cannot go on without it)."""
    state = read_state(node)
    if state.unreadable is not None:
        raise ConversionGap(state.unreadable, node)
    if state.value is None or state.lv_type is None:
        return None
    return state.value, state.lv_type


def _part(
    state: StructuredValue, lv_type: LVType, place: int
) -> tuple[StructuredValue, LVType | None] | None:
    """The field of the stored state at ``place`` with its type."""
    fields = lv_type.fields or []
    if not isinstance(state, dict) or place >= len(fields):
        return None
    key = unique_names(f.name for f in fields)[place]
    if key not in state:
        return None
    return state[key], fields[place].type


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
    state = read_state(node)
    if state.unreadable is not None:
        return ValueText(undecoded_text(state.unreadable))
    if state.value is None:
        return None
    held = _non_default(state.value, state.lv_type)
    if not held:
        return None
    return ValueText(value_text(held, state.lv_type))


@dataclass(frozen=True)
class StoredTiming:
    """The ``Timing`` cluster an Input Node stores: its fields' values by name with the
    cluster's type, and the 1-based places of the fields the node offers as terminals,
    shown or hidden."""

    held: dict[str, StructuredValue]
    lv_type: LVType
    offered: frozenset[int]


def stored_timing(state: DataNodeState) -> StoredTiming | None:
    """The ``Timing`` cluster of ``state``; ``None`` when the node stores no state or
    the state holds no such cluster."""
    if state.value is None or state.lv_type is None:
        return None
    part = _part(state.value, state.lv_type, _TIMING_AT)
    if part is None or part[1] is None or not isinstance(part[0], dict):
        return None
    return StoredTiming(
        part[0], part[1], frozenset(_listed_ids(state.value, state.lv_type))
    )


def stored_beside_timing(
    state: DataNodeState,
) -> list[tuple[str, StructuredValue, LVType | None]]:
    """The settings ``state`` keeps outside its ``Timing`` cluster, each as its name,
    its value and its type."""
    if state.value is None or state.lv_type is None:
        return []
    fields = state.lv_type.fields or []
    settings = []
    for place in _SETTINGS_AT:
        part = _part(state.value, state.lv_type, place)
        if part is not None:
            settings.append((fields[place].name, *part))
    return settings


def _listed_ids(state: StructuredValue, lv_type: LVType) -> set[int]:
    """The ``ID`` of every field the state lists as shown (``Size``) or hidden
    (``Hidden``)."""
    ids: set[int] = set()
    for place in _LISTS_AT:
        part = _part(state, lv_type, place)
        entries = part[0] if part is not None else None
        for entry in entries if isinstance(entries, list) else []:
            held = entry.get("ID") if isinstance(entry, dict) else None
            if isinstance(held, str) and held.isdigit():
                ids.add(int(held))
    return ids


def timing_field_of(terminal: Terminal) -> TimingField | None:
    """The field of the ``Timing`` cluster a data node's terminal shows (its xTunnel
    ``<id>``); ``None`` for the hidden Timing terminal and for an id that is no
    field."""
    try:
        return TimingField(terminal.xtunnel_id)
    except ValueError:
        return None


def stored_field(
    node: PrimitiveNode, field: TimingField
) -> tuple[StructuredValue, LVType | None] | None:
    """The value the Input Node's state holds for ``field`` of its ``Timing``
    cluster, with the field's type; ``None`` when the node stores no state."""
    state = decoded_state(node)
    timing = stored_timing(DataNodeState(*state)) if state is not None else None
    if timing is None:
        return None
    fields = timing.lv_type.fields
    if not fields or field > len(fields):
        return None
    key = unique_names(f.name for f in fields)[field - 1]
    if key not in timing.held:
        return None
    return timing.held[key], fields[field - 1].type


def stored_text(node: PrimitiveNode, field: TimingField) -> str | None:
    """The text a string ``field`` of the Input Node's state holds."""
    stored = stored_field(node, field)
    if stored is None or not isinstance(stored[0], str):
        return None
    text = string_text_of_literal(stored[0], stored[1])
    return text if isinstance(text, str) else None


def stored_int(node: PrimitiveNode, field: TimingField) -> int | None:
    """The whole number a numeric ``field`` of the Input Node's state holds."""
    stored = stored_field(node, field)
    if stored is None or not isinstance(stored[0], str):
        return None
    try:
        return int(stored[0])
    except ValueError:
        return None


def configured_default(
    node: PrimitiveNode, field_id: int
) -> tuple[StructuredValue, LVType | None] | None:
    """The value the Input Node's state holds for the field of its ``Timing``
    cluster that the terminal with ``<id>`` ``field_id`` shows, with that field's
    type: the state lists each field by an ``ID`` that is the field's 1-based place
    in the cluster. ``None`` when the state lists no such field."""
    state = decoded_state(node)
    if (
        state is None
        or not isinstance(state[0], dict)
        or field_id not in _listed_ids(state[0], state[1])
    ):
        return None
    try:
        return stored_field(node, TimingField(field_id))
    except ValueError:
        return None


def data_node_default(
    node: AnyGraphNode, owner: TimedOwner | None, terminal: Terminal
) -> DefaultValue | None:
    """What an unwired shown input of an Input Node takes: the value its stored state
    holds for the field the terminal shows, of any type; ``None`` for any other
    input and for a field that holds its type's default."""
    if (
        owner is None
        or owner.role is not XDataNodeRole.INPUT
        or not isinstance(node, PrimitiveNode)
        or terminal.xtunnel_id is None
    ):
        return None
    if read_state(node).unreadable is not None:
        return DefaultValue(
            value=UnknownDefault.UNKNOWN,
            type_descriptor=terminal.type_descriptor() or "?",
            lv_type=terminal.lv_type,
        )
    configured = configured_default(node, terminal.xtunnel_id)
    if configured is None or pane_holds_type_default(*configured):
        return None
    held, field_type = configured
    text = string_text_of_literal(held, field_type) if isinstance(held, str) else held
    return DefaultValue(
        value=text,  # type: ignore[arg-type]
        type_descriptor=terminal.type_descriptor() or "?",
        lv_type=terminal.lv_type,
    )


def data_node_settings(node: PrimitiveNode, owner: TimedOwner) -> XDataNodeSettings:
    """The settings lvnet writes for a data node: its role, its structure and, for
    the Input Node, its stored configuration."""
    return XDataNodeSettings(
        role=owner.role,
        object=owner.handle,
        configuration=(
            configuration_text(node) if owner.role is XDataNodeRole.INPUT else None
        ),
    )


def timing_source_kind(node: PrimitiveNode) -> TimingSourceKind | None:
    """The kind of clock the Input Node's state names, ``None`` when the node stores
    no state, the state does not say, or the kind is not one lvkit knows."""
    try:
        return TimingSourceKind(stored_text(node, TimingField.SOURCE_TYPE))
    except ValueError:
        return None


def check_timing_chain(graph: InMemoryVIGraph, owners: dict[str, TimedOwner]) -> None:
    """Check that the file wires each data node's hidden terminals the way the text
    implies without writing a wire: the Input Node's ``Timing`` output into the
    structure's timing input, the structure's timing output into the Output Node's
    ``Timing`` input, and no wire at all on a hidden terminal of a Left or Right
    Data Node. The reader joins the chain from ``object=`` and ``role=``; a file
    that wires a hidden data node terminal otherwise could not be read back, so it
    is an lvkit error."""
    for node_id, owner in owners.items():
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
            joined = {e.terminal_id for e in graph.outgoing_edges(t.id)} | {
                e.terminal_id for e in graph.incoming_edges(t.id)
            }
            expected: set[str | None] = set()
            if owner.role is XDataNodeRole.INPUT and t.direction == "output":
                expected = {timing.get(TerminalDirection.INPUT)}
            elif owner.role is XDataNodeRole.OUTPUT and t.direction == "input":
                expected = {timing.get(TerminalDirection.OUTPUT)}
            if joined != expected:
                raise ValueError(
                    f"the hidden terminal {t.id!r} of the {owner.role.value} node of "
                    f"{structure.id!r} is wired to {sorted(map(str, joined))}, not "
                    f"to {sorted(map(str, expected))}: lvnet writes no wire on a "
                    "hidden data node terminal"
                )


# The ``DataNode_Type`` the state of each role stores, found by its place (the last
# field of the stored state); all 572 stored nodes with a state hold these.
_DATA_NODE_TYPE_AT = 8
_DATA_NODE_TYPE_OF_ROLE = {
    XDataNodeRole.INPUT: "0",
    XDataNodeRole.OUTPUT: "1",
    XDataNodeRole.LEFT_DATA: "2",
    XDataNodeRole.RIGHT_DATA: "3",
}


def check_data_node_roles(
    graph: InMemoryVIGraph, owners: dict[str, TimedOwner]
) -> None:
    """Check each data node's role, which its structure's tags give, against the
    ``DataNode_Type`` its own state stores; a disagreement is an lvkit error naming
    both. A node that stores no state is not checked."""
    for node_id, owner in owners.items():
        node = graph.get_graph_node(node_id)
        if not isinstance(node, PrimitiveNode):
            continue
        state = read_state(node)
        if state.value is None or state.lv_type is None:
            continue
        part = _part(state.value, state.lv_type, _DATA_NODE_TYPE_AT)
        if part is None or not isinstance(part[0], str):
            continue
        expected = _DATA_NODE_TYPE_OF_ROLE[owner.role]
        if part[0] != expected:
            raise ValueError(
                f"data node {node_id!r} is the {owner.role.value} node of "
                f"{owner.structure.id!r} by its structure's tags, but its stored "
                f"DataNode_Type is {part[0]}, not {expected}"
            )
