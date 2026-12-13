"""Graph -> netlist IR builder.

Builds the ``NetlistModule`` IR directly from an ``InMemoryVIGraph`` --
the graph is the single source of truth -- see ``netlist.py``'s module
docstring for the full pipeline this feeds into::

    graph (truth)  ->  NetlistModule (IR)  ->  { text render, diff render, viewer }

``build_netlist_from_graph`` is the entry point, consumed by ``lvnet``
(``render_lvnet``); ``index_module`` is a post-build index used only by
``diff.py``.

Split out of ``netlist.py`` purely to shrink it -- this is a mechanical,
behavior-preserving move, not a design change. ``netlist.py`` re-exports
``build_netlist_from_graph``/``index_module`` so every existing ``from
...graph.netlist import build_netlist_from_graph`` (etc.) call site keeps
working unchanged. This module must NEVER import from ``.netlist``
(``netlist.py`` imports these names back from here for re-export; a reverse
import would be a fragile, import-order-dependent circular import).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from lvkit.vi_files import is_vi_file

from ..function_options import decode_options
from ..models import (
    CaseFrame,
    DisableStructureKind,
    EventFrame,
    FPTerminal,
    LoopKind,
    LVType,
    ScalarValue,
    SequenceFrame,
    StructuredValue,
    Terminal,
    TerminalDirection,
    Tunnel,
    TunnelTerminal,
    XDataNodeRole,
    _is_error_cluster,
)
from ..parser.constants import (
    FREE_LABEL_CLASS,
    NODE_CLASS_CTL_REF_CONST,
    NODE_CLASS_EVENT_DATA_NODE,
    NODE_CLASS_EXPRESSION,
    OBJECT_ROW_NODE_CLASSES,
    TUNNEL_CLASS_CASE_SEL,
    TUNNEL_CLASS_EVENT_DYNAMIC,
    TUNNEL_CLASS_EVENT_TIMEOUT,
    TUNNEL_CLASS_PARALLEL,
)
from ..parser.extfunc_prototype import ExtFuncCall, ExtFuncThread
from ..parser.node_types import get_display_name
from ..parser.nodes.unhandled import is_unhandled_class
from ..stored_path import to_stored
from ..text_encoding import labview_text_encoding
from .border_kind import BorderKind
from .border_nodes import (
    UNMAPPED_BORDER_NODE_NAME,
    border_node_name,
    border_output_leaves,
    border_side,
    border_terminal_of_port,
    is_border_node,
    structure_port_of,
)
from .core import _OPERATION_KINDS, _graph_node_to_op_kind, uid_of
from .dependency_hash import dependency_sha256
from .dependency_path import dependency_path
from .interface_order import requirement_state
from .lvnet_binding import needs_constant_line
from .lvnet_case_values import case_entries, case_value_text
from .lvnet_express_configuration import configuration_text
from .lvnet_handles import UNMAPPED_NAME
from .lvnet_scalar import string_text_of_literal
from .models import (
    AnyGraphNode,
    CaseStructureNode,
    Constant,
    ConstantNode,
    DisableStructureNode,
    EventStructureNode,
    FormulaNode,
    GlobalVariableNode,
    InPlaceNode,
    LabelNode,
    LocalVariableNode,
    LoopNode,
    SequenceLocalLink,
    SequenceNode,
    SharedVariableNode,
    StaticVIReferenceNode,
    TypedefStatus,
    VIContext,
    VINode,
    WireEnd,
)
from .models import (
    PrimitiveNode as GraphPrimitiveNode,
)
from .netlist_border_terminals import (
    build_in_place_output_drives,
    build_in_place_terminals,
    build_sequence_local_terminals,
)
from .netlist_call_patterns import entry_patterns
from .netlist_events import netlist_event
from .netlist_fp_placement import (
    FrontPanelPlacements,
    PlacedTerminals,
    PlacementKey,
)
from .netlist_loop_terminals import (
    build_loop_head_terminals,
    build_shift_register_terminals,
)
from .netlist_models import (
    BorderNodeSettings,
    BoundaryOutput,
    CallingConvention,
    CallLibrarySettings,
    CallThread,
    CaseSettings,
    CompoundMode,
    ConnectorPane,
    ConnectorPaneTerminal,
    ConstantRef,
    ControlRef,
    DefaultValue,
    DependencyKind,
    EtaMerge,
    ExpressViSettings,
    FeedbackRef,
    FeedbackSettings,
    ForLoopSettings,
    FunctionSettings,
    GammaCase,
    GammaMerge,
    LoopCondition,
    MuMerge,
    NameText,
    NetlistBoundaryInput,
    NetlistComponent,
    NetlistConstant,
    NetlistControlRead,
    NetlistDependency,
    NetlistFeedback,
    NetlistFrame,
    NetlistIndicatorDrive,
    NetlistInstance,
    NetlistInstanceKind,
    NetlistItem,
    NetlistModule,
    NetlistOutput,
    NetlistPropertyAccess,
    NetlistScope,
    NetlistTerminalBinding,
    NetRef,
    NodeTerminal,
    ReferenceTarget,
    ReferenceTargetKind,
    ScopeOutput,
    SequenceLocalDrive,
    SequenceLocalUnreadable,
    SharedVariableSettings,
    StructureTerminal,
    TimedLoopSettings,
    UidText,
    UnknownDefault,
    UnresolvedRef,
    WhileLoopSettings,
    XDataNodeSettings,
)
from .netlist_object_rows import object_and_rows
from .netlist_panes import named_panes
from .netlist_structure_io import (
    FRAME_ONLY_STRUCTURES,
    NON_PLAIN_INPUT_TUNNELS,
    StructureWires,
    build_event_outputs,
    build_event_terminals,
    build_frame_output_drives,
    build_gamma_outputs,
    build_selector_terminal,
    build_timing_terminal,
    build_tunnel_terminals,
    frame_output_tunnel_outers,
    inner_faces,
    input_tunnel_outers,
    output_tunnel_outers,
)
from .netlist_value import (
    constant_model_value,
    pane_holds_type_default,
    pane_saved_default,
    pane_type_default,
)
from .node_kinds import NodeType
from .op_walk import (
    ComponentPort,
    _selector_label,
    _subvi_ports,
    _terminal_display_name,
    correlate_property_terminals,
    is_void_slot,
)
from .operations import frame_key
from .queries import ClassContext, collect_class_context
from .reference_target import (
    is_reference_constant,
    reference_target,
    shared_front_panel_uid,
    variable_target,
)
from .saved_copy_dependencies import copy_type_specializations, saved_copy_calls
from .shift_registers import group_by_depth
from .timed_structure import (
    TimedOwner,
    check_timing_chain,
    configured_default,
    timed_owners,
)
from .timed_structure import configuration_text as timed_configuration_text
from .type_default_value import default_structured_value
from .unwired_default import instance_default
from .vi_reference import is_static_vi_reference

if TYPE_CHECKING:
    from .core import InMemoryVIGraph


def _type_default(lv_type: LVType | None) -> DefaultValue:
    """What an unwired case-output tunnel holds under "use default if unwired": its
    type's default, or no known value for a type whose default is not read."""
    label = lv_type.type_descriptor() if lv_type is not None else "?"
    default = default_structured_value(lv_type)
    return DefaultValue(
        value=UnknownDefault.UNKNOWN if default is None else default,
        type_descriptor=label,
        lv_type=lv_type,
    )


def _term_ref(node_uid: str, term: Terminal) -> NodeTerminal:
    """The reference to a terminal OWNED by (produced at) the node ``node_uid``:
    the terminal's name when it has a resolved one -- preferring ``display_name``
    (the resolved-def terminal name; for an nMux/decompose LIST terminal this is
    the real LabVIEW field name, stamped once graph-wide by
    ``op_walk.stamp_nmux_lane_names`` at load time -- see ``construction.py``)
    over the codegen ``name`` -- else ``None``, with ``index`` the terminal's
    index on the node. ``path`` is the cluster levels it sits under when it is a
    Bundle / Unbundle By Name element."""
    label = _terminal_display_name(term)
    return NodeTerminal(
        node_uid=node_uid,
        name=label or None,
        index=term.index,
        path=term.field_path,
    )


def _component_terminal_name(term: Terminal) -> str:
    """Terminal name for one of ``op``'s own terminals, in a synthesized
    (not wire-derived) component declaration.

    ``display_name or name or str(index)``, per the netlist naming rule --
    for an nMux/decompose LIST terminal, ``display_name`` is the real
    LabVIEW field name, stamped once graph-wide at load time (see
    ``op_walk.stamp_nmux_lane_names``).
    """
    return _terminal_display_name(term) or str(term.index)


def _port_signature(ins: list[ComponentPort], outs: list[ComponentPort]) -> str:
    """Canonical string form of a synthesized interface, used only to
    detect whether two same-identity instances genuinely differ (a real
    polymorphic collision) -- never rendered."""
    in_str = "|".join(f"{p.name}:{p.type}" for p in ins)
    out_str = "|".join(f"{p.name}:{p.type}" for p in outs)
    return f"{in_str}=>{out_str}"


def _disambiguate_cross_group_names(components: list[NetlistComponent]) -> None:
    """Second disambiguation pass, ACROSS identity groups (mutates in place).

    ``_dedupe_primitive_group_gn`` only disambiguates repeats WITHIN one
    identity group (the same primitive, different resolved types). Two
    DIFFERENT primitives can still share a generic display name -- e.g. an
    Add and an Or ``cpdArith`` node are different identities (``operation``
    differs) but both display as "Compound Arithmetic" (``op.name`` doesn't
    vary by operation). Catch that cross-group case here so two distinct
    components never render under the identical name -- same `` (n)``
    numbered disambiguator, applied in the groups' existing (deterministic)
    order.
    """
    by_name: dict[str, list[NetlistComponent]] = {}
    for c in components:
        by_name.setdefault(c.name, []).append(c)
    for name, group in by_name.items():
        for i, c in enumerate(group[1:], start=2):
            c.name = f"{name} ({i})"


def _build_class_context(
    graph: InMemoryVIGraph,
    vi_key: str,
) -> ClassContext | None:
    """The JSON IR's class-context shape -- the shared
    ``queries.collect_class_context`` returned DIRECTLY (no netlist-local
    wrapper dataclass). describe.py's ``## Class`` section
    (``_describe_class_context``) builds on the SAME collector, so the two
    surfaces can't drift on what "the class context" means."""
    return collect_class_context(graph, vi_key)


def _fp_terminal_uid(t: Terminal) -> str | None:
    """A front-panel terminal's uid on the block diagram; a terminal that is not a
    front-panel control has none."""
    return uid_of(t.id) if isinstance(t, FPTerminal) else None


def _fp_front_panel_uid(t: Terminal) -> str | None:
    """A front-panel terminal's object uid on the front panel; a terminal that is
    not a front-panel control has none."""
    return t.fp_dco_uid if isinstance(t, FPTerminal) else None


def _fp_caption(t: Terminal) -> tuple[str | None, bool]:
    """A front-panel terminal's ``(caption, caption_visible)``; a terminal that is
    not a front-panel control has none."""
    if isinstance(t, FPTerminal):
        return t.caption, t.caption_visible
    return None, False


def _pane_mechanical_action(t: Terminal) -> int | None:
    """A Boolean's Mechanical Action as the file records it (None when it records
    none); 0 for a control that is not a Boolean, which has no such property."""
    recorded = t.mechanical_action if isinstance(t, FPTerminal) else None
    if recorded is not None:
        return recorded
    is_boolean = t.lv_type is not None and t.lv_type.underlying_type == "Boolean"
    return None if is_boolean else 0


def _control_classes(
    t: Terminal,
) -> tuple[str | None, str | None, str | None, str | None]:
    """A front-panel terminal's ``(control_class, stored_class,
    element_control_class, element_stored_class)``: each VI Server class
    ``control_classes.json`` names for the stored front-panel class, else that
    stored class itself (``ConnectorPaneTerminal``); a terminal that is not a
    front-panel control has none."""
    if not isinstance(t, FPTerminal):
        return None, None, None, None
    own = t.vi_server_class
    element = t.element_vi_server_class
    return (
        own,
        t.control_type if own is None else None,
        element,
        t.element_control_type if element is None else None,
    )


def _pane_default(t: Terminal) -> ScalarValue | StructuredValue:
    """A pane control's default as ``ConnectorPaneTerminal.default`` holds it. A
    control whose saved bytes are its data type's default (decided once, by the
    bytes, in the parser) holds that type's default, however its value decodes."""
    held = pane_type_default(t.lv_type) if t.default_is_type_default else None
    return held if held is not None else pane_saved_default(t)


def _pane_terminal(
    t: Terminal, direction: str, *, off_pane: bool = False, own: bool = False
) -> ConnectorPaneTerminal:
    """One interface terminal -> its ``ConnectorPaneTerminal`` contract record.

    ``off_pane`` forces ``index=None`` for a front-panel control/indicator that
    is not on the connector pane (``is_public=False``); lvnet §3's off-pane row
    renders with no ``@`` at all (``front_panel_token``). ``own`` is set for a
    control of the VI itself, which alone keeps its Description text (a
    dependency's pane is its caller's reading of another VI's controls).
    """
    caption, caption_visible = _fp_caption(t)
    control_class, stored_class, element_class, element_stored = _control_classes(t)
    return ConnectorPaneTerminal(
        name=t.name or direction,
        # FAITHFUL label (family-word fallback when unresolved) -- same as
        # describe's ## Inputs/## Outputs, never the codegen "Any".
        type=t.type_label(),
        direction=direction,
        index=None if off_pane else t.index,
        wiring_requirement=requirement_state(t, direction),
        default=_pane_default(t),
        lv_type=t.lv_type,
        caption=caption,
        caption_visible=caption_visible,
        unit_label=t.unit_label if isinstance(t, FPTerminal) else None,
        unit_label_visible=t.unit_label_visible if isinstance(t, FPTerminal) else False,
        starts_hidden=t.starts_hidden if isinstance(t, FPTerminal) else None,
        enable_state=t.enable_state if isinstance(t, FPTerminal) else None,
        mechanical_action=_pane_mechanical_action(t),
        terminal_uid=_fp_terminal_uid(t),
        control_class=control_class,
        stored_class=stored_class,
        element_control_class=element_class,
        element_stored_class=element_stored,
        front_panel_uid=_fp_front_panel_uid(t),
        description=t.description if own and isinstance(t, FPTerminal) else "",
    )


# ============================================================
# build_netlist_from_graph
# ============================================================
#
# The netlist IR builder: walks the ``GraphNode`` graph directly. Every
# helper below is the builder, kept with a ``_gn`` suffix matching
# ``tests/test_netlist_from_graph_parity.py``'s naming. The model
# dataclasses and every serializer (``netlist_to_dict``, ``render_lvnet``)
# are shared VERBATIM -- nothing below this point defines a new IR shape,
# only how it's built.
#
# Node-type dispatch matches on the ``GraphNode`` hierarchy
# (``graph/models.py``): ``CaseStructureNode``, ``LoopNode``,
# ``SequenceNode``, ``DisableStructureNode``, ``EventStructureNode``,
# ``InPlaceNode``, a SubVI call -> ``VINode`` (with ``id != vi``), and
# primitive/property/invoke/Feedback-Node all share the one
# ``PrimitiveNode`` graph type (discriminated by ``.properties``/
# ``.method_name`` / ``graph.get_feedback_info``).
#
# Two facts live ONLY as extra networkx node attributes, never on the
# Pydantic node models (see ``construction.py``) -- reached via the two small
# accessors added to ``queries.py`` for this builder:
# ``graph.get_feedback_info(node_id)`` (Feedback Node master/slave link +
# delay) and ``graph.get_poser_uid(node_id)`` (IPES decompose/recompose
# pairing).


_STRUCTURE_NODE_TYPES = (
    CaseStructureNode,
    LoopNode,
    SequenceNode,
    DisableStructureNode,
    InPlaceNode,
    EventStructureNode,
)

# Case/Sequence/Disable/Event -- structures whose inner nodes are grouped by
# FRAME (``node.frames`` + ``node.children`` filtered by ``child.frame``).
_FRAME_STRUCTURE_TYPES = (
    CaseStructureNode,
    SequenceNode,
    DisableStructureNode,
    EventStructureNode,
)


@dataclass(frozen=True)
class _GraphBuildCtx:
    """Per-VI lookups threaded through the graph-native build walk (bundled
    so adding a new lookup doesn't ripple through every function signature).
    Keyed identically by trailing node UID; the builder reaches a wire's
    producing node directly via ``graph.get_graph_node``/``graph.get_terminal``
    (see ``_owning_node_gn``) -- no precomputed node-tree index needed.

    No ``case_id_by_uid``/``loop_id_by_uid`` here -- a case/loop's own stable
    BD uid (``uid_of(node.id)``, the SAME id ``NetlistScope.uid`` already
    carries) names its merge nets directly (see
    ``StructureTerminal``), so no separate per-structure
    sequential counter is needed.
    """

    occurrence_by_uid: dict[str, int]
    const_by_id: dict[str, Constant]
    # The front-panel terminals that sit inside a structure; filled once the
    # boundary terminals are built (see ``FrontPanelPlacements``).
    placements: FrontPanelPlacements
    # The frame terminals of the sequence locals the text shows only as unreadable:
    # a wire into one of them is not a wire the text draws.
    unreadable_local_terminals: frozenset[str] = frozenset()
    # The labels more than one control or indicator has: their references carry the
    # control's front-panel uid.
    shared_labels: frozenset[str] = frozenset()
    # The structure and role of each Timed Loop / Timed Sequence data node.
    timed_owners: dict[str, TimedOwner] = field(default_factory=dict)


def _unreadable_local_terminals_gn(flat: list[AnyGraphNode]) -> frozenset[str]:
    return frozenset(
        terminal
        for node in flat
        if isinstance(node, SequenceNode)
        for link in node.sequence_locals
        if link.unreadable is not None
        for terminal in link.frame_terminals
    )


def _display_name_gn(node: AnyGraphNode) -> str:
    """A node's display name -- falls back from ``name`` to the node-type's
    human word to ``"Node"``.

    INTENTIONALLY DIVERGES from ``GraphNode.display_name`` (see its
    docstring): a netlist SubVI instance name is the caller-side call-site
    label (LabVIEW's own diagram name, e.g. ``listAllTestMethods_359``) --
    the CALLEE's class-qualified identity already has its own separate
    field (``NetlistInstance.qualified_name``), so prefixing the instance
    name too would duplicate it and change every class-method-call golden
    (verified empirically -- swapping in ``display_name`` here changes
    ``test_render_lvnet.py``'s golden SubVI lines from
    ``listAllTestMethods_359`` to ``TestCase.lvclass:listAllTestMethods_359``).
    A border node is named by NI's name for its pair.
    """
    if isinstance(node, GraphPrimitiveNode) and (name := border_node_name(node)):
        return name
    node_word = get_display_name(node.node_type) if node.node_type else None
    return node.name or node_word or "Node"


def _has_output_tunnel_gn(node: AnyGraphNode) -> bool:
    """True if the structure routes any value out through an output tunnel
    terminal."""
    return any(t.direction == "output" for t in node.terminals)


def _tunnels_from_terminals_gn(terminals: list[Terminal]) -> list[Tunnel]:
    """Reconstruct ``Tunnel`` objects from a structure's own terminal
    metadata -- a deliberate, purely-terminal-based DUPLICATE of
    ``OperationsMixin._tunnels_from_terminals`` (that method is a
    ``@staticmethod`` operating ONLY on ``terminals: list[Terminal]`` --
    but importing ``InMemoryVIGraph`` for real at module level here would
    add a real (non-``TYPE_CHECKING``) import this module has deliberately
    avoided; duplicating this small, pure helper is cheaper than that
    risk). Keep in sync with that method if the tunnel reconstruction rule
    ever changes.
    """
    tunnels: list[Tunnel] = []
    seen_pairs: set[tuple[str, str]] = set()
    for term in terminals:
        if not isinstance(term, TunnelTerminal):
            continue
        if not term.tunnel_type or not term.paired_id:
            continue
        if term.boundary == "outer":
            outer_uid = term.id
            inner_uid = term.paired_id
        elif term.boundary == "inner":
            outer_uid = term.paired_id
            inner_uid = term.id
        else:
            continue
        pair_key = (outer_uid, inner_uid)
        if pair_key in seen_pairs:
            continue
        seen_pairs.add(pair_key)
        tunnels.append(
            Tunnel(
                outer_terminal_uid=outer_uid,
                inner_terminal_uid=inner_uid,
                tunnel_type=term.tunnel_type,
                mode=term.mode,
                conditional=term.conditional,
                condition_terminal_uid=term.condition_terminal,
                sr_initialized=term.sr_initialized,
                sr_stack_depth=term.sr_stack_depth,
            )
        )
    return tunnels


def _is_gamma_output_tunnel_gn(
    node: AnyGraphNode, term: Terminal, *, every_tunnel: bool = False
) -> bool:
    """True when ``term`` is a case output tunnel. Without ``every_tunnel`` only
    one fed by MORE THAN ONE frame counts (a real gamma merge, not a
    single-source hop-through) -- found directly off ``node.terminals`` (inner
    tunnel terminals whose ``paired_id`` names this outer); with it, every case
    output tunnel."""
    if not isinstance(node, CaseStructureNode) or not isinstance(term, TunnelTerminal):
        return False
    if term.boundary != "outer" or term.direction != "output":
        return False
    inners = {
        t.id
        for t in node.terminals
        if isinstance(t, TunnelTerminal)
        and t.boundary == "inner"
        and t.paired_id == term.id
    }
    return every_tunnel or len(inners) > 1


def _is_eta_output_tunnel_gn(node: AnyGraphNode, term: Terminal) -> bool:
    """True when ``term`` is a loop's OUTER-boundary output tunnel -- an eta
    merge (the value carried out of the loop past its final iteration)."""
    if not isinstance(node, LoopNode) or not isinstance(term, TunnelTerminal):
        return False
    return (
        term.tunnel_type == "lpTun"
        and term.boundary == "outer"
        and term.direction == "output"
    )


def _is_mu_shift_register_read_gn(node: AnyGraphNode, term: Terminal) -> bool:
    """True when ``term`` reads a shift register's mu-merged net directly --
    the INNER left (``lSR``) terminal (read INSIDE the loop) or the OUTER
    right (``rSR``) terminal (read OUTSIDE it, the rarer case)."""
    if not isinstance(node, LoopNode) or not isinstance(term, TunnelTerminal):
        return False
    if term.tunnel_type == "lSR" and term.boundary == "inner":
        return True
    return term.tunnel_type == "rSR" and term.boundary == "outer"


def _loop_shift_register_groups_gn(
    node: AnyGraphNode,
) -> list[tuple[list[Tunnel], Tunnel | None]]:
    """Every shift register on a loop: its left (``lSR``) elements, as many as
    its depth, with its right (``rSR``) terminal (``None`` when it has none)."""
    tunnels = _tunnels_from_terminals_gn(node.terminals)
    lsrs = [t for t in tunnels if t.tunnel_type == "lSR"]
    rsrs = [t for t in tunnels if t.tunnel_type == "rSR"]
    return group_by_depth(lsrs, rsrs, lambda t: t.sr_stack_depth or 1)


def _paired_tunnel_id_gn(term: Terminal) -> str | None:
    """A tunnel terminal's paired terminal id -- reads
    ``TunnelTerminal.paired_id`` directly. This is the paired id for every
    terminal actually reached here: a >1-paired case output-tunnel OUTER is
    always intercepted earlier by ``_is_gamma_output_tunnel_gn`` (same for
    the loop eta/mu equivalents), so by the time this is called ``term`` is
    guaranteed single-paired and ``paired_id`` alone is exact (see
    ``_tunnels_from_terminals_gn``: an outer's reconstructed pairing IS
    ``term.paired_id`` verbatim; only an inner's REVERSE lookup needs the
    full tunnel table, and ``term.paired_id`` already carries that too)."""
    if not isinstance(term, TunnelTerminal):
        return None
    return term.paired_id


def _tunnel_terminal_gn(
    node: AnyGraphNode,
    term: Terminal,
    outers_fn: Callable[[AnyGraphNode], Sequence[Terminal]],
    kind: BorderKind,
) -> StructureTerminal:
    """A structure's tunnel as a net: the structure's own stable BD uid
    (``uid_of``, the SAME id ``NetlistScope.uid`` already uses) and the tunnel's
    position among ``outers_fn(node)``."""
    outers = outers_fn(node)
    k = next(i for i, t in enumerate(outers) if t.id == term.id)
    return StructureTerminal(uid_of(node.id), kind, k)


def _input_tunnel_terminal_gn(node: AnyGraphNode, term: Terminal) -> StructureTerminal:
    """The inner face of an input tunnel as a net: ``<structure>::in<K>``."""
    paired = _paired_tunnel_id_gn(term)
    outers = input_tunnel_outers(node)
    k = next(i for i, t in enumerate(outers) if t.id == paired)
    return StructureTerminal(uid_of(node.id), BorderKind.STRUCTURE_INPUT, k)


def _shift_register_terminal_gn(
    node: AnyGraphNode, term: Terminal
) -> StructureTerminal:
    """A shift register's value as a net: ``shift<K>`` (``shift<K>-back<J>`` for an
    earlier element of a stacked one) read inside the loop, ``shift<K>-out`` for its
    right terminal read after it."""
    uid = uid_of(node.id)
    for k, (lefts, rsr) in enumerate(_loop_shift_register_groups_gn(node)):
        for j, lsr in enumerate(lefts):
            if lsr.inner_terminal_uid == term.id:
                return StructureTerminal(uid, BorderKind.SHIFT_REGISTER, k, back=j)
        if rsr is not None and rsr.outer_terminal_uid == term.id:
            return StructureTerminal(uid, BorderKind.SHIFT_OUT, k)
    raise ValueError(f"terminal {term.id!r} is not a shift register terminal")


def _is_loop_iteration_terminal_gn(node: AnyGraphNode, term: Terminal) -> bool:
    """True when ``term`` is the iteration terminal of the loop, which lvnet writes
    as the loop's ``i``."""
    return isinstance(node, LoopNode) and term.id == node.iteration_terminal


# Frame-only structures (sequence/disabled/event, ``_FRAME_STRUCTURE_TYPES``
# minus ``CaseStructureNode``) never carry their own ``GammaMerge``/
# ``EtaMerge`` model (``NetlistScope.outputs`` stays empty for these kinds --
# see its own docstring) -- but a consumer downstream of one of their output
# tunnels still needs a net that recovers the STRUCTURE's identity, the same
# way a case's or a loop's output tunnel does (``BorderKind.FRAME_OUTPUT``).
def _is_event_dynamic_gn(node: AnyGraphNode, term: Terminal) -> bool:
    """True for a terminal that reads the Event Structure's dynamic-event value:
    the inside left terminal (read in a frame) or the outside right terminal. Both
    are the one net ``event_<uid>.dynamic`` -- a frame that does not wire the right
    terminal passes the left value through."""
    return (
        isinstance(node, EventStructureNode)
        and isinstance(term, TunnelTerminal)
        and term.tunnel_type == TUNNEL_CLASS_EVENT_DYNAMIC
        and term.direction == "output"
    )


def _is_frame_output_tunnel_gn(node: AnyGraphNode, term: Terminal) -> bool:
    """True for an output-tunnel OUTER terminal on a frame-only structure
    (sequence/disabled/event) -- the analogue of
    ``_is_gamma_output_tunnel_gn``/``_is_eta_output_tunnel_gn``/
    ``_is_mu_shift_register_read_gn`` for the structure kinds with no
    dedicated merge model. Unlike a case's gamma tunnel (claimed only when
    ``>1`` inner is paired) or a loop's eta tunnel (every ``lpTun`` outer
    qualifies), a frame-only structure's output tunnel is claimed
    UNCONDITIONALLY here -- the same "this net's identity belongs to the
    STRUCTURE, not to whichever frame happens to drive it" rule case/loop
    already apply uniformly to their own output tunnels (``_tunnel_terminal_gn``),
    extended to the frame-only kinds that never got a merge model to carry it."""
    if not isinstance(node, FRAME_ONLY_STRUCTURES):
        return False
    return (
        isinstance(term, TunnelTerminal)
        and term.boundary == "outer"
        and term.direction == "output"
        and term.tunnel_type != TUNNEL_CLASS_EVENT_DYNAMIC
    )


def sequence_local_read_gn(
    node: AnyGraphNode, terminal_id: str
) -> tuple[int, SequenceLocalLink] | None:
    """``(K, link)`` when ``terminal_id`` is a terminal that READS one of a
    Stacked Sequence's sequence locals (``K`` is the local's position in the
    structure's list), else ``None``."""
    if not isinstance(node, SequenceNode):
        return None
    for k, link in enumerate(node.sequence_locals):
        if terminal_id in link.read_terminals:
            return k, link
    return None


def _inplace_output_outers_gn(node: AnyGraphNode) -> list[Terminal]:
    """External OUTPUT ports of an In Place Element Structure -- every
    output-direction terminal EXCEPT an inner tunnel boundary (an inner
    tunnel terminal is read from INSIDE the body and resolves transparently
    to its paired outer source, never as a structure-scoped net). Covers both
    a border ``decomposeRecomposeTunnel``'s outer-output terminal AND a plain
    In-Place-In/Out-Element output port (e.g. the Error passed through a DVR
    element), which -- unlike a loop/case/sequence output tunnel -- is NOT a
    ``TunnelTerminal`` at all, so the frame-only ``frame_output_tunnel_outers``
    (TunnelTerminal-only) can't name it. Ordered by ``.index`` so the ``outK``
    numbering is stable/byte-reproducible."""
    outers = [
        t
        for t in node.terminals
        if t.direction == "output"
        and not (isinstance(t, TunnelTerminal) and t.boundary == "inner")
    ]
    return sorted(outers, key=lambda t: t.index)


def _is_inplace_output_gn(node: AnyGraphNode, term: Terminal) -> bool:
    """True for an external OUTPUT port on an In Place Element Structure --
    the IPES analogue of ``_is_frame_output_tunnel_gn`` (the value's identity
    belongs to the STRUCTURE (``BorderKind.IN_PLACE_OUTPUT``), not to whatever
    border element drives it)."""
    if not isinstance(node, InPlaceNode):
        return False
    return any(o.id == term.id for o in _inplace_output_outers_gn(node))


def _is_feedback_output_read_gn(
    graph: InMemoryVIGraph, node: AnyGraphNode, term: Terminal
) -> bool:
    """True when ``term`` reads a Feedback Node's output -- reads
    Feedback Node master/slave identity via ``graph.get_feedback_info``;
    at the graph level the node itself is still a plain ``PrimitiveNode``."""
    if not isinstance(node, GraphPrimitiveNode) or term.direction != "output":
        return False
    info = graph.get_feedback_info(node.id)
    return info is not None and info[0]


# The graph-native netlist builder's OWN "real node" gate -- ``_OPERATION_
# KINDS`` (core.py, shared with codegen) PLUS ``"local_variable"``. A
# local-variable read/write is a genuine lvnet §7 node (a distinct
# producer/sink the netlist must name), but it is NOT a codegen "operation"
# (codegen still resolves it however it already does, untouched) -- so this
# widening lives here, netlist-build-local, rather than in the shared
# ``_OPERATION_KINDS`` constant every other consumer (``operations.py``,
# ``queries.py``'s own top-level scan) relies on. Used by
# ``_owning_node_gn`` (a local-variable node becomes a resolvable WIRE-SOURCE
# owner, so a downstream reader's ``NetRef`` points at the read node itself --
# never hops through to the tapped control) and ``_resolve_op_nodes_gn`` (a
# local-variable node participates in body/top-level enumeration like any
# other leaf instance).
_GRAPH_NETLIST_NODE_KINDS = (*_OPERATION_KINDS, "local_variable")


def _owning_node_gn(
    graph: InMemoryVIGraph, node_id: str, vi_name: str
) -> AnyGraphNode | None:
    """Given a wire endpoint's OWN carried ``node_id`` (``WireEnd.node_id``,
    set at construction time), resolve the owning ``GraphNode`` directly,
    gated to the graph-native netlist builder's "real node" kinds
    (``_GRAPH_NETLIST_NODE_KINDS`` -- ``_OPERATION_KINDS`` plus
    ``local_variable``; excludes constants/labels), explicitly excluding the
    VI's OWN definition node (``node_id == vi_name``: that node's own
    terminals are the VI's boundary controls -- ``ctx.inputs`` is the
    separate boundary-control check the caller falls through to).
    """
    if node_id == vi_name:
        return None
    node = graph.get_graph_node(node_id)
    if node is None:
        return None
    if _graph_node_to_op_kind(node) not in _GRAPH_NETLIST_NODE_KINDS:
        return None
    return node


class StructureBorder(Enum):
    """A value a structure's border supplies to the diagram: the structure
    itself is the source, not whatever feeds it inside."""

    CASE_OUTPUT_TUNNEL = "case output tunnel"
    LOOP_OUTPUT_TUNNEL = "loop output tunnel"
    SHIFT_REGISTER = "shift register"
    ITERATION_TERMINAL = "iteration terminal"
    FRAME_OUTPUT_TUNNEL = "frame output tunnel"
    SEQUENCE_LOCAL = "sequence local"
    IN_PLACE_OUTPUT = "In Place Element output"
    FEEDBACK_NODE = "Feedback Node"
    EVENT_DYNAMIC = "Event Structure dynamic terminal"
    CASE_SELECTOR = "case selector"
    EVENT_TIMEOUT = "Event Structure timeout terminal"
    INPUT_TUNNEL = "structure input tunnel"
    PARALLEL_INSTANCES = "For Loop parallel instances terminal"


@dataclass(frozen=True)
class TracedSource:
    """Where a terminal's value really comes from, after hopping through
    structure tunnels. ``wire_end`` is the last wire end reached. At most one
    of the following says what it is: ``border`` (``owner`` is the structure
    or Feedback Node supplying the value, ``term`` its terminal), ``owner`` /
    ``term`` alone (a node's own terminal), ``boundary`` (a VI front-panel input).
    With none of
    them set the source is a constant, or a node the graph does not model."""

    wire_end: WireEnd
    owner: AnyGraphNode | None = None
    term: Terminal | None = None
    border: StructureBorder | None = None
    boundary: Terminal | None = None


_INNER_INPUT_STRUCTURES = (
    CaseStructureNode,
    LoopNode,
    SequenceNode,
    DisableStructureNode,
    EventStructureNode,
)


def _input_face_border_gn(
    owner: AnyGraphNode, term: Terminal
) -> StructureBorder | None:
    """Which border the inner face of one of a structure's input terminals is (the
    value the structure hands to its subdiagram): the case selector, the Event
    Structure's timeout, or an input tunnel. ``None`` for any other terminal."""
    if not isinstance(owner, _INNER_INPUT_STRUCTURES):
        return None
    if not isinstance(term, TunnelTerminal):
        return None
    if term.boundary != "inner" or term.direction != "output":
        return None
    if term.tunnel_type == TUNNEL_CLASS_CASE_SEL:
        return StructureBorder.CASE_SELECTOR
    if term.tunnel_type == TUNNEL_CLASS_EVENT_TIMEOUT:
        return StructureBorder.EVENT_TIMEOUT
    if term.tunnel_type == TUNNEL_CLASS_PARALLEL:
        return StructureBorder.PARALLEL_INSTANCES
    if term.tunnel_type in NON_PLAIN_INPUT_TUNNELS:
        return None
    return StructureBorder.INPUT_TUNNEL


def _border_of_gn(
    graph: InMemoryVIGraph,
    owner: AnyGraphNode,
    term: Terminal,
    *,
    stop_at_tunnels: bool = False,
) -> StructureBorder | None:
    """Which structure-border value ``term`` is, or ``None`` when it is an
    ordinary node terminal. With ``stop_at_tunnels`` every case output tunnel and
    the inner face of every input tunnel is a border; without it a tunnel fed from
    a single place is looked through to what feeds it."""
    if stop_at_tunnels:
        face = _input_face_border_gn(owner, term)
        if face is not None:
            return face
    if _is_gamma_output_tunnel_gn(owner, term, every_tunnel=stop_at_tunnels):
        return StructureBorder.CASE_OUTPUT_TUNNEL
    if _is_eta_output_tunnel_gn(owner, term):
        return StructureBorder.LOOP_OUTPUT_TUNNEL
    if _is_mu_shift_register_read_gn(owner, term):
        return StructureBorder.SHIFT_REGISTER
    if _is_loop_iteration_terminal_gn(owner, term):
        return StructureBorder.ITERATION_TERMINAL
    if _is_event_dynamic_gn(owner, term):
        return StructureBorder.EVENT_DYNAMIC
    if _is_frame_output_tunnel_gn(owner, term):
        return StructureBorder.FRAME_OUTPUT_TUNNEL
    if sequence_local_read_gn(owner, term.id) is not None:
        return StructureBorder.SEQUENCE_LOCAL
    if _is_inplace_output_gn(owner, term):
        return StructureBorder.IN_PLACE_OUTPUT
    if _is_feedback_output_read_gn(graph, owner, term):
        return StructureBorder.FEEDBACK_NODE
    return None


def _border_terminal_gn(
    border: StructureBorder, owner: AnyGraphNode, term: Terminal
) -> StructureTerminal | FeedbackRef:
    """The reference to a structure-border value (a Feedback Node is named by its own
    uid)."""
    uid = uid_of(owner.id)
    match border:
        case StructureBorder.CASE_OUTPUT_TUNNEL:
            return _tunnel_terminal_gn(
                owner, term, output_tunnel_outers, BorderKind.CASE_OUTPUT
            )
        case StructureBorder.LOOP_OUTPUT_TUNNEL:
            return _tunnel_terminal_gn(
                owner, term, output_tunnel_outers, BorderKind.LOOP_OUTPUT
            )
        case StructureBorder.INPUT_TUNNEL:
            return _input_tunnel_terminal_gn(owner, term)
        case StructureBorder.CASE_SELECTOR:
            return StructureTerminal(uid, BorderKind.SELECTOR, None)
        case StructureBorder.EVENT_TIMEOUT:
            return StructureTerminal(uid, BorderKind.EVENT_TIMEOUT, None)
        case StructureBorder.PARALLEL_INSTANCES:
            return StructureTerminal(uid, BorderKind.PARALLEL_INSTANCES, None)
        case StructureBorder.SHIFT_REGISTER:
            return _shift_register_terminal_gn(owner, term)
        case StructureBorder.ITERATION_TERMINAL:
            return StructureTerminal(uid, BorderKind.ITERATION, None)
        case StructureBorder.FRAME_OUTPUT_TUNNEL:
            return _tunnel_terminal_gn(
                owner, term, frame_output_tunnel_outers, BorderKind.FRAME_OUTPUT
            )
        case StructureBorder.EVENT_DYNAMIC:
            return StructureTerminal(uid, BorderKind.EVENT_DYNAMIC, None)
        case StructureBorder.SEQUENCE_LOCAL:
            hit = sequence_local_read_gn(owner, term.id)
            assert hit is not None
            return StructureTerminal(uid, BorderKind.SEQUENCE_LOCAL, hit[0])
        case StructureBorder.IN_PLACE_OUTPUT:
            return _tunnel_terminal_gn(
                owner, term, _inplace_output_outers_gn, BorderKind.IN_PLACE_OUTPUT
            )
        case StructureBorder.FEEDBACK_NODE:
            return FeedbackRef(uid)


def _is_local_variable_write(node: AnyGraphNode | None) -> bool:
    return isinstance(node, LocalVariableNode) and node.is_write


def trace_source_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    terminal_id: str,
    *,
    stop_at_tunnels: bool = False,
) -> TracedSource | None:
    """Follow the wire feeding a terminal back to its real source, hopping
    through single-source structure tunnels (a structure's border is the source
    instead when ``stop_at_tunnels``). Resolves a wire's producing node
    via ``_owning_node_gn`` (``graph.get_graph_node``-backed) -- no
    precomputed node-tree index needed. ``None`` when nothing is wired."""
    seen: set[str] = set()
    tid = terminal_id
    while True:
        if tid in seen:
            return None
        seen.add(tid)

        # A Local Variable write of a control is a write to the control, shown by its
        # own node; it is not the wire that reaches the control's own terminal.
        sources = [
            s
            for s in graph.incoming_edges(tid)
            if not _is_local_variable_write(graph.get_graph_node(s.node_id))
        ]
        if not sources:
            return None
        src: WireEnd = sources[0]

        owner = _owning_node_gn(graph, src.node_id, vi_name)
        term = (
            next(
                (
                    t
                    for t in graph.enriched_terminals(owner, vi_name)
                    if t.id == src.terminal_id
                ),
                None,
            )
            if owner is not None
            else None
        )
        if owner is not None and term is not None:
            border = _border_of_gn(graph, owner, term, stop_at_tunnels=stop_at_tunnels)
            if border is not None:
                return TracedSource(src, owner=owner, term=term, border=border)
            if isinstance(owner, InPlaceNode):
                face = border_terminal_of_port(graph, owner, term)
                if face is not None:
                    return TracedSource(src, owner=face[0], term=face[1])
            paired = _paired_tunnel_id_gn(term)
            if paired is not None and paired not in seen:
                tid = paired
                continue
            return TracedSource(src, owner=owner, term=term)

        for t in (*ctx.inputs, *ctx.off_pane_inputs):
            if t.id == src.terminal_id:
                return TracedSource(src, boundary=t)

        return TracedSource(src)


def _resolve_source_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    terminal_id: str,
    build_ctx: _GraphBuildCtx,
) -> NetRef | None:
    """Resolve the net feeding a terminal (see :func:`trace_source_gn`), carrying
    the description typed into the wire that reaches the terminal."""
    ref = _resolve_net_gn(graph, ctx, vi_name, terminal_id, build_ctx)
    description = graph.wire_description(terminal_id)
    if ref is None or not description:
        return ref
    return replace(ref, description=description)


def _resolve_net_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    terminal_id: str,
    build_ctx: _GraphBuildCtx,
) -> NetRef | None:
    traced = trace_source_gn(graph, ctx, vi_name, terminal_id, stop_at_tunnels=True)
    if traced is None:
        return None
    src = traced.wire_end

    if traced.owner is not None and traced.term is not None:
        if traced.border is not None:
            return _border_terminal_gn(traced.border, traced.owner, traced.term)
        return _term_ref(uid_of(traced.owner.id), traced.term)

    if traced.boundary is not None:
        # An unnamed control reads under the name its front-panel row gives it.
        name = traced.boundary.name or str(traced.boundary.direction)
        return ControlRef(
            name=name,
            terminal_uid=uid_of(traced.boundary.id),
            front_panel_uid=shared_front_panel_uid(
                traced.boundary, name, build_ctx.shared_labels
            ),
        )

    const = build_ctx.const_by_id.get(src.node_id)
    if const is not None and is_static_vi_reference(const):
        return NodeTerminal(
            node_uid=uid_of(const.id), name=_STATIC_VI_REFERENCE_NAME, index=0
        )
    if const is not None:
        # ``constant_uid`` is the constant's own trailing uid (the SAME one
        # ``NetlistConstant.uid`` uses, not the full qualified id -- see
        # ``_build_constant_gn``): ``render_lvnet`` looks it up against its own
        # handle map (``_LvnetHandles.by_uid``) to decide whether to show the
        # inlined literal or the LABELED constant's handle -- lvnet §10.1.
        # ``value`` is the constant's decoded value, written in every view.
        return ConstantRef(
            constant_uid=uid_of(const.id),
            value=constant_model_value(const),
            lv_type=const.lv_type,
            display_format=const.display_format,
            label=const.label_text,
            unit_label=const.unit_label,
            unit_label_visible=const.unit_label_visible,
        )

    return UnresolvedRef(
        node_name=src.name or uid_of(src.node_id),
        terminal=(str(src.index) if src.index is not None else uid_of(src.terminal_id)),
    )


def _resolve_or_default_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    build_ctx: _GraphBuildCtx,
    terminal_id: str | None,
    *fallback_terminals: Terminal | None,
) -> NetRef | DefaultValue:
    """Resolve ``terminal_id`` to its driving net, or -- when unwired -- the
    type default from the first fallback terminal that carries a resolved
    type."""
    source: NetRef | None = None
    if terminal_id is not None:
        source = _resolve_source_gn(graph, ctx, vi_name, terminal_id, build_ctx)
    if source is not None:
        return source
    lv_type = next(
        (
            t.lv_type
            for t in fallback_terminals
            if t is not None and t.lv_type is not None
        ),
        None,
    )
    return _type_default(lv_type)


def _input_ref_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    build_ctx: _GraphBuildCtx,
    terminal: Terminal,
) -> NetRef | None:
    """The net driving an input terminal, or ``None`` when unwired."""
    return _resolve_source_gn(graph, ctx, vi_name, terminal.id, build_ctx)


def _selector_ref_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    build_ctx: _GraphBuildCtx,
    terminal_id: str | None,
) -> NetRef | None:
    """The net driving a structure's selector terminal, or ``None`` when
    there is no selector terminal or it is unwired."""
    if not terminal_id:
        return None
    return _resolve_source_gn(graph, ctx, vi_name, terminal_id, build_ctx)


def _build_property_accesses_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    build_ctx: _GraphBuildCtx,
    node: GraphPrimitiveNode,
) -> list[NetlistPropertyAccess]:
    """Every accessed property on a Property Node, built straight off
    ``node.properties``/``node.property_value_terminal_ids``, so
    ``op_walk.correlate_property_terminals`` is reused verbatim."""
    accesses: list[NetlistPropertyAccess] = []
    correlated = correlate_property_terminals(
        node.properties,
        node.terminals,
        node.property_value_terminal_ids,
    )
    row_ids = set(node.property_value_terminal_ids)
    reference = next(
        (
            t
            for t in sorted(node.terminals, key=lambda t: t.index)
            if t.direction == "input" and t.id not in row_ids
        ),
        None,
    )
    reference_type = reference.type_descriptor() if reference is not None else None
    for prop, term in correlated:
        if term is None:
            continue
        prop_name = (prop.name or "").strip()
        if not prop_name:
            continue
        class_type = prop.segments[0].class_type if prop.segments else None
        if class_type is not None and class_type.type_descriptor() == reference_type:
            class_type = None
        net: NetRef | None
        if term.direction == "output":
            net = _term_ref(uid_of(node.id), term)
        else:
            net = _input_ref_gn(graph, ctx, vi_name, build_ctx, term)
        accesses.append(
            NetlistPropertyAccess(
                name=prop_name,
                direction="read" if term.direction == "output" else "write",
                net=net,
                index=term.index,
                segments=tuple(seg.name for seg in prop.segments),
                codes=tuple(seg.code for seg in prop.segments),
                class_type=class_type,
            )
        )
    return accesses


def _is_real_terminal(t: Terminal) -> bool:
    """Excludes a dead connector-pane pattern slot (the Function type a caller
    records gives an unused position the ``Void`` type,
    ``labview-binary-format.md``) -- LabVIEW's own
    ``Void`` type marking a physical pane cell with no real callee
    parameter (never wired, never named -- e.g. a big class-method VI's
    spare/reserved pane slots). The SAME signal ``render/draw.py``'s
    ``_terminal_is_informative`` checks ("A Void terminal is a dead pane
    slot with no data"), read here through ``Terminal.is_void_slot``
    (never a new import -- ``graph/`` does not depend on
    ``render/``) so Phase A's "keep every terminal" doesn't surface pane
    geometry noise that was never a genuine terminal.
    """
    return not is_void_slot(t.lv_type)


_NETLIST_INSTANCE_KIND_BY_NODE_TYPE: dict[type, NetlistInstanceKind] = {
    InPlaceNode: NetlistInstanceKind.IN_PLACE_ELEMENT,
    FormulaNode: NetlistInstanceKind.FORMULA_NODE,
    LocalVariableNode: NetlistInstanceKind.LOCAL_VARIABLE,
    GlobalVariableNode: NetlistInstanceKind.GLOBAL_VARIABLE,
    SharedVariableNode: NetlistInstanceKind.SHARED_VARIABLE,
}


def _call_library_settings(call: ExtFuncCall) -> CallLibrarySettings:
    """A Call Library Function Node's library path as the file stores it, the name
    typed in its setup, its calling convention and thread."""
    return CallLibrarySettings(
        convention=CallingConvention(call.calling_convention),
        library=(
            to_stored(call.library_path_tokens, call.library_path_type)
            if call.library_path_tokens
            else None
        ),
        library_name=call.library,
        thread=None if call.thread is None else _CALL_THREADS[call.thread],
    )


_CALL_THREADS = {
    ExtFuncThread.UI_THREAD: CallThread.UI,
    ExtFuncThread.ANY_THREAD: CallThread.ANY,
}


def _is_unhandled_function_gn(graph: InMemoryVIGraph, node: AnyGraphNode) -> bool:
    """Whether ``node`` is a node of a class lvkit has no handler for: written as a
    function whose name lvkit cannot give, with its stored class."""
    return (
        isinstance(node, GraphPrimitiveNode)
        and node.node_type is not None
        and is_unhandled_class(node.node_type, graph.primitive_catalog)
    )


def _data_node_default(
    node: AnyGraphNode, timed: TimedOwner | None, terminal: Terminal
) -> DefaultValue | None:
    """What an unwired input of an Input Node takes: the value its stored state holds
    for the field the terminal is named after; ``None`` for any other input, and for
    a field whose stored value is its type's default."""
    if (
        timed is None
        or timed.role is not XDataNodeRole.INPUT
        or not isinstance(node, GraphPrimitiveNode)
        or not terminal.name
    ):
        return None
    configured = configured_default(node, terminal.name)
    if configured is None or pane_holds_type_default(*configured):
        return None
    held = configured[0]
    if not isinstance(held, str):
        return None
    text = string_text_of_literal(held, configured[1])
    if not isinstance(text, str):
        return None
    return DefaultValue(
        value=text,
        type_descriptor=terminal.type_descriptor() or "?",
        lv_type=terminal.lv_type,
    )


def _instance_settings_gn(
    graph: InMemoryVIGraph,
    node: AnyGraphNode,
    *,
    is_property: bool,
    is_invoke: bool,
    timed: TimedOwner | None = None,
) -> (
    XDataNodeSettings
    | FunctionSettings
    | SharedVariableSettings
    | BorderNodeSettings
    | CallLibrarySettings
    | ExpressViSettings
    | None
):
    """The settings of a Compound Arithmetic node (its mode, ``None`` when the
    file's mode is not one lvkit reads), a Convert Unit node (its unit), a Shared
    Variable node (its network path), a border node (its half and pair), a Call
    Library Function Node or an Express VI call (its configuration); ``None`` for
    every other node."""
    if timed is not None and isinstance(node, GraphPrimitiveNode):
        return XDataNodeSettings(
            role=timed.role,
            object=timed.handle,
            configuration=(
                timed_configuration_text(node)
                if timed.role is XDataNodeRole.INPUT
                else None
            ),
        )
    if isinstance(node, VINode) and node.express_vi is not None:
        return ExpressViSettings(configuration=configuration_text(node.express_vi))
    if isinstance(node, GraphPrimitiveNode) and is_border_node(graph, node):
        pair = graph.get_poser_uid(node.id)
        return BorderNodeSettings(
            side=border_side(node, graph.get_graph_node(node.parent or "")),
            pair=None if pair is None else UidText(pair),
            stored_class=(
                None
                if border_node_name(node) is not None
                else NameText(node.node_type or "")
            ),
        )
    if isinstance(node, GraphPrimitiveNode) and node.ext_func is not None:
        return _call_library_settings(node.ext_func)
    if isinstance(node, SharedVariableNode):
        return SharedVariableSettings(
            path=node.library.network_path if node.library is not None else None
        )
    if _is_unhandled_function_gn(graph, node):
        return FunctionSettings(stored_class=NameText(node.node_type or ""))
    if isinstance(node, GraphPrimitiveNode) and not is_property and not is_invoke:
        if node.unit is not None:
            return FunctionSettings(unit_label=node.unit)
        if node.operation is None:
            return None
        modes = {mode.value: mode for mode in CompoundMode}
        return FunctionSettings(mode=modes.get(node.operation, CompoundMode.UNREAD))
    return None


def _instance_kind_gn(
    graph: InMemoryVIGraph,
    node: AnyGraphNode,
    *,
    is_property: bool,
    is_invoke: bool,
) -> NetlistInstanceKind:
    """The §7 node-kind keyword for ``node`` (see ``NetlistInstanceKind``) --
    off the ``GraphNode`` SUBCLASS (and the property/invoke discriminators
    ``_build_instance_gn`` already computes from ``node.properties``/
    ``node.method_name``), never off ``qualified_name`` (set even for a
    plain primitive)."""
    if isinstance(node, VINode):
        if node.express_vi is not None:
            return NetlistInstanceKind.EXPRESS_VI
        return NetlistInstanceKind.SUBVI
    if is_reference_constant(node):
        return NetlistInstanceKind.VI_SERVER_REFERENCE
    if is_property:
        return NetlistInstanceKind.PROPERTY_NODE
    if is_invoke:
        return NetlistInstanceKind.INVOKE_NODE
    if is_border_node(graph, node):
        return NetlistInstanceKind.BORDER_NODE
    if isinstance(node, GraphPrimitiveNode) and node.ext_func is not None:
        return NetlistInstanceKind.CALL_LIBRARY
    if node.node_type == NODE_CLASS_EVENT_DATA_NODE:
        structure = graph.get_graph_node(node.parent or "")
        if isinstance(structure, EventStructureNode) and (
            node.id in structure.filter_node_uids
        ):
            return NetlistInstanceKind.EVENT_FILTER_NODE
        return NetlistInstanceKind.EVENT_DATA_NODE
    if isinstance(node, FormulaNode) and node.node_type == NODE_CLASS_EXPRESSION:
        return NetlistInstanceKind.EXPRESSION_NODE
    for node_type, kind in _NETLIST_INSTANCE_KIND_BY_NODE_TYPE.items():
        if isinstance(node, node_type):
            return kind
    return NetlistInstanceKind.FUNCTION


def _build_instance_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: AnyGraphNode,
    build_ctx: _GraphBuildCtx,
) -> NetlistInstance:
    """Build the ``NetlistInstance`` for a leaf/instance node. Reached only
    for genuine leaf/instance nodes -- ``_build_items_gn`` dispatches Feedback
    Node masters/slaves to ``_build_feedback_gn``/dissolution before this is
    ever called, so a Feedback Node is never mistaken for a plain primitive
    here.

    Phase A: keeps EVERY terminal -- wired or not -- per lvnet §3/§4 (an
    unwired input carries its type's faithful ``default`` instead of a
    driver; see ``NetlistTerminalBinding``), in index order. Deliberately does
    NOT drop a dead ``Void`` pane slot HERE -- ``netlist_to_dict`` filters back down to
    wired-only input bindings at its own read site (see the module's
    Phase A docstring note there); ``render_lvnet`` is the one consumer
    that drops a Void binding (by its own ``type`` field, at render
    time -- see ``_is_void_type``) and shows an unwired one.
    """
    uid = uid_of(node.id)
    name = _display_name_gn(node)
    if (
        isinstance(node, GraphPrimitiveNode)
        and is_border_node(graph, node)
        and border_node_name(node) is None
    ):
        name = UNMAPPED_BORDER_NODE_NAME
    elif isinstance(node, GraphPrimitiveNode) and node.ext_func is not None:
        name = node.ext_func.function
    elif _is_unhandled_function_gn(graph, node):
        name = UNMAPPED_NAME
    occurrence = build_ctx.occurrence_by_uid.get(uid)
    terminals = sorted(graph.enriched_terminals(node, vi_name), key=lambda t: t.index)
    timed = build_ctx.timed_owners.get(node.id)
    inputs: list[NetlistTerminalBinding] = []
    for t in terminals:
        if t.direction != "input":
            continue
        # A data node's hidden Timing terminal is joined to its structure by
        # ownership, never by a written wire.
        net = (
            None
            if timed is not None and t.hidden
            else _border_aware_input_ref_gn(graph, ctx, vi_name, build_ctx, node, t)
        )
        # A call's unwired ``Void`` terminal is a pane slot the calling VI records no
        # parameter for: it has no name and the bare default of its type, not those
        # of the callee's file (which a stale call may use at that slot).
        unused = isinstance(node, VINode) and net is None and is_void_slot(t.lv_type)
        inputs.append(
            NetlistTerminalBinding(
                name=None if unused else _terminal_display_name(t) or None,
                type=t.type_descriptor() or "?",
                net=net,
                default=(
                    None
                    if net is not None or t.hidden
                    else _data_node_default(node, timed, t)
                    or instance_default(graph, node, t, name)
                ),
                inverted=t.inverted,
                lv_type=t.lv_type,
                index=t.index,
                path=t.field_path,
                hidden=t.hidden,
            )
        )
    outputs = [
        NetlistOutput(
            net=_term_ref(uid, t),
            type=t.type_descriptor() or "?",
            lv_type=t.lv_type,
            read=not (timed is not None and t.hidden)
            and (
                any(
                    e.terminal_id not in build_ctx.unreadable_local_terminals
                    for e in graph.outgoing_edges(t.id)
                )
                or border_output_leaves(graph, node, t)
            ),
            hidden=t.hidden,
        )
        for t in terminals
        if t.direction == "output"
    ]
    is_property = isinstance(node, GraphPrimitiveNode) and bool(node.properties)
    is_invoke = (
        isinstance(node, GraphPrimitiveNode)
        and not is_property
        and bool(node.method_name)
    )
    settings = _instance_settings_gn(
        graph, node, is_property=is_property, is_invoke=is_invoke, timed=timed
    )
    object_name: str | None = None
    method_name: str | None = None
    properties: list[NetlistPropertyAccess] = []
    object_method_id: str | None = None
    method_code: int | None = None
    if is_property:
        assert isinstance(node, GraphPrimitiveNode)
        object_name = (node.object_name or "").strip() or None
        object_method_id = node.object_method_id or None
        properties = _build_property_accesses_gn(graph, ctx, vi_name, build_ctx, node)
    elif is_invoke:
        assert isinstance(node, GraphPrimitiveNode)
        object_name = (node.object_name or "").strip() or None
        object_method_id = node.object_method_id or None
        method_name = (node.method_name or "").strip() or None
        method_code = node.method_code
    kind = _instance_kind_gn(graph, node, is_property=is_property, is_invoke=is_invoke)
    roles = (
        object_and_rows(terminals)
        if node.node_type in OBJECT_ROW_NODE_CLASSES
        else None
    )
    # Only a subVI call has an identity of its own (the callee's qualified name);
    # every other kind is known by its name.
    qualified_name = (
        (graph.call_qualified_name(node) or node.name)
        if isinstance(node, VINode)
        else name
    )
    return NetlistInstance(
        uid=uid,
        name=name,
        occurrence=occurrence,
        inputs=inputs,
        outputs=outputs,
        kind=kind,
        settings=settings,
        object_name=object_name,
        object_method_id=object_method_id,
        method_code=method_code,
        method_name=method_name,
        qualified_name=qualified_name,
        properties=properties,
        global_vi=(
            node.global_vi.qualified_name
            if isinstance(node, GlobalVariableNode)
            else None
        ),
        access=(
            ("write" if node.is_write else "read")
            if isinstance(node, GlobalVariableNode | SharedVariableNode)
            else None
        ),
        library=(
            node.library.qualified_name
            if isinstance(node, SharedVariableNode) and node.library is not None
            else None
        ),
        library_unreadable=(
            node.library_unreadable if isinstance(node, SharedVariableNode) else None
        ),
        reference=_reference_gn(graph, ctx, node),
        script=node.script if isinstance(node, FormulaNode) else None,
        label=node.label,
        label_visible=node.label is not None and node.label_visible,
        caption=node.caption,
        primitive_id=(
            node.prim_id
            if kind == NetlistInstanceKind.FUNCTION
            and isinstance(node, GraphPrimitiveNode)
            else None
        ),
        options=(
            decode_options(node.prim_id, node.obj_flags)
            if kind == NetlistInstanceKind.FUNCTION
            and isinstance(node, GraphPrimitiveNode)
            else {}
        ),
        polymorphic=(
            graph.polymorphic_qualified_name(node) if isinstance(node, VINode) else None
        ),
        pattern=node.connector_pattern_id if isinstance(node, VINode) else None,
        object_terminals=() if roles is None else roles[0],
        row_terminals=() if roles is None else roles[1],
    )


def _border_aware_input_ref_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    build_ctx: _GraphBuildCtx,
    node: AnyGraphNode,
    terminal: Terminal,
) -> NetRef | None:
    """The net driving an input terminal. A border node's input with no wire of its
    own is fed by what feeds the structure's port that carries the same data."""
    net = _input_ref_gn(graph, ctx, vi_name, build_ctx, terminal)
    if net is not None or not is_border_node(graph, node):
        return net
    port = structure_port_of(graph.get_graph_node(node.parent or ""), terminal)
    return None if port is None else _input_ref_gn(graph, ctx, vi_name, build_ctx, port)


def _shared_control_labels(ctx: VIContext) -> frozenset[str]:
    """The labels more than one control or indicator of the VI has."""
    labels = Counter(
        t.name or direction
        for direction, terminals in (
            ("input", (*ctx.inputs, *ctx.off_pane_inputs)),
            ("output", (*ctx.outputs, *ctx.off_pane_outputs)),
        )
        for t in terminals
    )
    return frozenset(name for name, n in labels.items() if n > 1)


def _reference_gn(
    graph: InMemoryVIGraph, ctx: VIContext, node: AnyGraphNode
) -> ReferenceTarget | None:
    """What a Control Reference constant references, or the control a Local Variable
    reads or writes; ``None`` for every other node. A Local Variable names its control
    by label, and by terminal uid only when another control or indicator has the label
    (the same rule the text writes it by)."""
    shared = _shared_control_labels(ctx)
    if is_reference_constant(node):
        return reference_target(graph, node, shared)
    if isinstance(node, GraphPrimitiveNode) and node.bound_control_uid:
        bound = graph.bound_terminal(node)
        if bound is None or not bound.name:
            return ReferenceTarget(ReferenceTargetKind.UNKNOWN)
        return ReferenceTarget(
            ReferenceTargetKind.CONTROL,
            ControlRef(
                name=bound.name,
                terminal_uid=uid_of(bound.id) if bound.name in shared else None,
                front_panel_uid=shared_front_panel_uid(bound, bound.name, shared),
            ),
        )
    if isinstance(node, LocalVariableNode):
        return variable_target(graph, node, shared_labels=shared)
    return None


def _build_feedback_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: AnyGraphNode,
    build_ctx: _GraphBuildCtx,
) -> NetlistFeedback:
    """Build the ``NetlistFeedback`` body item for a Feedback Node master --
    ``graph.get_feedback_info`` supplies the partner uid and delay, and the
    linked write (slave) side is fetched via ``graph.get_graph_node``."""
    fb = graph.get_feedback_info(node.id)
    assert fb is not None
    _, partner_uid, delay = fb

    init_term = next((t for t in node.terminals if t.direction == "input"), None)
    out_term = next((t for t in node.terminals if t.direction == "output"), None)
    # An initializer moved onto the loop's border is wired to that tunnel's outer
    # face, not to the node.
    border = graph.get_feedback_init_tunnel(node.id)
    init_id = border[0] if border is not None else None
    initializer_on = (
        uid_of(graph.terminal_node_id(border[0])) if border is not None else None
    )
    if init_term is not None:
        init_id = init_term.id
    init = _resolve_or_default_gn(
        graph, ctx, vi_name, build_ctx, init_id, init_term, out_term
    )

    recur: NetRef | None = None
    slave = graph.get_graph_node(partner_uid) if partner_uid else None
    if slave is not None:
        recur_term = next((t for t in slave.terminals if t.direction == "input"), None)
        if recur_term is not None:
            recur = _resolve_source_gn(graph, ctx, vi_name, recur_term.id, build_ctx)

    return NetlistFeedback(
        uid=uid_of(node.id),
        init=init,
        recur=recur,
        settings=FeedbackSettings(
            delay=delay,
            label=node.label,
            label_visible=node.label_visible if node.label is not None else None,
            caption=node.caption,
        ),
        lv_type=out_term.lv_type if out_term is not None else None,
        initializer_on=initializer_on,
    )


def _resolve_op_nodes_gn(graph: InMemoryVIGraph, uids: list[str]) -> list[AnyGraphNode]:
    """Resolve ``uids`` to typed graph nodes, keeping only the graph-native
    netlist builder's "real node" kinds (``_GRAPH_NETLIST_NODE_KINDS`` --
    excludes constants/labels), in the given order, widened here
    (netlist-only) to also keep a local-variable node."""
    nodes: list[AnyGraphNode] = []
    for uid in uids:
        node = graph.get_graph_node(uid)
        if node is not None and (
            _graph_node_to_op_kind(node) in _GRAPH_NETLIST_NODE_KINDS
        ):
            nodes.append(node)
    return nodes


def _top_level_nodes_gn(graph: InMemoryVIGraph, vi_name: str) -> list[AnyGraphNode]:
    """Top-level nodes in dataflow order -- ``graph.top_level_nodes`` is the
    shared tree-walk helper (``OperationsMixin``) every generator uses,
    reused directly rather than duplicating its ``get_operation_order``-based
    walk here. ``extra_kinds=("local_variable",)`` widens ONLY this call's
    own top-level scan -- codegen's default call keeps seeing none, so a
    top-level local-variable read/write joins the SAME dataflow-topological
    sort as every other node (a read orders before its consumer via the
    real wire edge between them) instead of being dropped before ordering
    even starts."""
    return graph.top_level_nodes(vi_name, extra_kinds=("local_variable",))


def _body_nodes_gn(
    graph: InMemoryVIGraph, vi_name: str, node: AnyGraphNode
) -> list[AnyGraphNode]:
    """``graph.child_nodes`` -- the shared tree-walk helper -- widened the
    same way ``_top_level_nodes_gn`` widens ``top_level_nodes``, so a
    top-level-style local-variable node nested in a structure is kept too."""
    return graph.child_nodes(node.id, vi_name, extra_kinds=("local_variable",))


def _frame_child_uids_gn(
    graph: InMemoryVIGraph,
    node: AnyGraphNode,
    frame: CaseFrame | SequenceFrame | EventFrame,
    position: int,
) -> list[str]:
    """RAW child uids of ``node`` belonging to ONE frame (matching each
    child's own ``.frame`` attribute against :func:`frame_key`),
    unsorted/unfiltered-by-kind. Split out of ``_frame_nodes_gn`` so
    ``_build_items_gn``'s constant-line extraction
    (``_constant_line_items_gn``) can find a constant child the SAME way
    an instance child is found, without ``_resolve_op_nodes_gn``'s
    ``_OPERATION_KINDS`` gate dropping it first."""
    key = frame_key(frame, position)
    return [
        uid
        for uid in node.children
        if (child := graph.get_graph_node(uid)) is not None and child.frame == key
    ]


def _frame_nodes_gn(
    graph: InMemoryVIGraph,
    vi_name: str,
    node: AnyGraphNode,
    frame: CaseFrame | SequenceFrame | EventFrame,
    position: int,
) -> list[AnyGraphNode]:
    """The nodes belonging to ONE frame: ``node.children`` filtered to this
    frame's key (matching each child's own ``.frame`` attribute against
    :func:`frame_key`), then dataflow-sorted exactly like ``_body_nodes_gn``.
    """
    child_uids = _frame_child_uids_gn(graph, node, frame, position)
    if not child_uids:
        return []
    sorted_uids = graph._sort_inner_uids(child_uids, vi_name)  # noqa: SLF001
    return _resolve_op_nodes_gn(graph, sorted_uids)


def _walk_flat_nodes_gn(
    graph: InMemoryVIGraph, vi_name: str, nodes: list[AnyGraphNode]
) -> list[AnyGraphNode]:
    """Flatten ``nodes`` into a single depth-first list: frame-structures
    recurse per-frame, an In-Place Element Structure recurses into its
    "regular" children only, and everything else recurses into its
    (dataflow-sorted) children."""
    flat: list[AnyGraphNode] = []
    for node in nodes:
        flat.append(node)
        if isinstance(node, _FRAME_STRUCTURE_TYPES):
            for i, frame in enumerate(node.frames):
                flat.extend(
                    _walk_flat_nodes_gn(
                        graph, vi_name, _frame_nodes_gn(graph, vi_name, node, frame, i)
                    )
                )
        elif isinstance(node, InPlaceNode):
            flat.extend(
                _walk_flat_nodes_gn(
                    graph, vi_name, _body_nodes_gn(graph, vi_name, node)
                )
            )
        elif node.children:
            flat.extend(
                _walk_flat_nodes_gn(
                    graph, vi_name, _body_nodes_gn(graph, vi_name, node)
                )
            )
    return flat


def _walk_flat_gn(graph: InMemoryVIGraph, vi_name: str) -> list[AnyGraphNode]:
    return _walk_flat_nodes_gn(graph, vi_name, _top_level_nodes_gn(graph, vi_name))


_OCCURRENCE_EXCLUDED_TYPES = _STRUCTURE_NODE_TYPES


def _assign_occurrences_gn(
    graph: InMemoryVIGraph, flat: list[AnyGraphNode]
) -> dict[str, int]:
    """Assign an ``#n`` occurrence tag to each instance whose display name
    repeats among the flat node list (§9), in source order. Excludes
    structures and Feedback Node masters/slaves, which never take one."""
    insts = [
        node
        for node in flat
        if not isinstance(node, _OCCURRENCE_EXCLUDED_TYPES)
        and not (
            isinstance(node, GraphPrimitiveNode)
            and graph.get_feedback_info(node.id) is not None
        )
    ]
    names = [_display_name_gn(node) for node in insts]
    counts = Counter(names)

    occurrence_by_uid: dict[str, int] = {}
    running: dict[str, int] = {}
    for node, name in zip(insts, names, strict=True):
        if counts[name] > 1:
            running[name] = running.get(name, 0) + 1
            occurrence_by_uid[uid_of(node.id)] = running[name]
    return occurrence_by_uid


def _build_constant_gn(node: ConstantNode) -> NetlistConstant:
    """A constant with its own line (lvnet §10.1), see
    ``_constant_line_items_gn``. Its ``value`` is the same decoded value
    ``_resolve_source_gn``'s inline-literal branch holds."""
    type_desc = node.lv_type.type_descriptor() if node.lv_type else "?"
    return NetlistConstant(
        uid=uid_of(node.id),
        label=node.label_text,
        label_visible=node.label_visible,
        type=type_desc,
        value=constant_model_value(node),
        terse_type=(
            node.lv_type.type_descriptor(expand_named=False) if node.lv_type else None
        ),
        lv_type=node.lv_type,
        display_format=node.display_format,
        unit_label=node.unit_label,
        unit_label_visible=node.unit_label_visible,
    )


def _constant_line_items_gn(
    graph: InMemoryVIGraph,
    child_uids: list[str] | tuple[str, ...],
) -> list[NetlistConstant]:
    """Every ``ConstantNode`` directly among ``child_uids`` that has a line of its
    own (``needs_constant_line``: a shown label, or more than one wire), in their
    given (``GraphNode.children``, already ``_node_order_key``) order -- placed
    FIRST in the owning scope's body: a constant has no dataflow dependency of its
    own, so a stable "declared first" position is natural and deterministic (see
    ``_build_items_gn``). Any other constant stays inline where it is used (see
    ``_resolve_source_gn``)."""
    result: list[NetlistConstant] = []
    for uid in child_uids:
        child = graph.get_graph_node(uid)
        if (
            isinstance(child, ConstantNode)
            and not is_static_vi_reference(child)
            and needs_constant_line(
                child.label_text,
                child.label_visible,
                len(graph.outgoing_edges(child.id)),
            )
        ):
            result.append(_build_constant_gn(child))
    return result


# A Static VI Reference is a ``vi-server-reference`` node, named like the
# Control Reference constant it shares the kind with.
_STATIC_VI_REFERENCE_NAME = get_display_name(NODE_CLASS_CTL_REF_CONST)


def _reference_type_text(ref: StaticVIReferenceNode) -> str:
    """The type a Static VI Reference's output stores, as the node line writes it."""
    return ref.lv_type.type_descriptor() if ref.lv_type else "?"


def _static_vi_reference_items_gn(
    graph: InMemoryVIGraph,
    child_uids: list[str] | tuple[str, ...],
) -> list[NetlistInstance]:
    """A ``vi-server-reference`` node for every Static VI Reference directly among
    ``child_uids`` (spec §7): one output, the reference."""
    nodes: list[NetlistInstance] = []
    for uid in child_uids:
        child = graph.get_graph_node(uid)
        if isinstance(child, StaticVIReferenceNode):
            node_uid = uid_of(child.id)
            nodes.append(
                NetlistInstance(
                    uid=node_uid,
                    name=_STATIC_VI_REFERENCE_NAME,
                    occurrence=None,
                    inputs=[],
                    outputs=[
                        NetlistOutput(
                            net=NodeTerminal(
                                node_uid=node_uid,
                                name=_STATIC_VI_REFERENCE_NAME,
                                index=0,
                            ),
                            type=_reference_type_text(child),
                            lv_type=child.lv_type,
                            read=True,
                        )
                    ],
                    kind=NetlistInstanceKind.VI_SERVER_REFERENCE,
                    qualified_name=_STATIC_VI_REFERENCE_NAME,
                    reference=ReferenceTarget(
                        ReferenceTargetKind.STATIC_VI, vi=str(child.value)
                    ),
                )
            )
    return nodes


def _free_label_items_gn(
    graph: InMemoryVIGraph,
    child_uids: list[str] | tuple[str, ...],
) -> list[NetlistInstance]:
    """A ``free-label`` node for every free label directly among ``child_uids``, in
    their given order (spec §7): non-executing text, no terminals."""
    labels: list[NetlistInstance] = []
    for uid in child_uids:
        child = graph.get_graph_node(uid)
        if isinstance(child, LabelNode):
            name = get_display_name(FREE_LABEL_CLASS)
            labels.append(
                NetlistInstance(
                    uid=uid_of(child.id),
                    name=name,
                    occurrence=None,
                    inputs=[],
                    outputs=[],
                    kind=NetlistInstanceKind.FREE_LABEL,
                    qualified_name=name,
                    script=child.text,
                )
            )
    return labels


def _build_case_outputs_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: CaseStructureNode,
    build_ctx: _GraphBuildCtx,
    case_uid: str,
    selector: NetRef | None,
    frames: list[NetlistFrame],
) -> list[GammaMerge]:
    """Build one ``GammaMerge`` per case output tunnel, with one
    ``GammaCase`` per frame (the source that tunnel resolves to when that
    frame runs)."""
    outers = output_tunnel_outers(node)
    gammas: list[GammaMerge] = []
    for k, outer in enumerate(outers):
        cases: list[GammaCase] = []
        for i, (raw_frame, nl_frame) in enumerate(
            zip(node.frames, frames, strict=True)
        ):
            key = frame_key(raw_frame, i)
            inner = next(
                (
                    t
                    for t in node.terminals
                    if isinstance(t, TunnelTerminal)
                    and t.boundary == "inner"
                    and t.paired_id == outer.id
                    and t.frame == key
                ),
                None,
            )
            source = _resolve_or_default_gn(
                graph,
                ctx,
                vi_name,
                build_ctx,
                inner.id if inner is not None else None,
                inner,
                outer,
            )
            cases.append(
                GammaCase(frame_key=nl_frame.output_key, source=source, position=i)
            )
        gammas.append(
            GammaMerge(
                net=StructureTerminal(case_uid, BorderKind.CASE_OUTPUT, k),
                selector=selector,
                cases=cases,
            )
        )
    return gammas


def case_selector_type_gn(node: CaseStructureNode) -> tuple[LVType | None, bool]:
    """A case structure's selector type and whether it is an error cluster --
    the two facts every frame label is worked out from."""
    lv_type = None
    if node.selector_terminal:
        for t in node.terminals:
            if t.id == node.selector_terminal:
                lv_type = t.lv_type
                break
    return lv_type, bool(lv_type and _is_error_cluster(lv_type))


def case_frame_label_gn(node: CaseStructureNode, frame: CaseFrame) -> str:
    """One case frame's label, by the structure's selector type -- the text
    lvnet and JSON show for that frame."""
    lv_type, is_error = case_selector_type_gn(node)
    return _selector_label(frame, lv_type, is_error)


def _build_case_scope_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: CaseStructureNode,
    build_ctx: _GraphBuildCtx,
) -> NetlistScope:
    """Build the ``NetlistScope`` for a case structure: one frame per case,
    plus the case output (gamma) merges."""
    selector = _selector_ref_gn(graph, ctx, vi_name, build_ctx, node.selector_terminal)
    passthrough = _has_output_tunnel_gn(node)
    lv_type, is_error = case_selector_type_gn(node)
    entries = [case_entries(frame, lv_type, is_error) for frame in node.frames]
    frames = [
        NetlistFrame(
            label=_selector_label(frame, lv_type, is_error),
            value=case_value_text(entries[i]),
            is_default=frame.is_default,
            values=entries[i],
            body=_build_items_gn(
                graph,
                ctx,
                vi_name,
                _frame_nodes_gn(graph, vi_name, node, frame, i),
                build_ctx,
                owner_children=_frame_child_uids_gn(graph, node, frame, i),
                placement=(node.id, frame_key(frame, i)),
            ),
            passthrough=passthrough,
        )
        for i, frame in enumerate(node.frames)
    ]
    case_uid = uid_of(node.id)
    outputs: list[ScopeOutput] = [
        *_build_case_outputs_gn(
            graph, ctx, vi_name, node, build_ctx, case_uid, selector, frames
        ),
    ]
    wires = _wires_gn(graph, ctx, vi_name, build_ctx)
    return NetlistScope(
        uid=uid_of(node.id),
        kind="case",
        frames=frames,
        outputs=outputs,
        settings=CaseSettings(case_insensitive=node.case_insensitive),
        terminals=[
            *build_selector_terminal(wires, node),
            *build_tunnel_terminals(wires, node),
        ],
    )


def _wires_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    build_ctx: _GraphBuildCtx,
) -> StructureWires:
    """The wire lookups a structure's border builders (``netlist_structure_io``)
    use."""
    return StructureWires(
        wire=lambda tid: _resolve_source_gn(graph, ctx, vi_name, tid, build_ctx),
        wire_or_default=lambda tid, inner, outer: _resolve_or_default_gn(
            graph, ctx, vi_name, build_ctx, tid, inner, outer
        ),
        has_reader=lambda tid: bool(graph.outgoing_edges(tid)),
        source_node=lambda tid: next(
            (e.node_id for e in graph.incoming_edges(tid)), None
        ),
    )


def _build_disabled_scope_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: DisableStructureNode,
    build_ctx: _GraphBuildCtx,
) -> NetlistScope:
    """Build the ``NetlistScope`` for a Diagram/Conditional/Type-
    Specialization Disable structure: one frame per disable branch. A Conditional
    Disable frame is its condition (the default frame has none); the others are
    their index."""
    passthrough = _has_output_tunnel_gn(node)
    conditional = node.kind is DisableStructureKind.CONDITIONAL
    frames = [
        NetlistFrame(
            label=str(frame.selector_value),
            value=(frame.condition or "") if conditional else str(i),
            is_default=conditional and frame.condition is None,
            active=frame.is_default,
            body=_build_items_gn(
                graph,
                ctx,
                vi_name,
                _frame_nodes_gn(graph, vi_name, node, frame, i),
                build_ctx,
                owner_children=_frame_child_uids_gn(graph, node, frame, i),
                placement=(node.id, frame_key(frame, i)),
            ),
            passthrough=passthrough,
        )
        for i, frame in enumerate(node.frames)
    ]
    wires = _wires_gn(graph, ctx, vi_name, build_ctx)
    return NetlistScope(
        uid=uid_of(node.id),
        kind="disabled",
        frames=frames,
        disable_kind=node.kind,
        terminals=build_tunnel_terminals(wires, node),
        outputs=build_gamma_outputs(wires, node, frames),
    )


def _build_event_scope_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: EventStructureNode,
    build_ctx: _GraphBuildCtx,
) -> NetlistScope:
    """Build the ``NetlistScope`` for an Event structure: one frame per
    event case."""
    passthrough = _has_output_tunnel_gn(node)
    controls = (*ctx.inputs, *ctx.off_pane_inputs, *ctx.outputs, *ctx.off_pane_outputs)
    frames = [
        NetlistFrame(
            label=frame.event_label,
            value=str(frame.index),
            is_default=False,
            events=[netlist_event(e, controls, uid_of) for e in frame.events],
            body=_build_items_gn(
                graph,
                ctx,
                vi_name,
                _frame_nodes_gn(graph, vi_name, node, frame, i),
                build_ctx,
                owner_children=_frame_child_uids_gn(graph, node, frame, i),
                placement=(node.id, frame_key(frame, i)),
            ),
            passthrough=passthrough,
        )
        for i, frame in enumerate(node.frames)
    ]
    wires = _wires_gn(graph, ctx, vi_name, build_ctx)
    return NetlistScope(
        uid=uid_of(node.id),
        kind="event",
        frames=frames,
        terminals=[
            *build_event_terminals(wires, node),
            *build_tunnel_terminals(wires, node),
        ],
        outputs=build_event_outputs(wires, node, frames),
    )


def _build_sequence_scope_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: SequenceNode,
    build_ctx: _GraphBuildCtx,
) -> NetlistScope:
    """Build the ``NetlistScope`` for a Sequence structure: one frame per
    sequence frame, in index order."""
    frames = [
        NetlistFrame(
            label=str(frame.index),
            value=str(frame.index),
            is_default=False,
            body=_build_items_gn(
                graph,
                ctx,
                vi_name,
                _frame_nodes_gn(graph, vi_name, node, frame, i),
                build_ctx,
                owner_children=_frame_child_uids_gn(graph, node, frame, i),
                placement=(node.id, frame_key(frame, i)),
            ),
            passthrough=False,
        )
        for i, frame in enumerate(node.frames)
    ]
    seq_uid = uid_of(node.id)
    drives: list[SequenceLocalDrive | SequenceLocalUnreadable] = []
    for k, link in enumerate(node.sequence_locals):
        if link.unreadable is not None and link.unreadable_frame is not None:
            drives.append(
                SequenceLocalUnreadable(
                    net=StructureTerminal(seq_uid, BorderKind.SEQUENCE_LOCAL, k),
                    frame=frames[link.unreadable_frame].value,
                    reason=link.unreadable,
                    position=link.unreadable_frame,
                )
            )
            continue
        if link.write_terminal is None or link.write_frame is None:
            continue
        value = _resolve_source_gn(graph, ctx, vi_name, link.write_terminal, build_ctx)
        if value is not None:
            drives.append(
                SequenceLocalDrive(
                    net=StructureTerminal(seq_uid, BorderKind.SEQUENCE_LOCAL, k),
                    frame=frames[link.write_frame].value,
                    value=value,
                    position=link.write_frame,
                )
            )
    wires = _wires_gn(graph, ctx, vi_name, build_ctx)
    return NetlistScope(
        uid=seq_uid,
        kind="sequence",
        frames=frames,
        outputs=[*drives, *build_frame_output_drives(wires, node, frames)],
        sequence_kind=node.sequence_kind,
        terminals=[
            *build_timing_terminal(node),
            *build_tunnel_terminals(wires, node),
            *build_sequence_local_terminals(
                node, graph.get_terminal, {d.net: d.position for d in drives}
            ),
        ],
    )


def _build_loop_shift_registers_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: LoopNode,
    build_ctx: _GraphBuildCtx,
    loop_uid: str,
) -> list[MuMerge]:
    """Build one ``MuMerge`` per shift register on a loop: the source wired into
    its right terminal."""
    merges: list[MuMerge] = []
    for k, (_lefts, rsr) in enumerate(_loop_shift_register_groups_gn(node)):
        recur = (
            _resolve_source_gn(graph, ctx, vi_name, rsr.inner_terminal_uid, build_ctx)
            if rsr is not None
            else None
        )
        merges.append(
            MuMerge(
                net=StructureTerminal(loop_uid, BorderKind.SHIFT_REGISTER, k),
                recur=recur,
            )
        )
    return merges


def _build_loop_outputs_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: LoopNode,
    build_ctx: _GraphBuildCtx,
    loop_uid: str,
    term_by_id: dict[str, Terminal],
) -> list[EtaMerge]:
    """Build one ``EtaMerge`` per loop output tunnel."""
    tunnels = _tunnels_from_terminals_gn(node.terminals)
    tunnel_by_outer = {
        t.outer_terminal_uid: t for t in tunnels if t.tunnel_type == "lpTun"
    }
    outers = output_tunnel_outers(node)
    merges: list[EtaMerge] = []
    for k, outer in enumerate(outers):
        tunnel = tunnel_by_outer[outer.id]
        inner_t = term_by_id.get(tunnel.inner_terminal_uid)
        value = _resolve_or_default_gn(
            graph, ctx, vi_name, build_ctx, tunnel.inner_terminal_uid, inner_t, outer
        )
        merges.append(
            EtaMerge(
                net=StructureTerminal(loop_uid, BorderKind.LOOP_OUTPUT, k),
                value=value,
                condition=_selector_ref_gn(
                    graph, ctx, vi_name, build_ctx, tunnel.condition_terminal_uid
                ),
            )
        )
    return merges


def _loop_condition_mode_gn(node: LoopNode) -> LoopCondition | None:
    """How the loop's conditional terminal reads its Boolean: every While Loop
    has one; a For Loop has one only when it shows a conditional terminal (the
    heap's ``loopTestDCO``, whose terminal is ``stop_condition_terminal``)."""
    if node.loop_type is LoopKind.FOR and node.stop_condition_terminal is None:
        return None
    if node.stop_condition_inverted:
        return LoopCondition.CONTINUE_IF_TRUE
    return LoopCondition.STOP_IF_TRUE


def _loop_settings_gn(
    node: LoopNode,
) -> ForLoopSettings | WhileLoopSettings | TimedLoopSettings:
    """The ``stop`` setting of a loop with a conditional terminal, and a For
    Loop's parallel-iteration options."""
    stop = _loop_condition_mode_gn(node)
    if node.loop_type is LoopKind.WHILE:
        assert stop is not None
        return WhileLoopSettings(stop=stop)
    if node.loop_type is LoopKind.TIMED:
        assert stop is not None
        return TimedLoopSettings(stop=stop)
    return ForLoopSettings(
        stop=stop,
        parallel=node.parallel,
        parallel_instances=node.parallel_static_workers,
    )


def _build_loop_scope_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: LoopNode,
    build_ctx: _GraphBuildCtx,
) -> NetlistScope:
    """Build the ``NetlistScope`` for a For/While loop: its single implicit
    body frame, plus its shift-register (mu) and output-tunnel (eta)
    merges."""
    kind = {LoopKind.FOR: "for", LoopKind.WHILE: "while", LoopKind.TIMED: "timed"}[
        node.loop_type
    ]
    settings = _loop_settings_gn(node)
    condition = (
        _selector_ref_gn(graph, ctx, vi_name, build_ctx, node.stop_condition_terminal)
        if settings.stop is not None
        else None
    )
    body = _build_items_gn(
        graph,
        ctx,
        vi_name,
        _body_nodes_gn(graph, vi_name, node),
        build_ctx,
        owner_children=node.children,
        placement=(node.id, None),
    )
    frame = NetlistFrame(
        label="",
        value="",
        is_default=False,
        body=body,
        passthrough=_has_output_tunnel_gn(node),
    )
    loop_uid = uid_of(node.id)
    wires = _wires_gn(graph, ctx, vi_name, build_ctx)
    outputs: list[ScopeOutput] = [
        *_build_loop_shift_registers_gn(graph, ctx, vi_name, node, build_ctx, loop_uid),
        *_build_loop_outputs_gn(
            graph,
            ctx,
            vi_name,
            node,
            build_ctx,
            loop_uid,
            {t.id: t for t in node.terminals},
        ),
    ]
    return NetlistScope(
        uid=loop_uid,
        kind=kind,
        frames=[frame],
        settings=settings,
        terminals=[
            *build_timing_terminal(node),
            *build_loop_head_terminals(
                wires, node, conditional=settings.stop is not None
            ),
            *build_tunnel_terminals(wires, node),
            *build_shift_register_terminals(
                wires, node, _loop_shift_register_groups_gn(node)
            ),
        ],
        condition=condition,
        outputs=outputs,
    )


def _build_inplace_scope_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: InPlaceNode,
    build_ctx: _GraphBuildCtx,
) -> NetlistScope:
    """An In Place Element Structure -- a scope with a single implicit body
    (like a loop, NOT a per-frame family), whose body is its children, the
    border nodes (Unbundle/Bundle Elements, Array Index/Replace, ...) included
    as ``border-node`` instances. Its output ports (the
    ``decomposeRecomposeTunnel`` and the In-Place-In/Out-Element ports) are NOT
    emitted as their own items here: a downstream reader of one of the IPES's
    OUTPUT ports resolves straight to the structure-scoped
    ``in-place-element#<uid>::out<k>`` net (``_is_inplace_output_gn`` in
    ``_resolve_source_gn``), the same "the net's identity belongs to the
    STRUCTURE" rule the frame-only families apply to their own output tunnels.
    Faithful + round-trippable, NOT execution-worthy: an IPES has no headless
    Python analogue (it is transparent -- mutable references), so this projects
    its structure/containment without inventing decompose/recompose semantics
    the model does not carry."""
    body = _build_items_gn(
        graph,
        ctx,
        vi_name,
        _body_nodes_gn(graph, vi_name, node),
        build_ctx,
        owner_children=node.children,
        placement=(node.id, None),
    )
    frame = NetlistFrame(
        label="",
        value="",
        is_default=False,
        body=body,
        passthrough=_has_output_tunnel_gn(node),
    )
    wires = _wires_gn(graph, ctx, vi_name, build_ctx)
    outers = _inplace_output_outers_gn(node)

    def inner_source(outer: Terminal) -> NetRef | None:
        inner = inner_faces(node, outer)
        if inner:
            return wires.wire(inner[0].id)
        face = border_terminal_of_port(graph, node, outer)
        return None if face is None else _term_ref(uid_of(face[0].id), face[1])

    return NetlistScope(
        uid=uid_of(node.id),
        kind="inplace",
        frames=[frame],
        terminals=build_in_place_terminals(uid_of(node.id), outers),
        outputs=[*build_in_place_output_drives(uid_of(node.id), outers, inner_source)],
    )


def _build_items_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    nodes: list[AnyGraphNode],
    build_ctx: _GraphBuildCtx,
    owner_children: list[str] | tuple[str, ...] = (),
    placement: PlacementKey | None = None,
) -> list[NetlistItem]:
    """Build the body items (instances, scopes, feedback nodes, constants with a
    line of their own) for one container -- a VI's top level or a structure's
    frame.

    ``owner_children`` is this SAME scope's raw (unfiltered-by-kind) child
    uid list -- ``nodes`` has already been filtered to
    ``_GRAPH_NETLIST_NODE_KINDS`` (see ``_resolve_op_nodes_gn``), which drops
    a ``ConstantNode`` entirely, so a constant with a line of its own (lvnet
    §10.1) can only be found from the RAW list. Every one among
    ``owner_children`` is placed FIRST (see ``_constant_line_items_gn``); it
    defaults to ``()``, meaning "no constants here".

    ``placement`` names the structure body being built: the controls read in
    it come first and the drive lines of the indicators it holds come last. The
    VI's own diagram passes none."""
    placed = (
        build_ctx.placements.take(placement)
        if placement is not None
        else PlacedTerminals()
    )
    items: list[NetlistItem] = [
        *placed.reads,
        *_constant_line_items_gn(graph, owner_children),
        *_free_label_items_gn(graph, owner_children),
        *_static_vi_reference_items_gn(graph, owner_children),
    ]
    for node in nodes:
        if isinstance(node, CaseStructureNode):
            items.append(_build_case_scope_gn(graph, ctx, vi_name, node, build_ctx))
        elif isinstance(node, DisableStructureNode):
            items.append(_build_disabled_scope_gn(graph, ctx, vi_name, node, build_ctx))
        elif isinstance(node, EventStructureNode):
            items.append(_build_event_scope_gn(graph, ctx, vi_name, node, build_ctx))
        elif isinstance(node, LoopNode):
            items.append(_build_loop_scope_gn(graph, ctx, vi_name, node, build_ctx))
        elif isinstance(node, SequenceNode):
            items.append(_build_sequence_scope_gn(graph, ctx, vi_name, node, build_ctx))
        elif isinstance(node, InPlaceNode):
            # An In Place Element Structure becomes its OWN scope (kind
            # ``"inplace"``), with its regular children as the nested body --
            # NOT a flat instance followed by its inner nodes hoisted up as
            # siblings (which lost the containment and left a ``# TODO(lvnet)``
            # placeholder). See ``_build_inplace_scope_gn``.
            items.append(_build_inplace_scope_gn(graph, ctx, vi_name, node, build_ctx))
        elif (
            isinstance(node, GraphPrimitiveNode)
            and (fb := graph.get_feedback_info(node.id)) is not None
        ):
            # The MASTER becomes one ``fb{k}`` mu item; the SLAVE is dissolved
            # (its written value is captured as the master's ``recur`` in
            # ``_build_feedback_gn``).
            if fb[0]:
                items.append(_build_feedback_gn(graph, ctx, vi_name, node, build_ctx))
        else:
            items.append(_build_instance_gn(graph, ctx, vi_name, node, build_ctx))
    items.extend(placed.drives)
    return items


def _is_subvi_call_gn(node: AnyGraphNode) -> bool:
    """True when ``node`` is a genuine SubVI CALL. Every ``VINode``
    reached by the flat walk is inherently a SubVI CALL (``node.id !=
    node.vi_path``) -- the VI's own definition node is never part of it (see
    ``_owning_node_gn``/``get_operation_order``)."""
    return isinstance(node, VINode) and bool(node.name)


def _is_primitive_component_gn(graph: InMemoryVIGraph, node: AnyGraphNode) -> bool:
    """True when ``node`` becomes its own declared component: a plain
    primitive, NEVER a property/invoke node, and NEVER a Feedback Node."""
    return (
        isinstance(node, GraphPrimitiveNode)
        and not node.properties
        and not node.method_name
        and graph.get_feedback_info(node.id) is None
    )


def _component_identity_gn(node: AnyGraphNode) -> tuple[object, ...]:
    """A primitive's component-identity key -- keyed off
    ``PrimitiveNode.prim_id``, distinguishing e.g. an And from an Or
    cpdArith so they never collide as the same declared component."""
    prim_res_id = node.prim_id if isinstance(node, GraphPrimitiveNode) else None
    operation = node.operation if isinstance(node, GraphPrimitiveNode) else None
    return (node.node_type or "unknown", prim_res_id, operation)


def _synthesize_ports_gn(
    terminals: list[Terminal],
) -> tuple[list[ComponentPort], list[ComponentPort]]:
    """Build a component's declared input/output port lists from its
    terminals, sorted by pane index -- takes the
    terminal list directly (rather than a node) so a SubVI-call fallback can
    pass ``graph.enriched_terminals``'s CALLEE-enriched names, same as
    ``_build_instance_gn``."""
    ins: list[ComponentPort] = []
    outs: list[ComponentPort] = []
    for t in sorted(terminals, key=lambda t: t.index):
        port = ComponentPort(
            name=_component_terminal_name(t),
            type=t.lv_type.type_descriptor() if t.lv_type else "Any",
        )
        (ins if t.direction == "input" else outs).append(port)
    return ins, outs


def _dedupe_primitive_group_gn(
    instances: list[tuple[AnyGraphNode, list[ComponentPort], list[ComponentPort]]],
) -> list[NetlistComponent]:
    """Collapse a group of instances sharing one component identity into its
    declared ``NetlistComponent``(s) -- one per distinct typed port
    signature, disambiguated by a `` (n)`` suffix when a polymorphic
    primitive genuinely has more than one signature within the group."""
    by_signature: dict[
        str, tuple[AnyGraphNode, list[ComponentPort], list[ComponentPort]]
    ] = {}
    order: list[str] = []
    for node, ins, outs in instances:
        sig = _port_signature(ins, outs)
        if sig not in by_signature:
            by_signature[sig] = (node, ins, outs)
            order.append(sig)

    if len(order) == 1:
        node, ins, outs = by_signature[order[0]]
        return [NetlistComponent(name=_display_name_gn(node), inputs=ins, outputs=outs)]

    result: list[NetlistComponent] = []
    for i, sig in enumerate(order, start=1):
        node, ins, outs = by_signature[sig]
        base = _display_name_gn(node)
        name = base if i == 1 else f"{base} ({i})"
        result.append(NetlistComponent(name=name, inputs=ins, outputs=outs))
    return result


def _build_components_gn(
    graph: InMemoryVIGraph, vi_name: str, flat: list[AnyGraphNode]
) -> list[NetlistComponent]:
    """Build the module's declared ``NetlistComponent`` list: one entry per
    distinct subVI or primitive/nMux/cpdArith component actually used,
    grouped by component identity and deduped by typed port signature."""
    subvi_order: list[str] = []
    # The calls of one identity by the file whose pane each shows: the saved
    # instances of one ``.vim`` are one identity and, each with its own types, can
    # differ in ports.
    subvi_reps: dict[str, dict[str | None, VINode]] = {}
    groups: dict[
        tuple[object, ...],
        list[tuple[AnyGraphNode, list[ComponentPort], list[ComponentPort]]],
    ] = {}

    for node in flat:
        if isinstance(node, _STRUCTURE_NODE_TYPES):
            continue
        if _is_subvi_call_gn(node):
            assert isinstance(node, VINode)
            # A call's identity is the VI it calls; two files that carry one
            # qualified name are two components.
            identity = node.named_key or node.qualified_name or node.name
            assert identity is not None
            if identity not in subvi_reps:
                subvi_order.append(identity)
            subvi_reps.setdefault(identity, {}).setdefault(node.interface_key, node)
            continue
        if not _is_primitive_component_gn(graph, node):
            continue
        ins, outs = _synthesize_ports_gn(node.terminals)
        key = _component_identity_gn(node)
        groups.setdefault(key, []).append((node, ins, outs))

    components: list[NetlistComponent] = []
    for identity in subvi_order:
        signatures: set[str] = set()
        for rep in subvi_reps[identity].values():
            key = graph.call_qualified_name(rep) or rep.name
            assert key is not None
            ports = _subvi_ports(graph, rep)
            if ports is not None and (ports[0] or ports[1]):
                ins, outs = ports
            else:
                ins, outs = _synthesize_ports_gn(
                    [
                        t
                        for t in graph.enriched_terminals(rep, vi_name)
                        if _is_real_terminal(t)
                    ]
                )
            signature = _port_signature(ins, outs)
            if signature in signatures:
                continue
            signatures.add(signature)
            components.append(NetlistComponent(name=key, inputs=ins, outputs=outs))
    for instances in groups.values():
        components.extend(_dedupe_primitive_group_gn(instances))

    _disambiguate_cross_group_names(components)
    components.sort(key=lambda c: c.name)
    return components


def _dependency_interface(
    graph: InMemoryVIGraph, kind: DependencyKind, dep_key: str
) -> list[ConnectorPaneTerminal]:
    """The §7a verbose-only inline interface for one ``uses:`` entry: a
    ``subVI`` dependency's OWN connector-pane terminals (inputs then outputs),
    read from the VI loaded under exactly ``dep_key``
    (``InMemoryVIGraph.pane_terminals``: no name resolution, so a stub never
    matches another VI of the same file name) and projected through
    ``_pane_terminal``, the helper ``build_netlist_from_graph`` uses for
    ``module.connector_pane``.

    ``class``/``typedef`` dependencies get no interface (a connector pane is a
    VI-only concept), and neither does a ``subVI`` dependency not loaded under
    its key (a stub): ``[]``, never fabricated.
    """
    if kind != DependencyKind.SUBVI:
        return []
    inputs = graph.pane_terminals(dep_key, TerminalDirection.INPUT)
    outputs = graph.pane_terminals(dep_key, TerminalDirection.OUTPUT)
    return [_interface_terminal(_pane_terminal(t, "input")) for t in inputs] + [
        _interface_terminal(_pane_terminal(t, "output")) for t in outputs
    ]


def _interface_terminal(pane: ConnectorPaneTerminal) -> ConnectorPaneTerminal:
    """What a caller sees of a callee's connector-pane terminal (spec §7a): its
    name, slot, type, requirement and default; the control's caption, class,
    starting state, uids and description are the callee's own and stay in its
    file."""
    return ConnectorPaneTerminal(
        name=pane.name,
        type=pane.type,
        direction=pane.direction,
        index=pane.index,
        wiring_requirement=pane.wiring_requirement,
        default=pane.default,
        lv_type=pane.lv_type,
    )


def _dependency_kind_for(
    qualified: str, source_hint: DependencyKind | None = None
) -> DependencyKind:
    """The §7 ``uses:`` kind word for one dependency's fully-qualified
    identity. The file extension is authoritative WHEN PRESENT (``.vi`` /
    ``.vim`` / ``.vit`` / ``.ctl`` / ``.lvclass``); otherwise the kind comes from
    ``source_hint`` --
    which of the VI's own dependency TABLES the qname was drawn from (its
    SubVI call table vs its referenced-type map), the real data-driven
    classification rather than a filename guess. Some genuine dependencies
    carry no extension in their recorded qname (an external/library function
    such as ``IMAQ AVI2 Close``); a called dependency with neither an
    extension nor a hint is a SubVI (the only kind reached by a call), never
    an error."""
    leaf = qualified.rsplit(":", 1)[-1]
    if is_vi_file(leaf):
        return DependencyKind.SUBVI
    if leaf.endswith(".ctl"):
        return DependencyKind.TYPEDEF
    if leaf.endswith(".lvclass"):
        return DependencyKind.CLASS
    return source_hint if source_hint is not None else DependencyKind.SUBVI


def _build_dependency_manifest(
    graph: InMemoryVIGraph, vi_name: str, *, dependency_hashes: bool = False
) -> list[NetlistDependency]:
    """The lvnet §7a ``uses:`` manifest: every external file this VI directly
    depends on (subVI calls, referenced classes, referenced typedefs) -- read
    ENTIRELY from the resolved dependency graph, never a re-parse. Direct deps
    come from ``graph.get_vi_dependencies`` (the path-keyed ``_dep_graph``
    successors the loader already resolved, #26); each dep's on-disk path from
    ``graph._dependency_file_path`` (loaded / absent-stub / pseudo-root cases
    all handled); its qualified name from its own dep node's ``qname`` (the
    name the loaded file gives itself, or a stub's recorded name); its
    interface from the graph. Empty only when the VI has no dependencies --
    never a guess, never a filesystem re-resolution. ``dependency_hashes`` adds
    the SHA-256 of each found file.
    """
    assemblies = [
        NetlistDependency(
            kind=DependencyKind.ASSEMBLY, qualified=a.qualified, path=None
        )
        for a in graph.get_dotnet_assemblies(vi_name).assemblies
    ] + [
        NetlistDependency(
            kind=DependencyKind.ASSEMBLY, qualified="", path=None, unreadable=reason
        )
        for reason in graph.get_dotnet_assemblies(vi_name).unreadable
    ]
    dep_keys = graph.get_vi_dependencies(vi_name)
    if not dep_keys:
        return assemblies

    # The files this VI's variable nodes refer to -- a Global VI through its global
    # variable nodes, a project library through its Shared Variable nodes -- by
    # dependency key, with the kind and the qualified name those nodes spell (the
    # same text their ``global-variable`` / ``shared-variable`` lines carry). A
    # variables-only library owns none of the VIs beside it, so it qualifies none.
    variable_dep_by_key: dict[str, tuple[DependencyKind, str]] = {}
    for n in graph.iter_nodes(vi_name):
        if isinstance(n, GlobalVariableNode):
            global_key = graph.global_vi_key(n)
            if global_key is not None:
                variable_dep_by_key[global_key] = (
                    DependencyKind.GLOBAL,
                    n.global_vi.qualified_name,
                )
        elif isinstance(n, SharedVariableNode) and n.library is not None:
            library_key = graph.shared_variable_library_key(n)
            if library_key is not None:
                variable_dep_by_key[library_key] = (
                    DependencyKind.SHARED_VARIABLE_LIBRARY,
                    n.library.qualified_name,
                )

    patterns = entry_patterns(graph, vi_name)
    saved = saved_copy_calls(graph, vi_name)
    manifest: list[NetlistDependency] = []
    seen: set[str] = set()
    for key in dep_keys:
        node = graph._dep_graph.nodes.get(key, {})
        resolved = graph._dependency_file_path(key)
        stored = dependency_path(graph, key, vi_name)
        # A variable node's file is named as the node spells it; any other
        # dependency by its own record: a loaded file by its own name (a VI by
        # its LIBN chain and file name, a class or library by its file), a stub
        # by the name its caller records for it.
        variable = variable_dep_by_key.get(key)
        qname = (
            variable[1]
            if variable is not None
            else node.get("qname")
            or (resolved.name if resolved is not None else Path(key).name)
        )
        if qname in seen:
            continue
        seen.add(qname)
        sha256 = (
            dependency_sha256(graph, key, resolved)
            if dependency_hashes and resolved is not None and not stored.missing
            else None
        )
        if variable is not None:
            manifest.append(
                NetlistDependency(
                    kind=variable[0],
                    qualified=qname,
                    path=stored.stored,
                    missing=stored.missing,
                    found=stored.found,
                    sha256=sha256,
                )
            )
            continue

        nt = node.get("node_type")
        hint: DependencyKind | None = None
        if nt == NodeType.TYPEDEF:
            hint = DependencyKind.TYPEDEF
        elif nt in (NodeType.LIBRARY, NodeType.CLASS):
            hint = DependencyKind.CLASS
        elif nt == NodeType.VI or (resolved is not None and is_vi_file(resolved)):
            hint = DependencyKind.SUBVI
        kind = _dependency_kind_for(qname, hint)
        # A ``.vim`` the calls run through their saved copies is shown once for
        # each copy that differs (pane and accepted frames).
        panes = [key]
        copies = saved.by_file.get(key) or saved.by_name.get(qname)
        if copies:
            panes = [*copies, *([key] if key in saved.as_file else [])]
        shown: set[tuple[object, ...]] = set()
        for pane in panes:
            entry = NetlistDependency(
                kind=kind,
                qualified=qname,
                path=stored.stored,
                missing=stored.missing,
                found=stored.found,
                sha256=sha256,
                strict=graph.typedef_status(key) is TypedefStatus.STRICT_TYPEDEF,
                interface=_dependency_interface(graph, kind, pane),
                pattern=patterns.get(qname) if kind is DependencyKind.SUBVI else None,
                type_specializations=copy_type_specializations(graph, pane)
                if pane != key
                else [],
            )
            if _manifest_order(entry)[2:] not in shown:
                shown.add(_manifest_order(entry)[2:])
                manifest.append(entry)
    return sorted([*manifest, *assemblies], key=_manifest_order)


def _manifest_order(dep: NetlistDependency) -> tuple[object, ...]:
    """The order of ``uses:`` entries: by identity, then (the copies of one
    ``.vim``) by pane and accepted frames, so equal text is never reordered."""
    return (
        dep.qualified,
        dep.unreadable or "",
        tuple((t.direction, t.name, t.type) for t in dep.interface),
        tuple((s.frame, s.uid) for s in dep.type_specializations),
    )


def _boundary_output(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    t: Terminal,
    build_ctx: _GraphBuildCtx,
) -> BoundaryOutput:
    """A front-panel indicator and the net driving it (``source`` is None
    when nothing drives it)."""
    return BoundaryOutput(
        name=t.name or "output",
        type_descriptor=t.lv_type.type_descriptor() if t.lv_type else "Any",
        lv_type=t.lv_type,
        source=_resolve_source_gn(graph, ctx, vi_name, t.id, build_ctx),
        caption=_fp_caption(t)[0],
        caption_visible=_fp_caption(t)[1],
        terminal_uid=_fp_terminal_uid(t),
        front_panel_uid=_fp_front_panel_uid(t),
    )


def build_netlist_from_graph(
    graph: InMemoryVIGraph, vi_name: str, *, dependency_hashes: bool = False
) -> NetlistModule:
    """Walk a VI's ``GraphNode`` graph directly into a ``NetlistModule`` IR:
    same IR, same net names, same byte-for-byte text/JSON output.

    The netlist *body* is built by walking the graph nodes directly. Facets
    (inputs/outputs/constants/connector pattern/properties/health) come from
    ``get_vi_context``. ``dependency_hashes`` adds each dependency's SHA-256.
    """
    ctx = graph.get_vi_context(vi_name)

    flat = _walk_flat_gn(graph, vi_name)

    build_ctx = _GraphBuildCtx(
        occurrence_by_uid=_assign_occurrences_gn(graph, flat),
        const_by_id={c.id: c for c in ctx.constants},
        placements=FrontPanelPlacements(),
        unreadable_local_terminals=_unreadable_local_terminals_gn(flat),
        shared_labels=_shared_control_labels(ctx),
        timed_owners=timed_owners(flat),
    )
    check_timing_chain(graph, build_ctx.timed_owners)

    # A control or indicator is on the connector pane when the file records its slot
    # (the text's ``@<k>``); one with no recorded slot is off the pane.
    on_pane_inputs = [t for t in ctx.inputs if t.index is not None]
    on_pane_outputs = [t for t in ctx.outputs if t.index is not None]
    off_pane_input_terminals = [
        *(t for t in ctx.inputs if t.index is None),
        *ctx.off_pane_inputs,
    ]
    off_pane_output_terminals = [
        *(t for t in ctx.outputs if t.index is None),
        *ctx.off_pane_outputs,
    ]
    inputs = [
        NetlistBoundaryInput(
            name=t.name or "input",
            type_descriptor=t.lv_type.type_descriptor() if t.lv_type else "Any",
            lv_type=t.lv_type,
            caption=_fp_caption(t)[0],
            caption_visible=_fp_caption(t)[1],
            terminal_uid=_fp_terminal_uid(t),
        )
        for t in on_pane_inputs
    ]
    outputs = [
        _boundary_output(graph, ctx, vi_name, t, build_ctx) for t in on_pane_outputs
    ]
    # An off-pane indicator gets a drive line when something drives it, or
    # when its label is shared with another off-pane indicator (then every
    # holder of the label is listed, in row order, so a drive line maps to
    # exactly one row).
    label_counts = Counter(t.name or "output" for t in off_pane_output_terminals)
    off_pane_pairs = [
        (t, out)
        for t in off_pane_output_terminals
        if (out := _boundary_output(graph, ctx, vi_name, t, build_ctx)).source
        is not None
        or label_counts[out.name] > 1
    ]
    off_pane_outputs = [out for _, out in off_pane_pairs]

    # A control or indicator whose terminal sits inside a structure is a line
    # of that structure's body, not of the diagram (see ``FrontPanelPlacements``).
    for t in (*ctx.inputs, *ctx.off_pane_inputs):
        build_ctx.placements.add_control(t)
    for t, out in (*zip(on_pane_outputs, outputs, strict=True), *off_pane_pairs):
        build_ctx.placements.add_indicator(t, out)

    # On-pane terminals first (unchanged order/identity -- `@<index>` rows),
    # THEN every off-pane front-panel control/indicator (no recorded connector-pane
    # slot: `is_public=False`, `VIContext.off_pane_inputs`/`off_pane_outputs`, or a
    # control the file records no slot for),
    # inputs before outputs in both groups. `reconstruct_module`
    # (lvnet_reconstruct.py) keys "is this on-pane?" off
    # `ConnectorPaneTerminal.index is None`, so ordering here only affects
    # display, never round-trip identity.
    connector_pane = ConnectorPane(
        pattern_id=ctx.connector_pattern_id,
        terminals=[_pane_terminal(t, "input", own=True) for t in on_pane_inputs]
        + [_pane_terminal(t, "output", own=True) for t in on_pane_outputs]
        + [
            _pane_terminal(t, "input", off_pane=True, own=True)
            for t in off_pane_input_terminals
        ]
        + [
            _pane_terminal(t, "output", off_pane=True, own=True)
            for t in off_pane_output_terminals
        ],
    )

    vi_def_node = graph.get_graph_node(vi_name)
    top_level_children = vi_def_node.children if vi_def_node is not None else []
    body = _build_items_gn(
        graph,
        ctx,
        vi_name,
        _top_level_nodes_gn(graph, vi_name),
        build_ctx,
        owner_children=top_level_children,
    )
    build_ctx.placements.check_all_claimed()
    components = _build_components_gn(graph, vi_name, flat)
    dependencies = _build_dependency_manifest(
        graph, vi_name, dependency_hashes=dependency_hashes
    )

    return NetlistModule(
        vi_name=vi_name,
        inputs=inputs,
        outputs=outputs,
        off_pane_outputs=off_pane_outputs,
        body=body,
        components=components,
        properties=ctx.properties,
        health=ctx.health,
        tags=graph.get_vi_tags(vi_name),
        class_context=_build_class_context(graph, vi_name),
        connector_pane=connector_pane,
        dependencies=dependencies,
        language=ctx.language,
        text_encoding=labview_text_encoding(ctx.language),
        description=ctx.description,
        panes=named_panes(body, ctx.panes),
        front_panel_labels=list(ctx.front_panel_labels),
    )


# ============================================================
# index_module
# ============================================================
#
# Not part of either text renderer's call graph -- used only by ``diff.py``
# to look up a changed node/structure's full instance/scope by uid.


def index_module(
    module: NetlistModule,
) -> tuple[dict[str, NetlistInstance], dict[str, NetlistScope]]:
    """Walk the IR tree, keyed by ``.uid`` -- for the diff renderer to look
    up a changed node/structure's full instance/scope by the SAME uid the
    UID-keyed ``ChangeMap`` (``diff.py``) uses."""
    instances: dict[str, NetlistInstance] = {}
    scopes: dict[str, NetlistScope] = {}

    def walk(items: list[NetlistItem]) -> None:
        for item in items:
            match item:
                case NetlistInstance():
                    instances[item.uid] = item
                case NetlistScope():
                    scopes[item.uid] = item
                    for frame in item.frames:
                        walk(frame.body)
                case NetlistFeedback():
                    # A Feedback Node is neither an instance nor a scope --
                    # not indexed here (diff tracks its uid via
                    # _walk_netlist_order for ordering only).
                    pass
                case NetlistConstant():
                    # Not indexed here either -- diff.py's use of this index
                    # predates Phase A's constant promotion.
                    pass
                case NetlistIndicatorDrive() | NetlistControlRead():
                    pass

    walk(module.body)
    return instances, scopes
