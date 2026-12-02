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
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from lvkit.lv_type_codes import (
    COMPLEX_TYPE_NAMES,
    INTEGER_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    is_boolean_type_name,
    is_string_type_name,
)
from lvkit.vi_files import is_vi_file

from ..models import (
    MAP_ACCESS_NODE_TYPE,
    CaseFrame,
    EventFrame,
    FPTerminal,
    LVType,
    LVTypeKind,
    SequenceFrame,
    Terminal,
    TerminalDirection,
    Tunnel,
    TunnelTerminal,
    _is_error_cluster,
)
from ..parser.constants import (
    NODE_CLASS_EXPRESSION,
    TUNNEL_CLASS_EVENT_DYNAMIC,
    TUNNEL_CLASS_LMAX,
)
from ..parser.node_types import get_display_name
from .core import _OPERATION_KINDS, _graph_node_to_op_kind, _node_order_key, uid_of
from .dependency_path import dependency_path
from .interface_order import ordered_interface, requirement_state
from .lvnet_scalar import (
    string_text_of_literal,
)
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
    LocalVariableNode,
    LoopNode,
    SequenceLocalLink,
    SequenceNode,
    SharedVariableNode,
    VIContext,
    VINode,
    WireEnd,
)
from .models import (
    PrimitiveNode as GraphPrimitiveNode,
)
from .netlist_fp_placement import (
    FrontPanelPlacements,
    PlacedTerminals,
    PlacementKey,
)
from .netlist_models import (
    BoundaryOutput,
    CaseSettings,
    CompoundMode,
    ConnectorPane,
    ConnectorPaneTerminal,
    DefaultValue,
    DependencyKind,
    EtaMerge,
    FeedbackSettings,
    ForLoopSettings,
    FunctionSettings,
    GammaCase,
    GammaMerge,
    InPlaceBorderDrive,
    LoopCondition,
    MuMerge,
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
    NetlistTunnelInfo,
    NetRef,
    ScopeOutput,
    SequenceLocalDrive,
    SequenceLocalUnreadable,
    SharedVariableSettings,
    WhileLoopSettings,
)
from .netlist_structure_io import (
    FRAME_ONLY_NET_PREFIX,
    StructureWires,
    build_event_outputs,
    build_frame_output_drives,
    build_gamma_outputs,
    build_structure_inputs,
    frame_output_tunnel_outers,
    inner_faces,
    tunnel_type_of,
)
from .node_kinds import NodeType
from .op_walk import (
    ComponentPort,
    _const_value_str,
    _selector_label,
    _subvi_ports,
    _terminal_display_name,
    correlate_property_terminals,
    is_void_slot,
    selector_frame_values,
)
from .operations import frame_key
from .queries import ClassContext, collect_class_context
from .reference_target import is_reference_constant, reference_target
from .render_lvnet import (
    _lvnet_const_value_str,
    lvnet_literal_token,
    lvnet_named_stem,
)
from .saved_copy_dependencies import copy_type_specializations, saved_copy_calls
from .shift_registers import pair_by_position
from .type_default_value import holds_default_value
from .unwired_default import instance_default, pane_default

if TYPE_CHECKING:
    from .core import InMemoryVIGraph


def _default_type_label(const: Constant | ConstantNode) -> str | None:
    """The type label of a constant of a NAMED cluster type that holds that
    type's default value, else ``None``: terse lvnet writes ``(default <label>)``
    for it instead of every field's value."""
    lv_type = const.lv_type
    if (
        lv_type is None
        or lv_type.kind not in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF)
        or lvnet_named_stem(lv_type) is None
        or not holds_default_value(const.structured_value, lv_type)
    ):
        return None
    return lv_type.type_descriptor(expand_named=False)


def _default_literal(lv_type: LVType | None) -> str:
    """The faithful LabVIEW VALUE text an unwired case-output tunnel carries
    under "use default if unwired" -- LabVIEW's own runtime substitution,
    never a Python literal (``type_defaults.py``'s forms are codegen-only;
    per the clean-room LAW, a live/faithful surface like the netlist must
    never describe a VI as Python outside the code generator). Only the
    shapes actually observed feeding a case output tunnel are covered here;
    anything else renders the honest ``"?"`` rather than guess.
    """
    if lv_type is None:
        return "?"
    if lv_type.kind == LVTypeKind.PRIMITIVE:
        underlying = lv_type.underlying_type or ""
        if underlying in INTEGER_TYPE_NAMES:
            return "0"
        if underlying in REAL_FLOAT_TYPE_NAMES:
            return "0.0"
        if underlying in COMPLEX_TYPE_NAMES:
            return "0+0i"
        if is_boolean_type_name(underlying):
            return "False"
        if is_string_type_name(underlying):
            return '""'
        return "?"
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        if lv_type.values:
            return next(
                (name for name, ev in lv_type.values.items() if ev.value == 0),
                "0",
            )
        return "0"
    if lv_type.kind == LVTypeKind.ARRAY:
        return "[]"
    return "?"


def _type_default(lv_type: LVType | None) -> DefaultValue:
    label = lv_type.type_descriptor() if lv_type is not None else "?"
    return DefaultValue(
        literal=_default_literal(lv_type), type_descriptor=label, empty=True
    )


def _term_ref(
    node_name: str,
    occurrence: int | None,
    term: Terminal,
) -> NetRef:
    """Build a NetRef for a terminal OWNED by (produced at) ``node_name``.

    Naming rule: a terminal with a resolved display name uses that name as
    ``bare`` -- preferring ``display_name`` (the resolved-def terminal name;
    for an nMux/decompose LIST terminal this is the real LabVIEW field name,
    stamped once graph-wide by ``op_walk.stamp_nmux_lane_names`` at load time
    -- see ``construction.py``) over the codegen ``name``, over a meaningless
    numeric index. An unnamed terminal's ``bare`` is the only place a
    number-terminal shows (``Node[#n].idx``), fully qualified up front since a
    bare index alone would be meaningless.
    """
    label = _terminal_display_name(term)
    terminal = label or str(term.index)
    if label:
        bare = label
    else:
        tag = f"#{occurrence}" if occurrence else ""
        bare = f"{node_name}{tag}.{term.index}"
    return NetRef(node=node_name, terminal=terminal, occurrence=occurrence, bare=bare)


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


def _fp_caption(t: Terminal) -> tuple[str | None, bool]:
    """A front-panel terminal's ``(caption, caption_visible)``; a terminal that is
    not a front-panel control has none."""
    if isinstance(t, FPTerminal):
        return t.caption, t.caption_visible
    return None, False


def _pane_terminal(
    t: Terminal, direction: str, *, off_pane: bool = False
) -> ConnectorPaneTerminal:
    """One interface terminal -> its ``ConnectorPaneTerminal`` contract record.

    ``off_pane`` forces ``index=None`` for a front-panel control/indicator that
    is not on the connector pane (``is_public=False``); lvnet §3's off-pane row
    renders with no ``@`` at all (``render_lvnet._lvnet_pane_index_suffix``).
    """
    caption, caption_visible = _fp_caption(t)
    return ConnectorPaneTerminal(
        name=t.name or direction,
        # FAITHFUL label (family-word fallback when unresolved) -- same as
        # describe's ## Inputs/## Outputs, never the codegen "Any".
        type=t.type_label(),
        direction=direction,
        index=None if off_pane else t.index,
        wiring_requirement=requirement_state(t, direction),
        default=pane_default(t),
        lv_type=t.lv_type,
        caption=caption,
        caption_visible=caption_visible,
        starts_hidden=isinstance(t, FPTerminal) and bool(t.starts_hidden),
        enable_state=(t.enable_state or 0) if isinstance(t, FPTerminal) else 0,
        mechanical_action=(
            (t.mechanical_action or 0) if isinstance(t, FPTerminal) else 0
        ),
        terminal_uid=_fp_terminal_uid(t),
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
    ``_tunnel_net_name_gn``/``_mu_net_name_gn``), so no separate per-structure
    sequential counter is needed.

    ``constant_occurrence_by_uid`` is Phase A's own id space (lvnet
    ``NetlistConstant`` only): the ``#n`` disambiguator for a LABELED
    constant whose ``label`` repeats within the VI -- keyed by the
    constant's own FULL qualified id (matching ``const_by_id``'s key, NOT
    the trailing uid the other maps use), built once over ``ctx.constants``
    via ``_assign_constant_occurrences`` (see there).
    """

    occurrence_by_uid: dict[str, int]
    const_by_id: dict[str, Constant]
    feedback_id_by_uid: dict[str, int]
    constant_occurrence_by_uid: dict[str, int]
    # The front-panel terminals that sit inside a structure; filled once the
    # boundary terminals are built (see ``FrontPanelPlacements``).
    placements: FrontPanelPlacements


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
    """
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


def _case_output_tunnel_outers_gn(node: AnyGraphNode) -> list[Terminal]:
    """Every OUTER-boundary output tunnel terminal on a case structure --
    one per case output (gamma) merge."""
    return [
        t
        for t in node.terminals
        if isinstance(t, TunnelTerminal)
        and t.boundary == "outer"
        and t.direction == "output"
    ]


def _is_gamma_output_tunnel_gn(node: AnyGraphNode, term: Terminal) -> bool:
    """True when ``term`` is a case output tunnel genuinely fed by MORE THAN
    ONE frame (a real gamma merge, not a single-source hop-through) -- finds
    the ">1 paired inner" shape directly off ``node.terminals`` (inner
    tunnel terminals whose ``paired_id`` names this outer)."""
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
    return len(inners) > 1


def _loop_output_tunnel_outers_gn(node: AnyGraphNode) -> list[Terminal]:
    """Every OUTER-boundary output loop tunnel terminal on a loop -- one per
    loop output (eta) merge."""
    return [
        t
        for t in node.terminals
        if isinstance(t, TunnelTerminal)
        and t.tunnel_type == "lpTun"
        and t.boundary == "outer"
        and t.direction == "output"
    ]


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


def _loop_shift_register_pairs_gn(
    node: AnyGraphNode,
) -> list[tuple[Tunnel, Tunnel | None]]:
    """Every shift register on a loop, paired left (``lSR``) terminal with
    its matching right (``rSR``) terminal by position (``None`` when a
    left has no matching right)."""
    tunnels = _tunnels_from_terminals_gn(node.terminals)
    lsrs = [t for t in tunnels if t.tunnel_type == "lSR"]
    rsrs = [t for t in tunnels if t.tunnel_type == "rSR"]
    return pair_by_position(lsrs, rsrs)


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


def _tunnel_net_name_gn(
    node: AnyGraphNode,
    term: Terminal,
    outers_fn: Callable[[AnyGraphNode], list[Terminal]],
    prefix: str,
) -> str:
    """A tunnel merge's net name (``<prefix>_<uid>.out<k>``) -- the
    structure's own stable BD uid (``uid_of``, the SAME id
    ``NetlistScope.uid`` already uses) names the net directly."""
    uid = uid_of(node.id)
    outers = outers_fn(node)
    k = next(i for i, t in enumerate(outers) if t.id == term.id)
    return f"{prefix}_{uid}.out{k}"


def _gamma_net_name_gn(node: AnyGraphNode, term: Terminal) -> str:
    return _tunnel_net_name_gn(node, term, _case_output_tunnel_outers_gn, "case")


def _eta_net_name_gn(node: AnyGraphNode, term: Terminal) -> str:
    return _tunnel_net_name_gn(node, term, _loop_output_tunnel_outers_gn, "loop")


def _mu_net_name_gn(node: AnyGraphNode, term: Terminal) -> str:
    """Phase 3: ``loop_<uid>.shift<k>`` -- see ``_tunnel_net_name_gn``."""
    loop_uid = uid_of(node.id)
    pairs = _loop_shift_register_pairs_gn(node)
    k = next(
        i
        for i, (lsr, rsr) in enumerate(pairs)
        if lsr.inner_terminal_uid == term.id
        or (rsr is not None and rsr.outer_terminal_uid == term.id)
    )
    return f"loop_{loop_uid}.shift{k}"


def _is_loop_iteration_terminal_gn(node: AnyGraphNode, term: Terminal) -> bool:
    """True when ``term`` is a loop's iteration terminal ``i`` -- the loop's
    one output terminal that is not a tunnel, shift register or count
    terminal (the same terminal codegen binds to the Python loop index)."""
    return (
        isinstance(node, LoopNode)
        and term.direction == "output"
        and not isinstance(term, TunnelTerminal)
    )


def _loop_iteration_net_name_gn(node: AnyGraphNode) -> str:
    """``loop_<uid>.i`` -- a loop's iteration count, read inside its body."""
    return f"loop_{uid_of(node.id)}.i"


# Frame-only structures (sequence/disabled/event, ``_FRAME_STRUCTURE_TYPES``
# minus ``CaseStructureNode``) never carry their own ``GammaMerge``/
# ``EtaMerge`` model (``NetlistScope.outputs`` stays empty for these kinds --
# see its own docstring) -- but a consumer downstream of one of their output
# tunnels still needs a net name that recovers the STRUCTURE's identity, the
# same way ``case_<uid>.out<k>``/``loop_<uid>.out<k>`` do. The prefix is the
# structure's own ``NetlistScope.kind`` string verbatim (``sequence``/
# ``disabled``/``event``) -- unlike loop, which generalizes its two kinds
# (``for``/``while``) to one net-vocabulary word (``loop``), each of these
# three kinds already IS its own net-vocabulary word, so no such mapping is
# needed beyond the node-type -> kind-string lookup below.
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
    already apply uniformly to their own output tunnels (§ ``_tunnel_net_
    name_gn``), extended to the frame-only kinds that never got a merge
    model to carry it."""
    if type(node) not in FRAME_ONLY_NET_PREFIX:
        return False
    return (
        isinstance(term, TunnelTerminal)
        and term.boundary == "outer"
        and term.direction == "output"
        and term.tunnel_type != TUNNEL_CLASS_EVENT_DYNAMIC
    )


def _frame_net_name_gn(node: AnyGraphNode, term: Terminal) -> str:
    """``<prefix>_<uid>.out<k>`` for a frame-only structure's output tunnel
    -- see ``_tunnel_net_name_gn``; ``prefix`` is ``FRAME_ONLY_NET_PREFIX``'s
    lookup for ``node``'s own type."""
    prefix = FRAME_ONLY_NET_PREFIX[type(node)]
    return _tunnel_net_name_gn(node, term, frame_output_tunnel_outers, prefix)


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


def _sequence_local_net_name_gn(node: AnyGraphNode, terminal_id: str) -> str | None:
    """``sequence_<uid>.local<K>`` when ``terminal_id`` reads a sequence local
    (see :func:`sequence_local_read_gn`), else ``None``. The net's identity
    belongs to the structure, not to the frame that writes the value."""
    hit = sequence_local_read_gn(node, terminal_id)
    if hit is None:
        return None
    return f"sequence_{uid_of(node.id)}.local{hit[0]}"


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
    belongs to the STRUCTURE, named ``inplace_<uid>.out<k>``, not to whatever
    border element drives it)."""
    if not isinstance(node, InPlaceNode):
        return False
    return any(o.id == term.id for o in _inplace_output_outers_gn(node))


def _inplace_net_name_gn(node: AnyGraphNode, term: Terminal) -> str:
    """``inplace_<uid>.out<k>`` for an IPES external output port -- see
    ``_tunnel_net_name_gn`` (the SAME ``<prefix>_<uid>.out<k>`` shape
    case/loop/sequence use)."""
    return _tunnel_net_name_gn(node, term, _inplace_output_outers_gn, "inplace")


def _ipes_border_nodes_gn(
    graph: InMemoryVIGraph, node: InPlaceNode
) -> list[AnyGraphNode]:
    """The border nodes of an In Place Element structure (an Unbundle/Bundle
    Elements pair, or an Array Index/Replace pair), ordered by border pair
    (the pairing id shared by the two halves) and then by node uid."""
    borders = [
        child
        for uid in node.children
        if (child := graph.get_graph_node(uid)) is not None
        and _is_ipes_border_node_gn(graph, child)
    ]
    return sorted(
        borders,
        key=lambda n: (
            _node_order_key(graph.get_poser_uid(n.id) or ""),
            _node_order_key(n.id),
        ),
    )


def _ipes_border_terminals_gn(
    graph: InMemoryVIGraph, node: InPlaceNode, direction: str
) -> list[Terminal]:
    """Every terminal of an In Place Element structure's border nodes in
    ``direction`` -- ``"output"`` for the values the border nodes supply to
    the body, ``"input"`` for the values the body feeds back into them --
    ordered by border pair, then node, then terminal index. The position in
    this list is the ``k`` of the ``inplace_<uid>.get<k>`` /
    ``inplace_<uid>.put<k>`` net names, so a name depends only on the
    structure's border layout, never on which terminals are wired."""
    terminals: list[Terminal] = []
    for border in _ipes_border_nodes_gn(graph, node):
        terminals.extend(
            sorted(
                (t for t in border.terminals if t.direction == direction),
                key=lambda t: t.index,
            )
        )
    return terminals


def _inplace_border_read_net_gn(
    graph: InMemoryVIGraph, node_id: str, terminal_id: str
) -> str | None:
    """``inplace_<uid>.get<k>`` when ``terminal_id`` is an output of a border
    node (an Unbundle Elements element, an Array Index element), else
    ``None`` -- the structure-scoped net a reader inside the body resolves to
    (same ``<prefix>_<uid>.<name>`` shape as ``_inplace_net_name_gn``)."""
    border = graph.get_graph_node(node_id)
    if border is None or border.parent is None:
        return None
    if not _is_ipes_border_node_gn(graph, border):
        return None
    ipes = graph.get_graph_node(border.parent)
    if not isinstance(ipes, InPlaceNode):
        return None
    outputs = _ipes_border_terminals_gn(graph, ipes, "output")
    k = next((i for i, t in enumerate(outputs) if t.id == terminal_id), None)
    if k is None:
        return None
    return f"inplace_{uid_of(ipes.id)}.get{k}"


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


def _is_ipes_border_node_gn(graph: InMemoryVIGraph, node: AnyGraphNode) -> bool:
    """True when ``node`` is an In-Place-Element-Structure DECOMPOSE or
    RECOMPOSE border node (``graph.get_poser_uid`` set, and its own
    terminals carry list fields in only ONE direction; a poser_uid'd node
    with list terminals in BOTH directions, or none, is "regular", i.e.
    NOT a border node here).

    These border nodes sit on the structure's boundary, not its body, so a
    wire sourced there falls all the way through ``_resolve_source_gn`` to the
    raw ``uid.index`` structural fallback. Checked directly off the node's
    own terminals (no sibling/IPES context needed -- the classification is
    per-node)."""
    if not isinstance(node, GraphPrimitiveNode):
        return False
    if not graph.get_poser_uid(node.id):
        return False
    if node.node_type == MAP_ACCESS_NODE_TYPE:
        return True
    has_list_out = any(
        t.nmux_role == "list" and t.direction == "output" for t in node.terminals
    )
    has_list_in = any(
        t.nmux_role == "list" and t.direction == "input" for t in node.terminals
    )
    return (has_list_out and not has_list_in) or (has_list_in and not has_list_out)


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
    separate boundary-control check the caller falls through to), and
    excluding an IPES decompose/recompose border node (see
    ``_is_ipes_border_node_gn``; its outputs resolve through
    ``_inplace_border_read_net_gn``).
    """
    if node_id == vi_name:
        return None
    node = graph.get_graph_node(node_id)
    if node is None:
        return None
    if _graph_node_to_op_kind(node) not in _GRAPH_NETLIST_NODE_KINDS:
        return None
    if _is_ipes_border_node_gn(graph, node):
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


@dataclass(frozen=True)
class TracedSource:
    """Where a terminal's value really comes from, after hopping through
    structure tunnels. ``wire_end`` is the last wire end reached. At most one
    of the following says what it is: ``border`` (``owner`` is the structure
    or Feedback Node supplying the value, ``term`` its terminal), ``owner`` /
    ``term`` alone (a node's own terminal), ``element_net`` (an In Place
    Element border node), ``boundary`` (a VI front-panel input). With none of
    them set the source is a constant, or a node the graph does not model."""

    wire_end: WireEnd
    owner: AnyGraphNode | None = None
    term: Terminal | None = None
    border: StructureBorder | None = None
    element_net: str | None = None
    boundary: Terminal | None = None


def _border_of_gn(
    graph: InMemoryVIGraph, owner: AnyGraphNode, term: Terminal
) -> StructureBorder | None:
    """Which structure-border value ``term`` is, or ``None`` when it is an
    ordinary node terminal."""
    if _is_gamma_output_tunnel_gn(owner, term):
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


def _border_net_name_gn(
    border: StructureBorder,
    owner: AnyGraphNode,
    term: Terminal,
    build_ctx: _GraphBuildCtx,
) -> str:
    """The net name of a structure-border value."""
    match border:
        case StructureBorder.CASE_OUTPUT_TUNNEL:
            return _gamma_net_name_gn(owner, term)
        case StructureBorder.LOOP_OUTPUT_TUNNEL:
            return _eta_net_name_gn(owner, term)
        case StructureBorder.SHIFT_REGISTER:
            return _mu_net_name_gn(owner, term)
        case StructureBorder.ITERATION_TERMINAL:
            return _loop_iteration_net_name_gn(owner)
        case StructureBorder.FRAME_OUTPUT_TUNNEL:
            return _frame_net_name_gn(owner, term)
        case StructureBorder.EVENT_DYNAMIC:
            return f"event_{uid_of(owner.id)}.dynamic"
        case StructureBorder.SEQUENCE_LOCAL:
            local_net = _sequence_local_net_name_gn(owner, term.id)
            assert local_net is not None
            return local_net
        case StructureBorder.IN_PLACE_OUTPUT:
            return _inplace_net_name_gn(owner, term)
        case StructureBorder.FEEDBACK_NODE:
            return f"fb{build_ctx.feedback_id_by_uid[uid_of(owner.id)]}"


def trace_source_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    terminal_id: str,
) -> TracedSource | None:
    """Follow the wire feeding a terminal back to its real source, hopping
    through single-source structure tunnels. Resolves a wire's producing node
    via ``_owning_node_gn`` (``graph.get_graph_node``-backed) -- no
    precomputed node-tree index needed. ``None`` when nothing is wired."""
    seen: set[str] = set()
    tid = terminal_id
    while True:
        if tid in seen:
            return None
        seen.add(tid)

        sources = graph.incoming_edges(tid)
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
            border = _border_of_gn(graph, owner, term)
            if border is not None:
                return TracedSource(src, owner=owner, term=term, border=border)
            paired = _paired_tunnel_id_gn(term)
            if paired is not None and paired not in seen:
                tid = paired
                continue
            return TracedSource(src, owner=owner, term=term)

        element_net = _inplace_border_read_net_gn(graph, src.node_id, src.terminal_id)
        if element_net is not None:
            return TracedSource(src, element_net=element_net)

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
    """Resolve the net feeding a terminal (see :func:`trace_source_gn`)."""
    traced = trace_source_gn(graph, ctx, vi_name, terminal_id)
    if traced is None:
        return None
    src = traced.wire_end

    if traced.owner is not None and traced.term is not None:
        if traced.border is not None:
            name = _border_net_name_gn(
                traced.border, traced.owner, traced.term, build_ctx
            )
            return NetRef(node=None, terminal=name, occurrence=None, bare=name)
        node_name = _display_name_gn(traced.owner)
        occurrence = build_ctx.occurrence_by_uid.get(uid_of(traced.owner.id))
        # Tag this reference with its producer's own uid
        # (``NetRef.producer_uid``) so ``render_lvnet`` can resolve it
        # straight to the producer's ``<base>_<uid>`` handle via
        # ``_LvnetHandles.by_uid`` -- the SAME mechanism a labeled
        # constant already uses via ``constant_uid``. ``occurrence`` is the
        # producer's occurrence number; ``netlist_to_dict`` never reads
        # ``producer_uid``.
        return replace(
            _term_ref(node_name, occurrence, traced.term),
            producer_uid=uid_of(traced.owner.id),
        )

    if traced.element_net is not None:
        net = traced.element_net
        return NetRef(node=None, terminal=net, occurrence=None, bare=net)

    if traced.boundary is not None:
        # An unnamed control reads under the name its front-panel row gives it.
        bare = traced.boundary.name or traced.boundary.direction
        return NetRef(
            node=None,
            terminal=bare,
            occurrence=None,
            bare=bare,
            boundary=True,
            boundary_uid=uid_of(traced.boundary.id),
        )

    const = build_ctx.const_by_id.get(src.node_id)
    if const is not None:
        # ``bare``/``node``/``terminal`` hold the inlined literal VALUE,
        # which is what ``netlist_to_dict`` shows. ``constant_uid`` tags the
        # PRODUCER (the SAME trailing uid ``NetlistConstant.uid`` uses, not the full
        # qualified id -- see ``_build_constant_gn``) for
        # ``render_lvnet`` alone, which looks it up directly against its
        # own handle map (see ``_LvnetHandles.by_uid``/
        # ``_assign_lvnet_handles``) to decide whether to show the
        # inlined literal or the LABELED constant's own ``<handle>``
        # net name -- lvnet §10.1. ``lvnet_value`` is the SAME value,
        # escaped for lvnet's own grammar (``NetRef.lvnet_value``'s
        # docstring) -- ``render_lvnet`` prefers it; ``netlist_to_dict``
        # never reads it, so ``bare`` stays untouched.
        value_str = _const_value_str(const)
        return NetRef(
            node=None,
            terminal=value_str,
            occurrence=None,
            bare=value_str,
            constant_uid=uid_of(const.id),
            lvnet_value=_lvnet_const_value_str(const),
            default_type=_default_type_label(const),
        )

    node_name = src.name or uid_of(src.node_id)
    terminal = str(src.index) if src.index is not None else uid_of(src.terminal_id)
    return NetRef(
        node=node_name,
        terminal=terminal,
        occurrence=None,
        bare=f"{node_name}.{terminal}",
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
    name: str,
    occurrence: int | None,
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
    for prop, term in correlated:
        if term is None:
            continue
        prop_name = (prop.name or "").strip()
        if not prop_name:
            continue
        if term.direction == "output":
            net = _term_ref(name, occurrence, term)
            accesses.append(
                NetlistPropertyAccess(name=prop_name, direction="read", net=net)
            )
        else:
            net = _input_ref_gn(graph, ctx, vi_name, build_ctx, term)
            accesses.append(
                NetlistPropertyAccess(name=prop_name, direction="write", net=net)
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


def _ordered_real_terminals_gn(
    graph: InMemoryVIGraph, vi_name: str, node: AnyGraphNode
) -> list[Terminal]:
    """``graph.enriched_terminals``'s terminals, Void-filtered (see
    ``_is_real_terminal``) and reordered into the LabVIEW connector-pane's
    canonical reading order (``graph.interface_order.ordered_interface``) --
    inputs first, then outputs, each in its own canonical order.

    Required for a SubVI CALL: ``enriched_terminals`` carries the CALLEE's
    real parameter NAMES but stays in the CALL NODE's own raw physical
    pane-slot order, and a call node never carries its own
    ``connector_pattern_id`` (verified empirically -- always ``None``), so
    the CALLEE's own top-level VI definition's pattern must be fetched and
    applied instead. For every other node kind (primitive, constant, ...
    -- no connector-pane pattern), the existing terminal order already is
    the reading order and is returned unchanged.

    This is a PRESENTATION-only helper -- ``render_lvnet`` uses it to sort
    by ``NetlistTerminalBinding``/``NetlistOutput.pane_rank``; the STORED
    ``NetlistInstance.inputs``/``.outputs`` order (built from
    ``enriched_terminals`` directly, unreordered) never changes.
    """
    real = [t for t in graph.enriched_terminals(node, vi_name) if _is_real_terminal(t)]
    if not (isinstance(node, VINode) and node.id != node.vi_path and node.name):
        return real
    # The CALLEE is the VI the caller recorded for this call (``callee_key``),
    # never found by name: the bare filename ("run.vi") collides across every
    # same-named override in a dynamic-dispatch class hierarchy
    # (``node.vi_path`` is the CALLER's key, not the callee's).
    callee_key = graph.loaded_callee_key(node)
    callee = graph.get_graph_node(callee_key) if callee_key is not None else None
    pattern_id = callee.connector_pattern_id if isinstance(callee, VINode) else None
    ins = [t for t in real if t.direction == "input"]
    outs = [t for t in real if t.direction == "output"]
    return ordered_interface(ins, "input", pattern_id) + ordered_interface(
        outs, "output", pattern_id
    )


_NETLIST_INSTANCE_KIND_BY_NODE_TYPE: dict[type, NetlistInstanceKind] = {
    InPlaceNode: NetlistInstanceKind.IN_PLACE_ELEMENT,
    FormulaNode: NetlistInstanceKind.FORMULA_NODE,
    LocalVariableNode: NetlistInstanceKind.LOCAL_VARIABLE,
    GlobalVariableNode: NetlistInstanceKind.GLOBAL_VARIABLE,
    SharedVariableNode: NetlistInstanceKind.SHARED_VARIABLE,
}


def _instance_settings_gn(
    node: AnyGraphNode, *, is_property: bool, is_invoke: bool
) -> FunctionSettings | SharedVariableSettings | None:
    """The settings of a Compound Arithmetic node (its mode, ``None`` when the
    file's mode is not one lvkit reads) or a Shared Variable node (its network
    path); ``None`` for every other node."""
    if isinstance(node, SharedVariableNode):
        return SharedVariableSettings(
            path=node.library.network_path if node.library is not None else None
        )
    if isinstance(node, GraphPrimitiveNode) and not is_property and not is_invoke:
        if node.operation is None:
            return None
        modes = {mode.value: mode for mode in CompoundMode}
        return FunctionSettings(mode=modes.get(node.operation))
    return None


def _instance_kind_gn(
    node: AnyGraphNode, *, is_property: bool, is_invoke: bool
) -> NetlistInstanceKind:
    """The §7 node-kind keyword for ``node`` (see ``NetlistInstanceKind``) --
    off the ``GraphNode`` SUBCLASS (and the property/invoke discriminators
    ``_build_instance_gn`` already computes from ``node.properties``/
    ``node.method_name``), never off ``qualified_name`` (set even for a
    plain primitive)."""
    if isinstance(node, VINode):
        return NetlistInstanceKind.SUBVI
    if is_reference_constant(node):
        return NetlistInstanceKind.VI_SERVER_REFERENCE
    if is_property:
        return NetlistInstanceKind.PROPERTY_NODE
    if is_invoke:
        return NetlistInstanceKind.INVOKE_NODE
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
    driver; see ``NetlistTerminalBinding``). Deliberately does NOT drop a dead
    ``Void`` pane slot HERE (unlike ``_ordered_real_terminals_gn``, a
    presentation-only helper) -- ``netlist_to_dict`` filters back down to
    wired-only input bindings at its own read site (see the module's
    Phase A docstring note there); ``render_lvnet`` is the one consumer
    that drops a Void binding (by its own ``type`` field, at render
    time -- see ``_is_void_type``) and shows an unwired one.
    """
    uid = uid_of(node.id)
    name = _display_name_gn(node)
    occurrence = build_ctx.occurrence_by_uid.get(uid)
    terminals = graph.enriched_terminals(node, vi_name)
    pane_rank_by_id = {
        t.id: i for i, t in enumerate(_ordered_real_terminals_gn(graph, vi_name, node))
    }
    inputs = [
        NetlistTerminalBinding(
            terminal=_component_terminal_name(t),
            type=t.type_descriptor() or "?",
            net=(net := _input_ref_gn(graph, ctx, vi_name, build_ctx, t)),
            default=None if net is not None else instance_default(graph, node, t, name),
            inverted=t.inverted,
            pane_rank=pane_rank_by_id.get(t.id, t.index),
            lv_type=t.lv_type,
        )
        for t in terminals
        if t.direction == "input"
    ]
    outputs = [
        NetlistOutput(
            net=_term_ref(name, occurrence, t),
            type=t.type_descriptor() or "?",
            pane_rank=pane_rank_by_id.get(t.id, t.index),
            lv_type=t.lv_type,
            read=bool(graph.outgoing_edges(t.id)),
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
    settings = _instance_settings_gn(node, is_property=is_property, is_invoke=is_invoke)
    object_name: str | None = None
    method_name: str | None = None
    properties: list[NetlistPropertyAccess] = []
    if is_property:
        assert isinstance(node, GraphPrimitiveNode)
        object_name = (node.object_name or "").strip() or None
        properties = _build_property_accesses_gn(
            graph, ctx, vi_name, build_ctx, node, name, occurrence
        )
    elif is_invoke:
        assert isinstance(node, GraphPrimitiveNode)
        object_name = (node.object_name or "").strip() or None
        method_name = (node.method_name or "").strip() or None
    qualified_name = (
        graph.call_qualified_name(node)
        if isinstance(node, VINode)
        else getattr(node, "qualified_name", None)
    ) or node.name
    kind = _instance_kind_gn(node, is_property=is_property, is_invoke=is_invoke)
    return NetlistInstance(
        uid=uid,
        name=name,
        occurrence=occurrence,
        inputs=inputs,
        outputs=outputs,
        kind=kind,
        settings=settings,
        object_name=object_name,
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
        reference=(
            reference_target(graph, node) if is_reference_constant(node) else None
        ),
        script=node.script if isinstance(node, FormulaNode) else None,
    )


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
    k = build_ctx.feedback_id_by_uid[uid_of(node.id)]

    init_term = next((t for t in node.terminals if t.direction == "input"), None)
    out_term = next((t for t in node.terminals if t.direction == "output"), None)
    # An initializer moved onto the loop's border is wired to that tunnel's outer
    # face, not to the node.
    border = graph.get_feedback_init_tunnel(node.id)
    init_id = border[0] if border is not None else None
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
        net=f"fb{k}",
        init=init,
        recur=recur,
        settings=FeedbackSettings(
            delay=delay, initialized=not isinstance(init, DefaultValue)
        ),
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
    ``_build_items_gn``'s labeled-constant extraction
    (``_labeled_constant_items_gn``) can find a constant child the SAME way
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


def _ipes_regular_nodes_gn(
    graph: InMemoryVIGraph, vi_name: str, node: AnyGraphNode
) -> list[AnyGraphNode]:
    """The "regular" (non decompose/recompose) children of an In-Place-
    Element Structure (``_walk_flat_gn``/``_build_items_gn`` only ever
    recurse into THIS subset; decompose/recompose nodes are dropped from the
    flat walk/body entirely -- see the module's Phase 1 docstring). Filters via
    ``_is_ipes_border_node_gn`` -- the SAME per-node classification
    ``_owning_node_gn`` uses to exclude a border node's terminals from
    wire-source resolution."""
    all_nodes = _body_nodes_gn(graph, vi_name, node)
    return [n for n in all_nodes if not _is_ipes_border_node_gn(graph, n)]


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
                    graph, vi_name, _ipes_regular_nodes_gn(graph, vi_name, node)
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


def _assign_sequential_ids_gn(
    flat: list[AnyGraphNode],
    predicate: Callable[[AnyGraphNode], bool],
) -> dict[str, int]:
    """A 0-based sequential id per node matching ``predicate``, in flat
    source order."""
    ids: dict[str, int] = {}
    next_id = 0
    for node in flat:
        if predicate(node):
            ids[uid_of(node.id)] = next_id
            next_id += 1
    return ids


def _assign_constant_occurrences(constants: list[Constant]) -> dict[str, int]:
    """Phase A's ``#n`` disambiguator for a LABELED constant (lvnet
    ``NetlistConstant`` -- see §9's handle rule for a node/constant whose display name
    repeats), scoped to labeled constants only and
    counted PER LABEL -- the same "``#n`` only when it repeats" convention
    ``_assign_occurrences_gn`` applies to instances, applied here to
    ``Constant.label`` instead of an instance's display name. An unlabeled
    constant never participates (it is never promoted to its own
    ``NetlistConstant`` body item -- see ``_labeled_constant_items_gn`` --
    so it needs no occurrence tag).

    ``constants`` is ``ctx.constants`` -- already ``_node_order_key``-sorted
    (see ``queries.get_constants``) -- so this is deterministic. Keyed by
    each constant's own FULL qualified id (matching ``_GraphBuildCtx.
    const_by_id``'s key), not the trailing uid.
    """
    labeled = [c for c in constants if (c.label or "").strip()]
    labels = [(c.label or "").strip() for c in labeled]
    counts = Counter(labels)

    occurrence_by_id: dict[str, int] = {}
    running: dict[str, int] = {}
    for c, label in zip(labeled, labels, strict=True):
        if counts[label] > 1:
            running[label] = running.get(label, 0) + 1
            occurrence_by_id[c.id] = running[label]
    return occurrence_by_id


def _build_constant_gn(
    node: ConstantNode, build_ctx: _GraphBuildCtx
) -> NetlistConstant:
    """One LABELED constant, promoted to its own lvnet §10.1 ``constant`` body
    item -- see ``_labeled_constant_items_gn``. Reuses ``build_ctx.
    const_by_id``/``op_walk._const_value_str`` -- the SAME faithful VALUE
    text ``_resolve_source_gn``'s inline-literal branch already renders --
    rather than reformatting ``node.value`` fresh."""
    label = (node.label or "").strip()
    const = build_ctx.const_by_id.get(node.id)
    type_desc = node.lv_type.type_descriptor() if node.lv_type else "?"
    value = _const_value_str(const) if const is not None else str(node.value)
    lvnet_value = (
        _lvnet_const_value_str(const)
        if const is not None
        else lvnet_literal_token(string_text_of_literal(node.value, node.lv_type))
    )
    occurrence = build_ctx.constant_occurrence_by_uid.get(node.id)
    return NetlistConstant(
        uid=uid_of(node.id),
        name=label,
        occurrence=occurrence,
        type=type_desc,
        value=value,
        lvnet_value=lvnet_value,
        default_type=_default_type_label(node),
        terse_type=(
            node.lv_type.type_descriptor(expand_named=False) if node.lv_type else None
        ),
        lv_type=node.lv_type,
    )


def _labeled_constant_items_gn(
    graph: InMemoryVIGraph,
    child_uids: list[str] | tuple[str, ...],
    build_ctx: _GraphBuildCtx,
) -> list[NetlistConstant]:
    """Every LABELED ``ConstantNode`` directly among ``child_uids`` (lvnet
    §10.1: a constant with a shown label, or more than one wire, gets its own
    Constant line), in their given (``GraphNode.children``, already
    ``_node_order_key`` order) document order -- placed FIRST in the owning
    scope's body (the golden shows ``constant GUID#1`` ahead of the frame's
    instances; a constant has no dataflow dependency of its own, so a
    stable "declared first" position is natural and deterministic -- see
    ``_build_items_gn``). An UNLABELED ("one-off") constant is never
    promoted here -- it stays inlined as a literal at its point of use (see
    ``_resolve_source_gn``); this is the ONLY place that data-driven split
    is decided (never a string-matched/hardcoded list).
    """
    result: list[NetlistConstant] = []
    for uid in child_uids:
        child = graph.get_graph_node(uid)
        if isinstance(child, ConstantNode) and (child.label or "").strip():
            result.append(_build_constant_gn(child, build_ctx))
    return result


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
    outers = _case_output_tunnel_outers_gn(node)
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
            label = "default" if nl_frame.is_default else nl_frame.label
            cases.append(GammaCase(frame_key=label, source=source, position=i))
        gammas.append(
            GammaMerge(
                net=f"case_{case_uid}.out{k}",
                selector=selector,
                cases=cases,
                tunnel_type=tunnel_type_of(outer, *inner_faces(node, outer)),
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
    frames = [
        NetlistFrame(
            label=_selector_label(frame, lv_type, is_error),
            value=str(frame.selector_value),
            is_default=frame.is_default,
            values=selector_frame_values(frame, lv_type, is_error),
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
    return NetlistScope(
        uid=uid_of(node.id),
        kind="case",
        selector=selector,
        frames=frames,
        outputs=outputs,
        settings=CaseSettings(case_insensitive=node.case_insensitive),
        inputs=build_structure_inputs(_wires_gn(graph, ctx, vi_name, build_ctx), node),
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
    Specialization Disable structure: one frame per disable branch."""
    passthrough = _has_output_tunnel_gn(node)
    frames = [
        NetlistFrame(
            label=str(frame.selector_value),
            value=str(frame.selector_value),
            is_default=frame.is_default,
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
        selector=None,
        frames=frames,
        disable_kind=node.kind,
        inputs=build_structure_inputs(wires, node),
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
    frames = [
        NetlistFrame(
            label=frame.event_label,
            value=frame.event_label,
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
            passthrough=passthrough,
        )
        for i, frame in enumerate(node.frames)
    ]
    wires = _wires_gn(graph, ctx, vi_name, build_ctx)
    return NetlistScope(
        uid=uid_of(node.id),
        kind="event",
        selector=None,
        frames=frames,
        inputs=build_structure_inputs(wires, node),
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
    drives: list[ScopeOutput] = []
    for k, link in enumerate(node.sequence_locals):
        if link.unreadable is not None and link.unreadable_frame is not None:
            drives.append(
                SequenceLocalUnreadable(
                    net=f"sequence_{seq_uid}.local{k}",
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
                    net=f"sequence_{seq_uid}.local{k}",
                    frame=frames[link.write_frame].value,
                    value=value,
                    position=link.write_frame,
                )
            )
    wires = _wires_gn(graph, ctx, vi_name, build_ctx)
    return NetlistScope(
        uid=seq_uid,
        kind="sequence",
        selector=None,
        frames=frames,
        outputs=[*drives, *build_frame_output_drives(wires, node, frames)],
        sequence_is_flat=node.is_flat,
        inputs=build_structure_inputs(wires, node),
    )


def _build_loop_shift_registers_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: LoopNode,
    build_ctx: _GraphBuildCtx,
    loop_uid: str,
    term_by_id: dict[str, Terminal],
) -> list[MuMerge]:
    """Build one ``MuMerge`` per shift register on a loop, pairing each
    left/right terminal into its ``init``/``recur`` sources."""
    merges: list[MuMerge] = []
    for k, (lsr, rsr) in enumerate(_loop_shift_register_pairs_gn(node)):
        outer_t = term_by_id.get(lsr.outer_terminal_uid)
        inner_t = term_by_id.get(lsr.inner_terminal_uid)
        init = _resolve_or_default_gn(
            graph,
            ctx,
            vi_name,
            build_ctx,
            lsr.outer_terminal_uid if lsr.sr_initialized else None,
            outer_t,
            inner_t,
        )
        recur = (
            _resolve_source_gn(graph, ctx, vi_name, rsr.inner_terminal_uid, build_ctx)
            if rsr is not None
            else None
        )
        merges.append(
            MuMerge(
                net=f"loop_{loop_uid}.shift{k}",
                init=init,
                recur=recur,
                tunnel_type=tunnel_type_of(outer_t, inner_t),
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
    outers = _loop_output_tunnel_outers_gn(node)
    merges: list[EtaMerge] = []
    for k, outer in enumerate(outers):
        tunnel = tunnel_by_outer[outer.id]
        inner_t = term_by_id.get(tunnel.inner_terminal_uid)
        value = _resolve_or_default_gn(
            graph, ctx, vi_name, build_ctx, tunnel.inner_terminal_uid, inner_t, outer
        )
        merges.append(
            EtaMerge(
                net=f"loop_{loop_uid}.out{k}",
                mode=tunnel.mode,
                conditional=tunnel.conditional,
                value=value,
                condition=_selector_ref_gn(
                    graph, ctx, vi_name, build_ctx, tunnel.condition_terminal_uid
                ),
                tunnel_type=tunnel_type_of(outer, inner_t),
            )
        )
    return merges


def _loop_condition_mode_gn(node: LoopNode) -> LoopCondition | None:
    """How the loop's conditional terminal reads its Boolean: every While Loop
    has one; a For Loop has one only when it shows a conditional terminal (the
    heap's ``loopTestDCO``, whose terminal is ``stop_condition_terminal``)."""
    if node.loop_type != "whileLoop" and node.stop_condition_terminal is None:
        return None
    if node.stop_condition_inverted:
        return LoopCondition.CONTINUE_IF_TRUE
    return LoopCondition.STOP_IF_TRUE


def _loop_settings_gn(node: LoopNode) -> ForLoopSettings | WhileLoopSettings:
    """The ``stop`` setting of a loop with a conditional terminal, and a For
    Loop's parallel-iteration options."""
    stop = _loop_condition_mode_gn(node)
    if node.loop_type == "whileLoop":
        assert stop is not None
        return WhileLoopSettings(stop=stop)
    return ForLoopSettings(
        stop=stop,
        parallel=node.parallel,
        parallel_instances=node.parallel_static_workers,
    )


def _loop_count_ref_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: LoopNode,
    build_ctx: _GraphBuildCtx,
) -> NetRef | None:
    """The wire into a For Loop's count terminal (N), or ``None`` when nothing is
    wired to it."""
    count_outer = next(
        (
            t
            for t in node.terminals
            if isinstance(t, TunnelTerminal)
            and t.tunnel_type == TUNNEL_CLASS_LMAX
            and t.boundary == "outer"
        ),
        None,
    )
    return _selector_ref_gn(
        graph,
        ctx,
        vi_name,
        build_ctx,
        count_outer.id if count_outer is not None else None,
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
    kind = "while" if node.loop_type == "whileLoop" else "for"
    selector = _selector_ref_gn(
        graph, ctx, vi_name, build_ctx, node.stop_condition_terminal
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
    tunnels = _tunnels_from_terminals_gn(node.terminals)
    term_by_id = {t.id: t for t in node.terminals}
    tunnel_info = [
        NetlistTunnelInfo(
            tunnel_type=t.tunnel_type,
            direction=term_by_id[t.outer_terminal_uid].direction,
            mode=t.mode,
            conditional=t.conditional,
            sr_initialized=t.sr_initialized,
            sr_stack_depth=t.sr_stack_depth,
        )
        for t in tunnels
    ]
    loop_uid = uid_of(node.id)
    outputs: list[ScopeOutput] = [
        *_build_loop_shift_registers_gn(
            graph, ctx, vi_name, node, build_ctx, loop_uid, term_by_id
        ),
        *_build_loop_outputs_gn(
            graph, ctx, vi_name, node, build_ctx, loop_uid, term_by_id
        ),
    ]
    return NetlistScope(
        uid=uid_of(node.id),
        kind=kind,
        selector=selector,
        frames=[frame],
        inputs=build_structure_inputs(_wires_gn(graph, ctx, vi_name, build_ctx), node),
        settings=_loop_settings_gn(node),
        count=_loop_count_ref_gn(graph, ctx, vi_name, node, build_ctx),
        tunnels=tunnel_info,
        outputs=outputs,
    )


def _build_inplace_border_drives_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: InPlaceNode,
    build_ctx: _GraphBuildCtx,
) -> list[InPlaceBorderDrive]:
    """One ``InPlaceBorderDrive`` per WIRED input terminal of the structure's
    border nodes (``inplace_<uid>.put<k>``, ``k`` numbered over every border
    input in ``_ipes_border_terminals_gn`` order, wired or not, so a name
    stays stable whichever inputs are wired). A border input with no wire of
    its own that names the same DCO as one of the structure's input ports (the
    In Element port carrying the outer cluster/array in, the array index
    port) is driven by what feeds that port."""
    uid = uid_of(node.id)
    drives: list[InPlaceBorderDrive] = []
    for k, term in enumerate(_ipes_border_terminals_gn(graph, node, "input")):
        value = _resolve_source_gn(graph, ctx, vi_name, term.id, build_ctx)
        if value is None and term.dco_uid is not None:
            value = next(
                (
                    resolved
                    for port in node.terminals
                    if port.direction == "input"
                    and port.dco_uid == term.dco_uid
                    and (
                        resolved := _resolve_source_gn(
                            graph, ctx, vi_name, port.id, build_ctx
                        )
                    )
                    is not None
                ),
                None,
            )
        if value is not None:
            drives.append(InPlaceBorderDrive(net=f"inplace_{uid}.put{k}", value=value))
    return drives


def _build_inplace_scope_gn(
    graph: InMemoryVIGraph,
    ctx: VIContext,
    vi_name: str,
    node: InPlaceNode,
    build_ctx: _GraphBuildCtx,
) -> NetlistScope:
    """An In Place Element Structure -- a scope with a single implicit body
    (like a loop, NOT a per-frame family), whose body is the structure's
    "regular" (non decompose/recompose border) children. Its border ports
    (the ``decomposeRecomposeTunnel`` and the In-Place-In/Out-Element ports)
    are NOT emitted as their own items here: a downstream reader of one of the
    IPES's OUTPUT ports resolves straight to the structure-scoped
    ``inplace_<uid>.out<k>`` net (``_is_inplace_output_gn`` in
    ``_resolve_source_gn``), the same "the net's identity belongs to the
    STRUCTURE" rule the frame-only families apply to their own output tunnels.
    The border nodes (Unbundle/Bundle Elements, Array Index/Replace) are named
    the same way: a reader inside the body of a value a border node supplies
    is ``inplace_<uid>.get<k>``, and each value the body wires into a border
    node's input is one ``InPlaceBorderDrive`` in ``outputs`` (rendered as a
    drive line at the end of the body, like a case frame's output drives).
    Faithful + round-trippable, NOT execution-worthy: an IPES has no headless
    Python analogue (it is transparent -- mutable references), so this projects
    its structure/containment without inventing decompose/recompose semantics
    the model does not carry."""
    body = _build_items_gn(
        graph,
        ctx,
        vi_name,
        _ipes_regular_nodes_gn(graph, vi_name, node),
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
    drives = _build_inplace_border_drives_gn(graph, ctx, vi_name, node, build_ctx)
    return NetlistScope(
        uid=uid_of(node.id),
        kind="inplace",
        selector=None,
        frames=[frame],
        outputs=[*drives],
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
    """Build the body items (instances, scopes, feedback nodes, promoted
    labeled constants) for one container -- a VI's top level or a
    structure's frame.

    ``owner_children`` is this SAME scope's raw (unfiltered-by-kind) child
    uid list -- ``nodes`` has already been filtered to
    ``_GRAPH_NETLIST_NODE_KINDS`` (see ``_resolve_op_nodes_gn``), which drops
    a ``ConstantNode`` entirely,
    so a Phase A labeled constant (lvnet §10.1) can only be found from the RAW
    list. Every labeled constant among ``owner_children`` is placed FIRST
    (see ``_labeled_constant_items_gn``); callers with no meaningful raw
    child list (there are none left after Phase A -- every caller now passes
    one) default to ``()``, meaning "no constants to promote here".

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
        *_labeled_constant_items_gn(graph, owner_children, build_ctx),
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
    """The §7a verbose-only inline interface for one ``uses :`` entry: a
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
    return [_pane_terminal(t, "input") for t in inputs] + [
        _pane_terminal(t, "output") for t in outputs
    ]


def _dependency_kind_for(
    qualified: str, source_hint: DependencyKind | None = None
) -> DependencyKind:
    """The §7 ``uses :`` kind word for one dependency's fully-qualified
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
    graph: InMemoryVIGraph, vi_name: str
) -> list[NetlistDependency]:
    """The lvnet §7a ``uses :`` manifest: every external file this VI directly
    depends on (subVI calls, referenced classes, referenced typedefs) -- read
    ENTIRELY from the resolved dependency graph, never a re-parse. Direct deps
    come from ``graph.get_vi_dependencies`` (the path-keyed ``_dep_graph``
    successors the loader already resolved, #26); each dep's on-disk path from
    ``graph._dependency_file_path`` (loaded / absent-stub / pseudo-root cases
    all handled); its qualified name from its own dep node's ``qname`` (the
    name the loaded file gives itself, or a stub's recorded name); its
    interface from the graph. Empty only when the VI has no dependencies --
    never a guess, never a filesystem re-resolution.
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

    saved = saved_copy_calls(graph, vi_name)
    manifest: list[NetlistDependency] = []
    seen: set[str] = set()
    for key in dep_keys:
        node = graph._dep_graph.nodes.get(key, {})
        resolved = graph._dependency_file_path(key)
        stored = dependency_path(graph, key, vi_name)
        if key in variable_dep_by_key:
            variable_kind, qname = variable_dep_by_key[key]
            if qname not in seen:
                seen.add(qname)
                manifest.append(
                    NetlistDependency(
                        kind=variable_kind,
                        qualified=qname,
                        path=stored.stored,
                        missing=stored.missing,
                        found=stored.found,
                    )
                )
            continue
        # The dependency's own record names it: a loaded file by its own name
        # (a VI by its LIBN chain and file name, a class or library by its
        # file), a stub by the name its caller records for it.
        qname = node.get("qname") or (
            resolved.name if resolved is not None else Path(key).name
        )
        if qname in seen:
            continue
        seen.add(qname)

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
                interface=_dependency_interface(graph, kind, pane),
                type_specializations=copy_type_specializations(graph, pane)
                if pane != key
                else [],
            )
            if _manifest_order(entry)[2:] not in shown:
                shown.add(_manifest_order(entry)[2:])
                manifest.append(entry)
    return sorted([*manifest, *assemblies], key=_manifest_order)


def _manifest_order(dep: NetlistDependency) -> tuple[object, ...]:
    """The order of ``uses :`` entries: by identity, then (the copies of one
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
    )


def build_netlist_from_graph(graph: InMemoryVIGraph, vi_name: str) -> NetlistModule:
    """Walk a VI's ``GraphNode`` graph directly into a ``NetlistModule`` IR:
    same IR, same net names, same byte-for-byte text/JSON output.

    The netlist *body* is built by walking the graph nodes directly. Facets
    (inputs/outputs/constants/connector pattern/properties/health) come from
    ``get_vi_context``.
    """
    ctx = graph.get_vi_context(vi_name)

    flat = _walk_flat_gn(graph, vi_name)

    build_ctx = _GraphBuildCtx(
        occurrence_by_uid=_assign_occurrences_gn(graph, flat),
        const_by_id={c.id: c for c in ctx.constants},
        feedback_id_by_uid=_assign_sequential_ids_gn(
            flat,
            lambda n: (
                isinstance(n, GraphPrimitiveNode)
                and (fb := graph.get_feedback_info(n.id)) is not None
                and fb[0]
            ),
        ),
        constant_occurrence_by_uid=_assign_constant_occurrences(ctx.constants),
        placements=FrontPanelPlacements(),
    )

    inputs = [
        NetlistBoundaryInput(
            name=t.name or "input",
            type_descriptor=t.lv_type.type_descriptor() if t.lv_type else "Any",
            lv_type=t.lv_type,
            caption=_fp_caption(t)[0],
            caption_visible=_fp_caption(t)[1],
            terminal_uid=_fp_terminal_uid(t),
        )
        for t in ctx.inputs
    ]
    outputs = [_boundary_output(graph, ctx, vi_name, t, build_ctx) for t in ctx.outputs]
    # An off-pane indicator gets a drive line when something drives it, or
    # when its label is shared with another off-pane indicator (then every
    # holder of the label is listed, in row order, so a drive line maps to
    # exactly one row).
    label_counts = Counter(t.name or "output" for t in ctx.off_pane_outputs)
    off_pane_pairs = [
        (t, out)
        for t in ctx.off_pane_outputs
        if (out := _boundary_output(graph, ctx, vi_name, t, build_ctx)).source
        is not None
        or label_counts[out.name] > 1
    ]
    off_pane_outputs = [out for _, out in off_pane_pairs]

    # A control or indicator whose terminal sits inside a structure is a line
    # of that structure's body, not of the diagram (see ``FrontPanelPlacements``).
    for t in (*ctx.inputs, *ctx.off_pane_inputs):
        build_ctx.placements.add_control(t)
    for t, out in (*zip(ctx.outputs, outputs, strict=True), *off_pane_pairs):
        build_ctx.placements.add_indicator(t, out)

    # On-pane terminals first (unchanged order/identity -- `@<index>` rows),
    # THEN every off-pane front-panel control/indicator (`is_public=False`,
    # no connector-pane slot -- `VIContext.off_pane_inputs`/`off_pane_outputs`),
    # inputs before outputs in both groups. `boundary_signature`/`reconstruct_module`
    # (lvnet_parse.py/lvnet_reconstruct.py) both key "is this on-pane?" off
    # `ConnectorPaneTerminal.index is None`, so ordering here only affects
    # display, never round-trip identity.
    connector_pane = ConnectorPane(
        pattern_id=ctx.connector_pattern_id,
        terminals=[_pane_terminal(t, "input") for t in ctx.inputs]
        + [_pane_terminal(t, "output") for t in ctx.outputs]
        + [_pane_terminal(t, "input", off_pane=True) for t in ctx.off_pane_inputs]
        + [_pane_terminal(t, "output", off_pane=True) for t in ctx.off_pane_outputs],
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
    dependencies = _build_dependency_manifest(graph, vi_name)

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
