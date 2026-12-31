"""Diff two versions of a LabVIEW VI by comparing their graph representations."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..diff.configuration import configuration_changes
from ..diff.correlate import correlate_by_keys
from ..diff.panel import PANEL_KINDS, PanelChange, PanelDiff, diff_panels
from ..diff.text import (
    default_change,
    identity_details,
    transition,
    value_disp,
)
from ..models import (
    FPTerminal,
    Terminal,
    TunnelTerminal,
)
from ..parser.constants import (
    TUNNEL_CLASS_CASE_SEL,
    TUNNEL_CLASS_LMAX,
    TUNNEL_CLASS_PARALLEL,
)
from ..parser.models import ParsedWiringRule
from ..parser.node_types import get_display_name
from ..render_view import Picture
from .core import uid_of
from .describe import _body_child_nodes, _frame_child_nodes
from .diff_frames import (
    FrameMatching,
    FramePairs,
    Location,
    face_frame_position,
    frame_change_text,
    frame_display,
    frame_location,
    frame_match_key,
    frame_step,
    frame_value_changed,
    frames_of,
    is_interactive_struct,
    location_to_json,
    match_frames,
    uid_sort,
)
from .diff_settings import holders_by_uid, settings_change_text
from .diff_tunnels import (
    StructureTunnels,
    TunnelIdentity,
    pair_tunnels,
    terminal_wiring,
    tunnel_bridges,
)
from .models import (
    CURATED_KIND_FLAGS,
    CURATED_PROPERTY_FLAGS,
    AnyGraphNode,
    CaseStructureNode,
    Constant,
    DisableStructureNode,
    EventStructureNode,
    GlobalVariableNode,
    InPlaceNode,
    LoopNode,
    SequenceNode,
    SharedVariableNode,
    VIProperties,
    Wire,
    WireEnd,
    bool_str,
)
from .netlist import (
    NetlistControlRead,
    NetlistIndicatorDrive,
    NetlistItem,
    NetlistScope,
    ambiguous_bares,
    build_netlist_from_graph,
    index_module,
    instance_line,
    scope_header,
)
from .netlist_diff_helpers import diff_net_names
from .netlist_models import NetlistModule, NodeTerminal
from .netref_text import NetNames, ref_render
from .node_configuration import node_configuration
from .op_walk import (
    _const_value_str,
    _terminal_display_name,
)
from .operations import frame_key, frame_position
from .terminal_net import terminal_net_ref
from .timed_structure import TimedOwner, data_node_title, timed_owners
from .tunnel_names import (
    border_terminal_name,
    carried_name,
    condition_name,
    condition_source,
    constant_names,
    tunnel_kind_name,
)

if TYPE_CHECKING:
    from ..parser.layout import Layout, Point, Rect
    from .core import InMemoryVIGraph


# ── Report dataclasses ────────────────────────────────────────────────


@dataclass
class ElementChange:
    """One LOGICAL change to the diagram, keyed by stable LabVIEW node UID.

    Only genuine behaviour changes are emitted. "Re-indentation" noise — a node
    wrapped in a new structure, moved, or handed a fresh UID by LabVIEW over
    identical wiring — is collapsed to unchanged and never appears (see
    ``diff_uid``), exactly as a code diff hides code that was only re-indented.
    """

    uid: str  # trailing numeric UID — matches SVG data-node / data-lv-struct
    full_id: str  # full op id, e.g. "TestCase.lvclass:run.vi::1065"
    kind: str  # node|structure|wire|constant|terminal|frame|value
    # |property|health|signature
    change: str  # "added" | "removed" | "modified"
    label: str  # display name
    # Absolute-pixel bounds (x1, y1, x2, y2) from the owning version's Layout —
    # the SAME coordinate space as the rendered SVG viewBox, so the viewer draws
    # a highlight straight from these with no getBBox scrape. None when the graph
    # was loaded without ``layout=True``. Added → head's layout; removed → base's;
    # modified → head's (the node persists; we point at its current position).
    bounds: Rect | None = None
    # For "modified" only: the SAME node's bounds in the BEFORE version, so the
    # viewer can highlight it in both panes (old → new before/after). None for
    # added (before has no such node) and removed (before bounds already in
    # `bounds`).
    bounds_before: Rect | None = None
    # For "modified": a short human-readable "old → new" of what changed (e.g. a
    # constant's value transition). None for added/removed (the label says it all).
    detail: str | None = None
    # For a control's terminal change that also has panel facts (moved, resized,
    # recoloured): the part of ``detail`` that is those facts, which the concise
    # text shows (a panel change IS what changed) beside the retype/rename that
    # only ``--verbose`` shows. None when the control has no panel change.
    panel_detail: str | None = None
    # A front-panel object whose every change is a move, a resize or a recolour:
    # the viewer's "Hide cosmetic" toggle hides these rows and their highlights.
    cosmetic: bool = False
    # The ELEMENT this change is (in words), when the row's own ``label`` is a
    # VALUE rather than a type — set for frame/value changes ("case frame",
    # "event frame") so the flat list reads glyph+words like every other row
    # (``○ str constant``, ``◻ <node>``) with the frame's value as subtext,
    # instead of a bare quoted value. None for kinds whose label already names
    # the element (node/wire/structure/constant).
    element: str | None = None
    # ── Faithful wire geometry (increment 2a) ────────────────────────────
    # The rendered wire's polyline — the SAME points render/scene.py draws:
    # LabVIEW's complete decoded polyline (Layout.wire_by_uid[sink], which runs
    # source center -> bends -> sink center) verbatim, in absolute SVG-viewBox
    # pixels. Set on WIRE changes so the viewer overlays
    # the real colored wire (not a pin). None when layout is absent. For an
    # added/modified wire it's the HEAD routing; for a removed wire the BASE.
    path: list[Point] | None = None
    # For a "modified" WIRE only: the OLD (before) routing polyline, so the
    # viewer can draw the dashed old wire beside the new one. None otherwise.
    path_before: list[Point] | None = None
    # For an added/removed NODE: the polylines of every wire incident to it (its
    # "chain"), so the viewer draws the node's wires in its add/remove color.
    # None when layout is absent or the node has no drawable incident wire.
    chain_paths: list[list[Point]] | None = None
    # The sink terminal's uid of each wire above, which the rendered SVG's wire
    # branches are tagged with (``data-sink``): ``path`` is the wire into ``uid``,
    # ``path_before_sink`` the old wire's, ``chain_sinks`` parallel to
    # ``chain_paths``. None when the matching path is None.
    path_before_sink: str | None = None
    chain_sinks: list[str] | None = None
    # ── Locality (which container/frame this element lives in) ───────────
    # Trailing UID of the INNERMOST enclosing Case structure or STACKED
    # Sequence the element sits in. None if the element is top-level, inside
    # a loop, or inside a flat sequence — those aren't independently
    # hide/show-able (render/scene.py's ``_frame_path`` skips them too; see
    # ``is_interactive_struct``), so their contents count as base-level for
    # this field. Added/modified -> head-side container; removed -> base-side.
    container_uid: str | None = None
    # Where the element sits in each version: the frames it is inside, root ->
    # leaf (``FrameStep``: structure uid, the frame's position, the value(s)
    # the frame shows); ``()`` on the VI's own diagram (or inside only loops
    # and flat sequences, which show every frame at once). ``None`` for the
    # side the element is not in: an added element has no before location, a
    # removed one no after location. A frame change's own location ends with
    # that frame. The position is what the rendered SVG's ``data-path``
    # addresses (``struct:position``); the value is what a person reads.
    location_after: Location | None = None
    location_before: Location | None = None
    # For WIRE changes only: trailing UIDs of the wire's endpoint NODES (source
    # and sink), resolved as they appear in the OPPOSITE pane's SVG
    # ``data-node`` (translated through the exact/fuzzy match map -- see
    # ``_wire_changes``). A wire's own location only ever addresses its
    # OWN pane (base for removed, head for added/modified), so the viewer has
    # no way to reveal the frame enclosing "where the wire was/is connected"
    # in the OTHER pane without this. None for non-wire changes, and also None
    # (well, an endpoint just dropped) when an endpoint has no counterpart at
    # all in the other pane -- it was itself added/removed alongside this wire,
    # so there is nothing there to reveal.
    endpoints: list[str] | None = None
    # For TUNNEL changes only: trailing UID of the structure whose border the
    # tunnel sits on (head side for added/modified, base for removed), so the
    # tree lists each tunnel change under its loop/case header. None otherwise.
    structure_uid: str | None = None
    # ── Front-panel picture ──────────────────────────────────────────────
    # The pictures this change is in: the block diagram's (every change but a
    # panel-only one) and/or the front panel's. A control's ``terminal`` change
    # whose terminal and panel object both changed is in both.
    pictures: tuple[Picture, ...] = (Picture.BLOCK_DIAGRAM,)
    # The panel object's own uid (a control's, a free label's, ...): the
    # ``data-fp-uid`` of its group in the panel picture. None when the change has
    # no panel object.
    fp_uid: str | None = None
    # The object's rect in the PANEL picture's coordinates, after (added,
    # modified) and before (removed, modified); None without a panel object.
    fp_bounds: Rect | None = None
    fp_bounds_before: Rect | None = None
    # The tab pages the panel object sits on, per version, outermost first: the
    # block-diagram ``location_*`` form, addressing ``data-path`` of the panel's
    # tab-page frames.
    fp_location_after: Location | None = None
    fp_location_before: Location | None = None


def _pairs_dict(fp: FramePairs) -> dict[str, object]:
    return {
        "before": fp.before,
        "after": fp.after,
        "pairs": [list(pair) for pair in fp.pairs],
    }


@dataclass
class ChangeMap:
    """UID-keyed change-map — the single source of truth for the visual overlay
    and textual diff. Elements are matched by stable UID first, then unmatched
    leftovers by KIND-ANCHORED DATAFLOW, so a LabVIEW-regenerated UID over
    identical wiring collapses to unchanged instead of a bogus add+remove.
    """

    changes: list[ElementChange] = field(default_factory=list)
    common_node_uids: list[str] = field(default_factory=list)
    # One ``FramePairs`` per frame-bearing structure matched across the
    # versions, in after-uid order. The viewer moves the other pane to a
    # frame's partner with these.
    frame_pairs: list[FramePairs] = field(default_factory=list)
    # The same for the front panel's tab controls (their uids are the panel's own,
    # a separate space from the block diagram's).
    fp_frame_pairs: list[FramePairs] = field(default_factory=list)

    def to_dict(self) -> dict:
        def _poly(pts: list[Point] | None) -> list[list[float]] | None:
            return [list(p) for p in pts] if pts is not None else None

        out = {
            "changes": [
                {
                    "uid": c.uid,
                    "full_id": c.full_id,
                    "kind": c.kind,
                    "change": c.change,
                    "label": c.label,
                    "detail": c.detail,
                    "bounds": list(c.bounds) if c.bounds is not None else None,
                    "bounds_before": list(c.bounds_before)
                    if c.bounds_before is not None
                    else None,
                    "path": _poly(c.path),
                    "path_before": _poly(c.path_before),
                    "chain_paths": [_poly(p) for p in c.chain_paths]
                    if c.chain_paths is not None
                    else None,
                    "path_before_sink": c.path_before_sink,
                    "chain_sinks": c.chain_sinks,
                    "container_uid": c.container_uid,
                    "location_after": location_to_json(c.location_after),
                    "location_before": location_to_json(c.location_before),
                    "element": c.element,
                    "endpoints": c.endpoints,
                    "structure_uid": c.structure_uid,
                    "pictures": [view.value for view in c.pictures],
                    "cosmetic": c.cosmetic,
                    "fp_uid": c.fp_uid,
                    "fp_bounds": list(c.fp_bounds) if c.fp_bounds is not None else None,
                    "fp_bounds_before": list(c.fp_bounds_before)
                    if c.fp_bounds_before is not None
                    else None,
                    "fp_location_after": location_to_json(c.fp_location_after),
                    "fp_location_before": location_to_json(c.fp_location_before),
                }
                for c in self.changes
            ],
            "common_nodes": len(self.common_node_uids),
            "frame_pairs": [_pairs_dict(fp) for fp in self.frame_pairs],
        }
        if self.fp_frame_pairs:  # only a panel with tab controls has any
            out["fp_frame_pairs"] = [_pairs_dict(fp) for fp in self.fp_frame_pairs]
        return out


# ── UID-keyed change-map (matches by stable node UID, not name) ────────

_STRUCT_OPS = (
    CaseStructureNode,
    LoopNode,
    SequenceNode,
    DisableStructureNode,
    EventStructureNode,
    InPlaceNode,
)


def _struct_label(op: AnyGraphNode) -> str:
    if isinstance(op, CaseStructureNode):
        return "Case structure"
    if isinstance(op, LoopNode):
        return f"{op.loop_type.title} loop"
    if isinstance(op, SequenceNode):
        return f"{op.kind_word} sequence"
    if isinstance(op, EventStructureNode):
        return "Event structure"
    if isinstance(op, InPlaceNode):
        return "In Place Element structure"
    return get_display_name(op.node_type) if op.node_type else "structure"


def _global_variable_identity(op: GlobalVariableNode) -> str:
    """What a global variable node IS for a diff: the Global VI, the control of
    it, and whether it reads or writes it."""
    access = "write" if op.is_write else "read"
    return f"{op.global_vi.qualified_name}::{op.control_name} {access}"


def _shared_variable_text(op: SharedVariableNode) -> str:
    """Which variable a Shared Variable node reads or writes: the library it
    belongs to (when the VI records one), the variable and the access. A node
    whose library link is unreadable says so. How the variable is published is a
    setting (``path``), compared with the settings."""
    access = "write" if op.is_write else "read"
    if op.library is None:
        unreadable = " (library link unreadable)" if op.library_unreadable else ""
        return f"{op.variable_name}{unreadable} {access}"
    return f"{op.library.qualified_name}::{op.variable_name} {access}"


def _shared_variable_identity(op: SharedVariableNode) -> str:
    """What a Shared Variable node IS when matching it across versions: the
    variable and access, and a network-published one's path."""
    path = op.library.network_path if op.library is not None else None
    published = f" (network-published at {path})" if path is not None else ""
    return f"{_shared_variable_text(op)}{published}"


def _node_identity_word(op: AnyGraphNode) -> str:
    """The word that, with the node's name, says which kind of node ``op`` is
    when matching a node across versions."""
    if isinstance(op, GlobalVariableNode):
        return _global_variable_identity(op)
    if isinstance(op, SharedVariableNode):
        return _shared_variable_identity(op)
    return get_display_name(op.node_type) if op.node_type else ""


@dataclass
class _ElemInfo:
    """One collected op plus its LOCALITY (task: locality stamping) — where it
    sits in the diagram, so every derived ``ElementChange`` can be stamped
    with the same information without re-walking the tree."""

    op: AnyGraphNode
    kind: str
    # Outer locality (see ``ElementChange.container_uid``/``location_after``)
    # at the point this op was encountered during the ``_collect_elements``
    # recursion — i.e. WHERE THIS OP ITSELF LIVES, not where its own frames
    # live (a structure's own entry never includes its own step; only its
    # CHILDREN's entries do — see the recursion below).
    container_uid: str | None = None
    location: Location = ()
    # The Timed Loop or Timed Sequence a data node belongs to, and its role.
    timed: TimedOwner | None = None


def _stamp_timed_owners(elements: dict[str, _ElemInfo]) -> None:
    owners = timed_owners([entry.op for entry in elements.values()])
    for entry in elements.values():
        entry.timed = owners.get(entry.op.id)


def _data_node_title(entry: _ElemInfo) -> str | None:
    """``data_node_title`` of a collected node."""
    role = entry.timed.role if entry.timed is not None else None
    return data_node_title(role, entry.op.label)


def _elem_label(entry: _ElemInfo) -> str:
    """Display label — structures name their kind, a data node without a label
    its role, a node/SubVI uses its ``display_name`` (class-qualified when the op
    carries an ownership chain, so two classes' same-named methods
    disambiguate)."""
    if entry.kind == "structure":
        return _struct_label(entry.op)
    return _data_node_title(entry) or entry.op.display_name


def _collect_elements(
    graph: InMemoryVIGraph,
    vi_name: str,
    nodes: list[AnyGraphNode],
    out: dict[str, _ElemInfo],
    container_uid: str | None = None,
    location: Location = (),
) -> None:
    """Map trailing-UID -> ``_ElemInfo`` for every graph node, recursing
    structures directly off the graph: a structure's frame children come
    from ``_frame_child_nodes`` (grouped by
    frame, matched via :func:`operations.frame_key`), and its frame-LESS body
    (a loop body, an IPES's inner nodes) from ``_body_child_nodes`` -- the
    same two helpers ``describe.py`` uses for its own graph-native walk.

    ``container_uid``/``location`` carry the LOCALITY CONTEXT inherited
    from the caller — where the nodes in ``nodes`` themselves live (not their
    own frames' contents). Each node is stamped with that inherited context
    as-is; only when recursing INTO a Case/Sequence structure's frames does a
    new step get appended (and only if that structure is interactive —
    see ``is_interactive_struct`` — otherwise the context passes through
    unchanged, matching render/scene.py's own scoping).
    """
    for op in nodes:
        kind = "structure" if isinstance(op, _STRUCT_OPS) else "node"
        out[uid_of(op.id)] = _ElemInfo(op, kind, container_uid, location)
        frames = frames_of(op)
        if frames is not None:
            struct_uid = uid_of(op.id)
            interactive = is_interactive_struct(op)
            frame_children = _frame_child_nodes(graph, op, vi_name)
            for i, frame in enumerate(frames):
                if interactive:
                    child_container = struct_uid
                    child_location = (*location, frame_step(op, i))
                else:
                    child_container, child_location = container_uid, location
                _collect_elements(
                    graph,
                    vi_name,
                    frame_children.get(frame_key(frame, i), []),
                    out,
                    child_container,
                    child_location,
                )
        body = _body_child_nodes(graph, op, vi_name)
        _collect_elements(graph, vi_name, body, out, container_uid, location)


_FUZZY_MIN = 0.5  # min Jaccard of dataflow edges for a fuzzy (modified) match


def _incident(wires: list[Wire], vi_self: str) -> dict[str, list[tuple[str, str, str]]]:
    """UID -> list of (role, neighbour-UID, neighbour-TERMINAL) over every wire it
    touches. Routes are irrelevant — only who-connects-to-which-terminal — so wire
    straightening is invisible. The neighbour terminal (a stable UID on the
    neighbour) distinguishes two unbundles that feed, say, different selectors of
    look-alike cases.

    Both the neighbour node and its terminal are reduced to their STABLE uid
    (the ``::``-trailing part), and the VI's own connector-pane/self node folds
    to the fixed ``__self__`` token — otherwise the self node's (now path-based)
    ``vi_key`` and every terminal's ``vi_key::`` prefix would vary across
    versions, breaking cross-version dataflow matching."""

    def nid(node_id: str) -> str:
        return "__self__" if node_id == vi_self else uid_of(node_id)

    inc: dict[str, list[tuple[str, str, str]]] = {}
    for w in wires:
        su, du = nid(w.source.node_id), nid(w.dest.node_id)
        inc.setdefault(su, []).append(("out", du, uid_of(w.dest.terminal_id)))
        inc.setdefault(du, []).append(("in", su, uid_of(w.source.terminal_id)))
    return inc


def _match_elements(
    a: dict[str, _ElemInfo],
    b: dict[str, _ElemInfo],
    inc_a: dict[str, list[tuple[str, str, str]]],
    inc_b: dict[str, list[tuple[str, str, str]]],
) -> tuple[dict[str, str], dict[str, str]]:
    """Match base-only <-> head-only elements by KIND-ANCHORED DATAFLOW and return
    ``(exact, fuzzy)``, each ``base_uid -> head_uid``.

    Each neighbour is anchored by a stable token — a UID common to both versions,
    an already-matched peer, else the neighbour's kind — plus the neighbour's
    terminal, never a raw self-UID, so a match survives churn in the surrounding
    UIDs. **exact** = identical dataflow: the same node LabVIEW re-keyed (new UID,
    same wiring) → collapses to unchanged. Found by fixpoint (each new match
    anchors the next), 1:1 only, so ambiguous look-alikes stay unmatched.
    **fuzzy** = same kind and dataflow overlap ≥ ``_FUZZY_MIN`` (Jaccard over the
    edge multiset): the same node with a real wiring change → ``modified``.
    """
    common = a.keys() & b.keys()
    exact: dict[str, str] = {}
    rev: dict[str, str] = {}
    ua, ub = set(a) - common, set(b) - common

    def kind(u: str) -> tuple[str, str]:
        entry = a.get(u) or b.get(u)
        op = entry.op if entry is not None else None
        if op is None:
            return ("?", "?")
        return (op.name or "", _node_identity_word(op))

    def tok(v: str, base_side: bool) -> tuple:
        if v in common:
            return ("c", v)
        if base_side and v in exact:
            return ("m", v)
        if not base_side and v in rev:
            return ("m", rev[v])
        return ("k", *kind(v)) if (v in a or v in b) else ("ext", v)

    def edges(inc: dict, u: str, base_side: bool) -> Counter:
        return Counter(
            (role, tok(v, base_side), term) for role, v, term in inc.get(u, [])
        )

    changed = True
    while changed:
        changed = False
        by_a: dict[tuple, list[str]] = {}
        by_b: dict[tuple, list[str]] = {}
        for u in ua:
            by_a.setdefault(
                (kind(u), frozenset(edges(inc_a, u, True).items())), []
            ).append(u)
        for u in ub:
            by_b.setdefault(
                (kind(u), frozenset(edges(inc_b, u, False).items())), []
            ).append(u)
        for sig, la in by_a.items():
            lb = by_b.get(sig)
            if lb and len(la) == 1 and len(lb) == 1:
                exact[la[0]] = lb[0]
                rev[lb[0]] = la[0]
                ua.discard(la[0])
                ub.discard(lb[0])
                changed = True

    # Fuzzy: best Jaccard over the residual, same kind, 1:1 greedy by score.
    ea = {u: edges(inc_a, u, True) for u in ua}
    eb = {u: edges(inc_b, u, False) for u in ub}
    scored: list[tuple[float, str, str]] = []
    for u in ua:
        for w in ub:
            if kind(u) != kind(w):
                continue
            inter = sum((ea[u] & eb[w]).values())
            union = sum((ea[u] | eb[w]).values())
            j = inter / union if union else 0.0
            if j >= _FUZZY_MIN:
                scored.append((j, u, w))
    fuzzy: dict[str, str] = {}
    used: set[str] = set()
    for _j, u, w in sorted(scored, key=lambda t: -t[0]):
        if u not in fuzzy and w not in used:
            fuzzy[u] = w
            used.add(w)
    return exact, fuzzy


# ── Wire endpoint diff (task #10) ──────────────────────────────────────
#
# Validated prototype: .tmp/probe_wirediff.py (20 corpus pairs). The engine
# below ports that algorithm to terminal granularity so it can key on the
# SINK (input) terminal, per the task spec, instead of just node pairs.


def _effective_sinks(
    graph: InMemoryVIGraph,
    vi: str,
    structs: set[str],
) -> dict[str, tuple[WireEnd, WireEnd, frozenset[str]]]:
    """Each wire's two ends, keyed by the terminal the wire ends at.

    A wire ends where it connects: a node's terminal, or a structure's border
    terminal (an outer tunnel terminal, a frame's inner face, the selector, a
    loop's count or stop terminal). Only the structures in ``structs`` -- the
    ones that exist in this version alone, which wrap or unwrap code -- are
    looked through: ``get_wires(vi, include_internal=True)`` gives a tunnel's
    outer<->inner pairing as self-loops on the structure node, and each real
    producer's wire is followed forward through a chain of those pairings to the
    terminal it ultimately feeds, so code wrapped in a new case/loop keeps its
    producer->consumer identity and re-indentation is invisible to the diff.

    Returns sink TERMINAL id -> (source end, sink end, crossed), where
    ``crossed`` is the set of structure uids the followed path threaded through.
    That set is the containment sieve's input: a wire whose path crosses an
    ADDED or REMOVED structure is an enclosure artifact (the wire is logically
    unchanged; it was just wrapped), so it must be suppressed. A LabVIEW input
    terminal takes exactly one wire, so each sink has a single producer.
    """
    wires = graph.get_wires(vi, include_internal=True)

    # terminal id -> its owning node id (raw, qualified) — from BOTH sides of
    # every wire, so a terminal is known whether it's ever a source or dest.
    owner: dict[str, str] = {}
    # terminal id -> dest ends of every wire sourced there (the "adjacency").
    out_edges: dict[str, list[WireEnd]] = {}
    for w in wires:
        owner[w.source.terminal_id] = w.source.node_id
        owner[w.dest.terminal_id] = w.dest.node_id
        out_edges.setdefault(w.source.terminal_id, []).append(w.dest)

    def struct_owner(term_id: str) -> str | None:
        node_id = owner.get(term_id)
        if node_id is None:
            return None
        uid = uid_of(node_id)
        return uid if uid in structs else None

    bridges = tunnel_bridges(graph.iter_nodes(vi))
    sinks: dict[str, tuple[WireEnd, WireEnd, frozenset[str]]] = {}
    for w in wires:
        if (
            w.source.terminal_id,
            w.dest.terminal_id,
        ) in bridges or uid_of(w.source.node_id) in structs:
            continue  # a tunnel's own pair, or a structure contracted through
        # DFS forward through struct-owned terminals to real sinks, carrying
        # the set of structure uids each path has threaded through so far.
        seen: set[str] = set()
        stack: list[tuple[WireEnd, frozenset[str]]] = [(w.dest, frozenset())]
        while stack:
            dest_end, crossed = stack.pop()
            term_id = dest_end.terminal_id
            if term_id in seen:
                continue
            seen.add(term_id)
            owning_struct = struct_owner(term_id)
            if owning_struct is not None:
                crossed2 = crossed | {owning_struct}
                for nxt in out_edges.get(term_id, []):
                    stack.append((nxt, crossed2))
            else:
                sinks[term_id] = (w.source, dest_end, crossed)
    return sinks


def _point_rect(layout: Layout | None, uid: str) -> Rect | None:
    """A terminal's connection-point CENTER, widened to a zero-size ``Rect``
    -- ``ElementChange.bounds``/``bounds_before`` are ``Rect`` (node bounding
    boxes), but a wire endpoint has only a point (``Layout.terminal_centers``).
    A degenerate rect lets the viewer treat it identically to a node highlight
    (a single-pixel box) with no new field on ``ElementChange``."""
    if layout is None:
        return None
    center = layout.terminal_centers.get(uid)
    return (center[0], center[1], center[0], center[1]) if center else None


def _wire_path(
    layout: Layout | None,
    wires: list[Wire],
    sink_uid: str,
) -> list[Point] | None:
    """The FAITHFUL polyline of the drawn wire INTO ``sink_uid`` (a raw sink
    terminal uid) — the exact points ``render/scene.py`` draws.

    Uses the IMMEDIATE non-internal wire whose destination is ``sink_uid`` (the
    actual drawn wire), NOT any contracted effective source — this overlay must
    trace the real wire. ``Layout.wire_by_uid`` supplies LabVIEW's COMPLETE
    decoded polyline (source center -> recorded bends -> sink center), used
    VERBATIM — the same geometry scene.py draws. When it is absent (the decode
    failed / auto-route fallback) the polyline is just the two endpoint centers
    (a straight segment — fine for an overlay). Returns None when layout is
    absent or an endpoint center is missing (an input terminal takes exactly one
    wire, so the first match is the wire)."""
    if layout is None:
        return None
    for w in wires:
        if uid_of(w.dest.terminal_id) != sink_uid:
            continue
        full = layout.wire_by_uid.get(sink_uid)
        if full is not None:
            return list(full)
        src_center = layout.terminal_centers.get(uid_of(w.source.terminal_id))
        sink_center = layout.terminal_centers.get(sink_uid)
        if src_center is None or sink_center is None:
            return None
        return [src_center, sink_center]
    return None


# An element "owns" the wires incident to it: for an added/removed node,
# constant, or terminal, every incident wire is itself new/gone, so it belongs
# to that element's add/remove — drawn as its ``chain_paths`` AND suppressed from
# the standalone wire diff (don't-describe-twice). The ONLY thing that differs
# per kind is how a wire is tested as "incident": a node/constant matches on the
# endpoint NODE uid, an FP terminal on the endpoint TERMINAL uid (a terminal's
# wire endpoint node is the always-unchanged VI ``__self__``, not the terminal).
# So ownership is expressed once, as a wire-match predicate, and both the chain
# geometry and the suppression key derive from it.
_WireMatch = Callable[[Wire], bool]


def _node_incident(node_uid: str) -> _WireMatch:
    """Match a wire incident to ``node_uid`` (as source OR sink node)."""
    return lambda w: node_uid in (uid_of(w.source.node_id), uid_of(w.dest.node_id))


def _term_incident(term_uid: str) -> _WireMatch:
    """Match a wire incident to the FP terminal ``term_uid`` (source OR sink
    terminal) — the key an FP terminal needs, since its endpoint node is the
    shared ``__self__`` VI node rather than the terminal itself."""
    return lambda w: (
        term_uid in (uid_of(w.source.terminal_id), uid_of(w.dest.terminal_id))
    )


def _incident_wires(wires: list[Wire], match: _WireMatch) -> list[Wire]:
    """Every wire matched by ``match`` — one element's incident ("owned") set."""
    return [w for w in wires if match(w)]


def _chain(
    layout: Layout | None,
    wires: list[Wire],
    match: _WireMatch,
) -> tuple[list[list[Point]] | None, list[str] | None]:
    """An element's wire "chain", drawn in its add/remove colour: the polyline
    of every drawable wire matched by ``match`` and the uid of the sink it ends
    at (``ElementChange.chain_paths`` / ``chain_sinks``, in the same order). A
    wire is keyed by its sink terminal (an input takes one wire, so sinks are
    unique across the incident set). Both None when layout is absent or no
    incident wire is drawable."""
    if layout is None:
        return None, None
    paths: list[list[Point]] = []
    sinks: list[str] = []
    for w in _incident_wires(wires, match):
        sink = uid_of(w.dest.terminal_id)
        path = _wire_path(layout, wires, sink)
        if path is not None:
            paths.append(path)
            sinks.append(sink)
    return (paths, sinks) if paths else (None, None)


def _node_bounds(layout: Layout | None, uid: str) -> Rect | None:
    """A drawn element's absolute-pixel bounds from ``Layout.node_bounds``, keyed
    by its raw uid — the box every change highlight (node, constant, terminal)
    draws from. None when the graph was loaded without layout. (Terminals are in
    ``node_bounds`` too, keyed by their BD terminal uid — see render/scene.py.)"""
    return layout.node_bounds.get(uid) if layout is not None else None


# ── Change-kind registry ─────────────────────────────────────────────────────
# The ``ElementChange.kind`` taxonomy in ONE place, so the wire diff and the
# netlist tree derive their per-kind behaviour from named sets instead of the
# hand-synced literal tuples that used to be scattered through this file (the two
# ``("node","wire",…)`` filters in ``_netlist_diff`` drifted apart by a lone
# ``"structure"``). Membership:
#   • _LEAF_KINDS  — a leaf ROW in the containment tree.
#   • _TREE_KINDS  — everything IN that tree (leaves + the structure folders);
#     ``"frame"``/``"value"`` are handled separately, so they're deliberately out.
#   • _FRAME_KINDS — the frame-selector changes handled outside the tree.
# The per-kind netlist leaf-text renderer is ``_LEAF_TEXT`` (below, once its
# helpers exist). Adding a kind = update these sets + its detection pass — no
# hand-synced tuple to keep in step. (Wire-suppression needs NO per-kind knob
# here: an added/removed node/constant/tunnel endpoint falls out of "endpoint
# node not in the wire diff's ``unchanged`` set"; only added/removed FP terminals
# — sub-node elements sharing the ``__self__`` node — are passed in explicitly as
# ``changed_terms``; see ``_unstable_endpoint``.)
_LEAF_KINDS = frozenset(
    {
        "node",
        "wire",
        "constant",
        "terminal",
        "property",
        "connector_pane",
        "tunnel",
    }
)
_TREE_KINDS = _LEAF_KINDS | frozenset({"structure"})
_FRAME_KINDS = frozenset({"frame", "value"})

# Property field -> its popover GROUP rank (Version=0 < Execution=1 < ... <
# Kind=5), so property diff rows order the SAME as the properties popover
# (properties_panel.py buildPanel's group order; within a group both the
# popover and ``_netlist_diff``'s ``_sort_key`` sort alphabetically by field).
# Only the diffable fields need a rank; anything else falls to 9 (after the
# known groups, still alpha). Connector-pane changes LEAD ahead of all
# properties (see ``_sort_key``). Both are VI-level (container-less) AUTHORED
# changes rendered at the tree's ROOT. (VI HEALTH is omitted from the diff
# entirely -- an emergent characteristic, not an authored change.)
_PROPERTY_GROUP_RANK: dict[str, int] = {
    "lock_state": 0,
    **{f: 1 for f in ("priority", "reentrancy", "exec_system")},
    **{f: 1 for f in CURATED_PROPERTY_FLAGS},
    "typedef_status": 5,
    **{f: 5 for f in CURATED_KIND_FLAGS},
}


def _unstable_endpoint(
    entry: _SinkEntry | None,
    dest_node_key: str,
    stable_nodes: set[str],
    changed_terms: set[str],
) -> bool:
    """Whether either end of this contracted wire is NOT a stable operation
    boundary — so the wire is that endpoint's own story, not a standalone wire
    change (don't-describe-twice). One test covers every case:

    * a wire endpoint whose NODE isn't in ``stable_nodes`` (the unchanged/matched
      operations + the VI's ``__self__``): an added or removed node, a CONSTANT
      or a tunnel/non-operation node — none are stable producers/consumers a wire
      change should be reported between. (This subsumes the old "sink not
      unchanged" skip AND the "source not unchanged" downgrade.)
    * a wire endpoint whose TERMINAL is an added/removed FP terminal
      (``changed_terms``): terminals hang off the always-stable ``__self__``
      node, so the node test can't see them — this is the one sub-node case.

    Uses the CONTRACTED ends, so it's robust to tunnel routing. A new sub-node
    kind (e.g. mux field terminals) joins ``changed_terms``; nothing else here
    changes."""
    if entry is None:
        return False
    src, sink = entry[2], entry[3]
    # Use the CANON'd node keys (base-space; the VI self-node folded to the
    # ``__self__`` sentinel) — ``entry[0]`` is the canon'd source key and
    # ``dest_node_key`` the canon'd sink key. Raw ``uid_of(node_id)`` would read
    # the self-node as its (now path-based, version-varying) vi_key and never
    # match ``stable_nodes``'s ``__self__``, suppressing every connector-pane wire.
    return (
        entry[0] not in stable_nodes
        or dest_node_key not in stable_nodes
        or uid_of(src.terminal_id) in changed_terms
        or uid_of(sink.terminal_id) in changed_terms
    )


# One contracted sink: (canonical source node key, source terminal key, raw
# source end, raw sink end, canonical crossed-structure uids).
_SinkEntry = tuple[str, object, WireEnd, WireEnd, frozenset[str]]


def _sink_sort_key(key: tuple[str, object]) -> tuple:
    node_key, term_key = key
    if isinstance(term_key, int):
        term_rank: tuple = (0, term_key)
    elif isinstance(term_key, str):
        term_rank = (1, term_key)
    else:
        term_rank = (2, "")
    return (uid_sort(node_key), term_rank)


# The border terminals a structure has one of: named by their kind alone.
_SINGLE_BORDERS = (TUNNEL_CLASS_CASE_SEL, TUNNEL_CLASS_LMAX, TUNNEL_CLASS_PARALLEL)


def _wire_changes(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    va: str,
    vb: str,
    a: dict[str, _ElemInfo],
    b: dict[str, _ElemInfo],
    exact: dict[str, str],
    fuzzy: dict[str, str],
    layout_a: Layout | None,
    layout_b: Layout | None,
    identity: TunnelIdentity,
    names_a: NetNames,
    names_b: NetNames,
    changed_terms: set[str] | None = None,
) -> list[ElementChange]:
    """Wire endpoint diff (task #10), keyed on the SINK (input) terminal.

    A wire is compared on the terminals it connects. A structure's border
    terminal is an ordinary wire end: each frame's wire into a case output
    tunnel is its own wire, and a change on it is located in that frame. Wires
    are followed THROUGH only a structure that exists in one version alone
    (wrapping code in a new structure, or unwrapping it, is that structure's
    change and no wire's). A tunnel added or removed, and a Conditional tunnel's
    condition wire, belong to the tunnel's own change (``_struct_tunnel_changes``).

    For every input terminal belonging to an UNCHANGED (common/matched) real
    node or structure border, compare its source between versions:

      base None  -> head X       : "added"
      base X     -> head None    : "removed"
      base X     -> head Y (X!=Y): "modified" -- but ONLY between two
        unchanged nodes; if the new source is an added node, or the old
        source a removed node, that half is already the node's own add/
        remove story (don't-describe-twice), so it's skipped here.

    Reuses the SAME node matching ``diff_uid`` already computed
    (``exact``/``fuzzy``) for canonical cross-version node identity.
    """
    structs_a = {u for u, entry in a.items() if entry.kind == "structure"}
    structs_b = {u for u, entry in b.items() if entry.kind == "structure"}

    # Non-internal (drawn) wires per version — for faithful wire-path overlay.
    wires_a = graph_a.get_wires(va, include_internal=False)
    wires_b = graph_b.get_wires(vb, include_internal=False)

    h2b = {**exact, **fuzzy}  # base uid -> head uid
    b_of_h = {h: bs for bs, h in h2b.items()}  # head uid -> base uid
    matched_a = set(h2b.keys())
    matched_b = set(h2b.values())
    # STABLE nodes (base-space): the SAME logical operation on both sides —
    # common (identical uid) or exact/fuzzy-matched — plus the VI's own
    # ``__self__`` boundary. A wire endpoint whose node is NOT here is an added/
    # removed op, a constant, or a tunnel/non-operation: never a stable producer
    # or consumer a wire change should be reported between (see ``_unstable_endpoint``).
    unchanged = (a.keys() & b.keys()) | matched_a | {"__self__"}

    # CHANGED structures (base-space): cases/loops/sequences that are genuinely
    # added (head-only, unmatched) or removed (base-only, unmatched). These are
    # the enclosures whose appearance/disappearance re-wraps otherwise-
    # unchanged wiring — the containment sieve (below) drops any wire whose
    # contracted path threads through one of them.
    removed_struct = {u for u in structs_a if u not in b and u not in matched_a}
    added_struct = {u for u in structs_b if u not in a and u not in matched_b}
    changed_structs = removed_struct | {b_of_h.get(u, u) for u in added_struct}

    def canon(node_id: str, vi_self: str, base_side: bool) -> str:
        # The VI's own connector-pane/self node id is a qualified-name STRING
        # (the vi_name itself, not "{vi}::{uid}") that can flip on library
        # requalification (e.g. "…lvlib:Foo.vi" -> "Foo.vi"), producing
        # phantom wire changes. Canonicalize it to a fixed sentinel so a pure
        # requalification yields identical identity on both sides.
        if node_id == vi_self:
            return "__self__"
        uid = uid_of(node_id)
        return uid if base_side else b_of_h.get(uid, uid)

    def _other_pane_endpoints(
        src_node_id: str,
        dest_node_id: str,
        vi_self: str,
        from_base: bool,
    ) -> list[str] | None:
        """This wire's source+sink NODE uids, translated to the OTHER pane's
        rendered SVG ``data-node`` identity -- the cross-pane reveal key a
        wire change otherwise carries no endpoint identity for at all (a
        wire's own location only ever addresses its OWN pane; see
        ``ElementChange.endpoints``). ``from_base`` says which side (base/
        head) ``src_node_id``/``dest_node_id`` come from -- the OTHER pane is
        the opposite. Unlike ``canon`` (which folds BOTH sides down into one
        base-space key for comparison, defaulting an unmatched head uid to
        itself), this must answer "does the other pane actually have this
        node, and if so under what uid" -- so a genuinely unmatched endpoint
        has to come back as None, not a dangling uid the viewer could never
        find on screen. The VI's own connector-pane boundary node has no
        ``data-node`` in either pane's SVG (same boundary ``canon`` maps to
        the ``__self__`` sentinel for), so it always drops out below.
        Otherwise: a uid LabVIEW kept IDENTICAL across versions needs no
        translation (the same string already exists in both panes' SVG);
        anything else goes through the exact/fuzzy dataflow match already
        computed above (``h2b``/``b_of_h``) -- the SAME cross-version node
        identity every other locality/label lookup in this function uses.
        """

        def other(node_id: str) -> str | None:
            if node_id == vi_self:
                return None
            uid = uid_of(node_id)
            if from_base:
                return uid if uid in b else h2b.get(uid)
            return uid if uid in a else b_of_h.get(uid)

        found = [u for u in (other(src_node_id), other(dest_node_id)) if u]
        return found or None

    # Constant sources render by their VALUE (e.g. "5"), matching how the
    # netlist's ``_resolve_source_gn`` renders the same wire -- diff and
    # netlist must read a constant-fed wire identically.
    consts_a = {
        c.id: (c.label or _const_value_str(c)) for c in graph_a.get_constants(va)
    }
    consts_b = {
        c.id: (c.label or _const_value_str(c)) for c in graph_b.get_constants(vb)
    }
    self_terms_a = graph_a.get_inputs(va, public_only=False) + graph_a.get_outputs(
        va, public_only=False
    )
    self_terms_b = graph_b.get_inputs(vb, public_only=False) + graph_b.get_outputs(
        vb, public_only=False
    )

    def border_name(
        end: WireEnd, elems: dict[str, _ElemInfo]
    ) -> tuple[str | None, str] | None:
        """A structure border end's name: what it carries (a tunnel's outside
        wire, by the terminal at its other end) or None, and its kind in
        LabVIEW's words. None when ``end`` is not a border of a structure."""
        entry = elems.get(uid_of(end.node_id))
        if entry is None or entry.kind != "structure":
            return None
        tt = next((t for t in entry.op.terminals if t.id == end.terminal_id), None)
        if tt is None:
            return None
        graph_x, wires_x = (graph_a, wires_a) if elems is a else (graph_b, wires_b)
        # A tunnel's inner face is named by what its outside wire carries; any
        # other border terminal by its LabVIEW name.
        carried = (
            carried_name(graph_x, wires_x, tt.paired_id)
            if isinstance(tt, TunnelTerminal)
            and tt.boundary == "inner"
            and tt.paired_id
            else None
        )
        return carried, border_terminal_name(entry.op, tt)

    def label_of(
        end: WireEnd,
        vi_self: str,
        elems: dict[str, _ElemInfo],
        self_terms: list[Terminal],
        consts: Mapping[str, str],
    ) -> str:
        """Human label for a wire endpoint. ``Wire.end.name`` is the owning
        NODE's display name (see ``get_wires``), not the per-terminal name,
        so recover the real terminal display name from the owning node's
        (or the VI's own connector-pane's) terminal list."""
        term_key = end.index if end.index is not None else end.name
        terminals: list[Terminal] = []
        owner_label: str | None = None
        if (border := border_name(end, elems)) is not None:
            return border[0] or border[1]
        if end.node_id == vi_self:
            terminals = self_terms
        else:
            entry = elems.get(uid_of(end.node_id))
            if entry is not None:
                terminals = entry.op.terminals
                node_word = (
                    get_display_name(entry.op.node_type) if entry.op.node_type else None
                )
                owner_label = _data_node_title(entry) or entry.op.name or node_word
        for t in terminals:
            match = (
                t.index == term_key if isinstance(term_key, int) else t.name == term_key
            )
            if not match:
                continue
            # Resolve the terminal's identity — an nMux output reads its struct/
            # class FIELD net (e.g. ``isSkipped``), everything else its own
            # display name — stamped once at load (op_walk.stamp_nmux_lane_names).
            if (name := _terminal_display_name(t)) is not None:
                return name
        return (
            consts.get(end.node_id)
            or owner_label
            or end.name
            or end.node_id.split("::")[-1]
        )

    def end_placement(
        graph: InMemoryVIGraph, elems: dict[str, _ElemInfo], end: WireEnd
    ) -> tuple[Location, str | None]:
        """Where a wire end sits, from its terminal: its node's location, and
        for a frame's inner tunnel face that frame; plus the structure that
        holds the end when it is a border terminal inside it (an inner face, a
        loop's conditional terminal), else None."""
        entry = elems.get(uid_of(end.node_id))
        location = entry.location if entry is not None else ()
        if entry is None or entry.kind != "structure":
            return location, None
        op = entry.op
        if graph.inside_face(end.terminal_id) is not None:
            position = face_frame_position(graph, op, end.terminal_id)
            if position is not None:
                location = frame_location(op, location, position)
            return location, uid_of(op.id)
        if isinstance(op, LoopNode) and end.terminal_id == op.stop_condition_terminal:
            return location, uid_of(op.id)
        return location, None

    def net_label(graph: InMemoryVIGraph, names: NetNames, end: WireEnd) -> str | None:
        """The wire end written as the netlist's node lines write it
        (``DAQmx Write.vi#4.task out``, ``flat-sequence#3429.out28``); None when
        the netlist holds no net for that terminal."""
        ref = terminal_net_ref(graph, end.terminal_id)
        if ref is None or (
            isinstance(ref, NodeTerminal) and ref.node_uid not in names.names_by_uid
        ):
            return None
        return ref_render(ref, names, qualified=True)

    def unnamed_border(
        end: WireEnd, elems: dict[str, _ElemInfo], graph: InMemoryVIGraph
    ) -> bool:
        """Whether ``end`` is a tunnel that reads only as its kind (``tunnel``,
        ``last value tunnel``), not by what it carries: a structure has many,
        where it has one case selector, count terminal or parallel instances
        terminal."""
        border = border_name(end, elems)
        term = graph.get_terminal(end.terminal_id)
        return (
            border is not None
            and border[0] is None
            and isinstance(term, TunnelTerminal)
            and term.tunnel_type not in _SINGLE_BORDERS
        )

    def keyed_sinks(
        graph: InMemoryVIGraph,
        vi: str,
        contracted: set[str],
        vi_self: str,
        base_side: bool,
    ) -> dict[tuple[str, object], _SinkEntry]:
        raw = _effective_sinks(graph, vi, contracted)
        out: dict[tuple[str, object], _SinkEntry] = {}

        elems = a if base_side else b
        tunnel_ids = {
            t.id
            for entry in elems.values()
            if entry.kind == "structure"
            for t in entry.op.terminals
            if isinstance(t, TunnelTerminal)
        }

        def term_ident(end: WireEnd) -> object:
            # A tunnel terminal (outer, or one frame's inner face) is named by
            # its uid; any other terminal by its index, as a node's is.
            if end.terminal_id in tunnel_ids:
                uid = uid_of(end.terminal_id)
                return ("tunnel", uid if base_side else identity.renames.get(uid, uid))
            if end.index is None and end.node_id == vi_self:
                # The VI's own terminal: its end is named after the VI's file,
                # which two versions need not share.
                return uid_of(end.terminal_id)
            return end.index if end.index is not None else end.name

        for src_end, dest_end, crossed in raw.values():
            node_key = canon(dest_end.node_id, vi_self, base_side)
            term_key = term_ident(dest_end)
            src_key = canon(src_end.node_id, vi_self, base_side)
            src_term_key = term_ident(src_end)
            # Canonicalize crossed structure uids to base-space so they compare
            # against ``changed_structs`` (a structure LabVIEW re-keyed is not a
            # changed structure — only genuinely added/removed ones are).
            crossed_canon = frozenset(
                u if base_side else b_of_h.get(u, u) for u in crossed
            )
            out[(node_key, term_key)] = (
                src_key,
                src_term_key,
                src_end,
                dest_end,
                crossed_canon,
            )
        return out

    sinks_a = keyed_sinks(graph_a, va, removed_struct, va, True)
    sinks_b = keyed_sinks(graph_b, vb, added_struct, vb, False)

    cterms = (changed_terms or set()) | identity.owned

    changes: list[ElementChange] = []
    for key in sorted(set(sinks_a) | set(sinks_b), key=_sink_sort_key):
        entry_a = sinks_a.get(key)
        entry_b = sinks_b.get(key)

        # CONTAINMENT SIEVE (sieve #3): if the base- or head-side contracted
        # path threads through a genuinely added/removed structure, this wire
        # is an ENCLOSURE artifact — the wire is logically unchanged; it was
        # merely wrapped in (or unwrapped from) a new structure. Founding law:
        # wrapping unchanged nodes in a new structure is NOT a change. Drop it.
        if (entry_a is not None and entry_a[4] & changed_structs) or (
            entry_b is not None and entry_b[4] & changed_structs
        ):
            continue

        src_id_a = (entry_a[0], entry_a[1]) if entry_a else None
        src_id_b = (entry_b[0], entry_b[1]) if entry_b else None
        if src_id_a == src_id_b:
            continue  # same effective source (or same absence) -- unchanged

        # DON'T-DESCRIBE-TWICE: drop an endpoint that isn't a stable operation
        # boundary (its node is added/removed/constant/tunnel, or its terminal is
        # an added/removed FP terminal) — that element already owns the wire (it
        # draws it as its chain), so what's LEFT is the genuine add/remove of the
        # OTHER endpoint. ONE check unifies the three parallel suppression paths
        # this used to carry (sink-not-unchanged skip, source-not-unchanged
        # downgrade, terminal-owned). See ``_unstable_endpoint``.
        nulled_a = _unstable_endpoint(entry_a, key[0], unchanged, cterms)
        nulled_b = _unstable_endpoint(entry_b, key[0], unchanged, cterms)
        if nulled_a:
            entry_a = None
        if nulled_b:
            entry_b = None
        if entry_a is None and entry_b is None:
            continue  # both endpoints are already their own added/removed story

        # CONTRACTION-PHANTOM GUARD: this reads as added/removed ONLY because the
        # OTHER endpoint was NULLED (its source became an added/removed node),
        # AND the SURVIVING endpoint reaches the sink THROUGH a structure: its
        # ``crossed`` set is non-empty (its "source" was followed PAST a new or
        # removed structure to a node that ISN'T the sink's real producer), or
        # one of its ends is the border terminal of a structure both versions
        # have (a tunnel, a frame's face) that the nulled node was wired to. So an
        # operand inserted/removed upstream of that structure fabricates an
        # add/remove on a sink whose real (immediate) wire never moved; the
        # added/removed operand already owns the rewiring. Suppress.
        # Left untouched: a genuine change whose survivor is DIRECTLY wired (empty
        # ``crossed``, no border end -- the validated run.vi residual); a REAL
        # deletion where the other endpoint was genuinely absent, not nulled
        # (``other_nulled`` False,
        # so a deleted wire through a structure still reports); and a modified wire
        # between two stable nodes (both survive -> ``survivor`` None).
        survivor, other_nulled = (
            (entry_a, nulled_b)
            if entry_b is None and entry_a is not None
            else (entry_b, nulled_a)
            if entry_a is None and entry_b is not None
            else (None, False)
        )
        if survivor is not None and other_nulled:
            survivor_structs = structs_a if entry_b is None else structs_b
            if survivor[4] or any(
                uid_of(end.node_id) in survivor_structs for end in survivor[2:4]
            ):
                continue

        if entry_a is None:
            change = "added"
        elif entry_b is None:
            change = "removed"
        else:
            change = "modified"

        # Faithful wire polyline: the wire lives in the version matching its
        # change — removed → base, added & modified → head. A "modified" wire
        # ALSO carries the OLD (base) routing so the viewer can dash it.
        path_before: list[Point] | None = None
        path_before_sink: str | None = None
        if change == "removed":
            assert entry_a is not None
            dest_end = entry_a[3]
            sink_label = label_of(dest_end, va, a, self_terms_a, consts_a)
            if unnamed_border(dest_end, a, graph_a):
                sink_label = net_label(graph_a, names_a, dest_end) or sink_label
            old_label = label_of(entry_a[2], va, a, self_terms_a, consts_a)
            bounds = _point_rect(layout_a, uid_of(dest_end.terminal_id))
            bounds_before = _point_rect(layout_a, uid_of(entry_a[2].terminal_id))
            # The gutter (-) already says "removed" -- so render the connection
            # exactly like an added wire (sink <- source), not "(was ...)". In the
            # ASCII netlist this becomes "- sink = source" (the same port=net form
            # every node input uses), instead of the nonsensical "(was = source)"
            # the old "was ←" wording produced once ← was ASCII-mapped to =.
            detail = f"← {old_label}"
            path = _wire_path(layout_a, wires_a, uid_of(dest_end.terminal_id))
            # Own pane is base (removed) -- reveal the OTHER (head) pane's
            # frame around this wire's surviving endpoint(s).
            endpoints = _other_pane_endpoints(
                entry_a[2].node_id,
                entry_a[3].node_id,
                va,
                True,
            )
        else:
            assert entry_b is not None
            dest_end = entry_b[3]
            sink_label = label_of(dest_end, vb, b, self_terms_b, consts_b)
            if unnamed_border(dest_end, b, graph_b):
                sink_label = net_label(graph_b, names_b, dest_end) or sink_label
            new_label = label_of(entry_b[2], vb, b, self_terms_b, consts_b)
            bounds = _point_rect(layout_b, uid_of(dest_end.terminal_id))
            path = _wire_path(layout_b, wires_b, uid_of(dest_end.terminal_id))
            # Own pane is head (added & modified alike) -- reveal the OTHER
            # (base) pane's frame around this wire's surviving endpoint(s).
            endpoints = _other_pane_endpoints(
                entry_b[2].node_id,
                entry_b[3].node_id,
                vb,
                False,
            )
            if change == "added":
                bounds_before = None
                detail = f"← {new_label}"
            else:
                assert entry_a is not None
                old_label = label_of(entry_a[2], va, a, self_terms_a, consts_a)
                if old_label == new_label:
                    # Bare names that read the same: name both ends by their
                    # owner, as the node lines do.
                    now = net_label(graph_b, names_b, entry_b[2])
                    was = net_label(graph_a, names_a, entry_a[2])
                    if now is not None and was is not None:
                        new_label, old_label = now, was
                bounds_before = _point_rect(
                    layout_a,
                    uid_of(entry_a[2].terminal_id),
                )
                detail = f"← {new_label} (was {old_label})"
                path_before = _wire_path(
                    layout_a,
                    wires_a,
                    uid_of(entry_a[3].terminal_id),
                )
                path_before_sink = uid_of(entry_a[3].terminal_id)

        # Locality: the SINK node's own already-stamped context (see
        # ``_collect_elements``) — removed uses the base-side map (a), added/
        # modified the head-side map (b), matching every other locality
        # convention in this module. None for the VI's own connector-pane
        # boundary terminal (it's not in either map — correctly top-level).
        loc_map = a if change == "removed" else b
        loc_entry = loc_map.get(uid_of(dest_end.node_id))
        container_uid = loc_entry.container_uid if loc_entry is not None else None
        # Each side's location: the sink's, in that side's map -- a frame's inner
        # face is in its frame.
        location_after = (
            end_placement(graph_b, b, entry_b[3])[0] if entry_b is not None else None
        )
        location_before = (
            end_placement(graph_a, a, entry_a[3])[0] if entry_a is not None else None
        )
        own_graph, own_elems = (graph_a, a) if change == "removed" else (graph_b, b)
        if (holder := end_placement(own_graph, own_elems, dest_end)[1]) is not None:
            container_uid = holder

        changes.append(
            ElementChange(
                uid_of(dest_end.terminal_id),
                dest_end.terminal_id,
                "wire",
                change,
                sink_label,
                bounds,
                bounds_before=bounds_before,
                detail=detail,
                path=path,
                path_before=path_before,
                path_before_sink=path_before_sink,
                container_uid=container_uid,
                location_after=location_after,
                location_before=location_before,
                endpoints=endpoints,
            )
        )
    return changes


def _constant_locality(
    c: Constant,
    elements: dict[str, _ElemInfo],
) -> tuple[str | None, Location]:
    """A constant's locality from its IMMEDIATE parent/frame (``Constant``
    only carries ONE level of containment — ``parent``/``frame`` — unlike a
    graph node, which ``_collect_elements`` walks with the FULL ancestor
    context already threaded through). Looks up that parent structure's own
    already-stamped ``_ElemInfo`` and extends it by one step if the
    parent is an interactive structure (Case/stacked Sequence, matching
    ``is_interactive_struct``); a Loop/flat-Sequence parent contributes no
    step, so the constant just inherits that structure's own locality
    unchanged (identical scoping to ``_collect_elements``'s own recursion)."""
    if c.parent is None:
        return None, ()
    struct_uid = uid_of(c.parent)
    entry = elements.get(struct_uid)
    if entry is None:
        return None, ()
    if is_interactive_struct(entry.op):
        position = frame_position(frames_of(entry.op) or [], c.frame)
        if position is not None:
            return struct_uid, (*entry.location, frame_step(entry.op, position))
    return entry.container_uid, entry.location


# ── Frame set diff (frame added/removed/value-changed) ─────────────────
#
# Within a Case/Sequence structure matched across versions (same UID, or
# matched by ``_match_elements``'s exact/fuzzy dataflow identity), diff the
# FRAME SET (``diff_frames.match_frames``). Individual node/wire changes inside
# a frame are already reported by the passes above (per-node UID matching,
# per-sink wire diff) — this only reports the frame CONTAINER itself: a whole
# frame appearing/disappearing, or the same frame's selector/index changing.


def _frame_element_label(op: AnyGraphNode) -> str:
    """Words naming the ELEMENT a frame change IS, by the owning structure's
    kind ("case frame"/"event frame"/…) — so the flat-list row reads glyph+words
    like every other row, with the frame's value carried as subtext."""
    if isinstance(op, CaseStructureNode):
        return "case frame"
    if isinstance(op, SequenceNode):
        return "sequence frame"
    if isinstance(op, EventStructureNode):
        return "event frame"
    if isinstance(op, DisableStructureNode):
        return "disable frame"
    return "frame"


def _frame_content_uids(
    graph: InMemoryVIGraph,
    struct_node: AnyGraphNode,
    position: int,
    vi_name: str,
) -> set[str]:
    """Every node and constant UID contained anywhere in frame ``position`` of
    ``struct_node`` — recursing into nested structures' frames AND loop/IPES
    bodies via :func:`_collect_elements` (its child-locating pass, minus the
    locality bookkeeping), matching how the diff tree itself is built, plus the
    constants on those diagrams. This set is the frame's CONTENT identity: a
    frame whose value changed but whose contents stayed keeps (most of) this
    set, letting two frames be recognised as the-same-frame-renamed."""
    frames = frames_of(struct_node) or []
    frame = frames[position]
    children = _frame_child_nodes(graph, struct_node, vi_name).get(
        frame_key(frame, position), []
    )
    tmp: dict[str, _ElemInfo] = {}
    _collect_elements(graph, vi_name, children, tmp)
    uids = set(tmp.keys())
    struct_uid = uid_of(struct_node.id)
    for c in graph.get_constants(vi_name):
        if c.parent is None:
            continue
        parent = uid_of(c.parent)
        if parent in tmp or (
            parent == struct_uid and frame_position(frames, c.frame) == position
        ):
            uids.add(uid_of(c.id))
    return uids


def _mk_frame_change(
    entry: _ElemInfo,
    position: int,
    kind: str,
    change: str,
    *,
    location_after: Location | None,
    location_before: Location | None,
    detail: str | None = None,
) -> ElementChange:
    """Assemble one frame-set ElementChange — the SINGLE place a frame change's
    key, id, container and label are built, reused for added/removed/modified
    across every frame-bearing structure kind. ``entry``/``position`` name the
    frame the change is reported on (the after frame, or the before frame of a
    removed one); the caller gives each side's location."""
    op = entry.op
    frame = (frames_of(op) or [])[position]
    key = frame_match_key(frame)
    return ElementChange(
        key,
        f"{op.id}::frame::{key}",
        kind,
        change,
        frame_display(frame, op),
        detail=detail,
        container_uid=uid_of(op.id),
        location_after=location_after,
        location_before=location_before,
        element=_frame_element_label(op),
    )


def _struct_frame_changes(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    va: str,
    vb: str,
    entry_a: _ElemInfo,
    entry_b: _ElemInfo,
    matchmap: dict[str, str],
) -> tuple[list[ElementChange], FramePairs]:
    """Diff one matched frame-bearing structure's FRAME SET across versions —
    uniformly for Case / Sequence / Event / (Conditional-/Diagram-)Disable: a
    whole frame added/removed, or the SAME frame's value changed. A value change
    the frame's own key can't see (a case ``1``->``0`` rename, an event relabel,
    a range extension) is recovered by CONTENT — the frame is matched by its
    contained nodes' (dataflow-)identity — so it reads as ONE modification
    instead of an add+remove. Does NOT touch the frame's contents (already
    reported by the node/wire passes; same don't-describe-twice rule).

    Also returns the structure's ``FramePairs`` (``ChangeMap.frame_pairs``)."""
    op_a, op_b = entry_a.op, entry_b.op
    frames_a, frames_b = frames_of(op_a) or [], frames_of(op_b) or []
    match = match_frames(
        frames_a,
        frames_b,
        lambda pa: _frame_content_uids(graph_a, op_a, pa, va),
        lambda pb: _frame_content_uids(graph_b, op_b, pb, vb),
        matchmap,
    )

    def location_a(pa: int) -> Location:
        return frame_location(op_a, entry_a.location, pa)

    def location_b(pb: int) -> Location:
        return frame_location(op_b, entry_b.location, pb)

    def value_change(pa: int, pb: int) -> ElementChange:
        # The change is reported on the AFTER frame (pb); its before-side twin
        # (pa) is the SAME frame under the OLD value.
        return _mk_frame_change(
            entry_b,
            pb,
            "value",
            "modified",
            location_after=location_b(pb),
            location_before=location_a(pa),
            detail=frame_change_text(frames_a[pa], op_a, frames_b[pb], op_b),
        )

    changes = [
        value_change(pa, pb)
        for pa, pb in match.by_key
        if frame_value_changed(frames_a[pa], frames_b[pb])
    ]
    changes += [value_change(pa, pb) for pa, pb in match.by_content]
    changes += [
        _mk_frame_change(
            entry_a,
            pa,
            "frame",
            "removed",
            location_after=None,
            location_before=location_a(pa),
        )
        for pa in match.removed
    ]
    changes += [
        _mk_frame_change(
            entry_b,
            pb,
            "frame",
            "added",
            location_after=location_b(pb),
            location_before=None,
        )
        for pb in match.added
    ]
    return changes, FramePairs(uid_of(op_a.id), uid_of(op_b.id), match.pairs)


def _matched_structure_pairs(
    a: dict[str, _ElemInfo],
    b: dict[str, _ElemInfo],
    exact: dict[str, str],
    fuzzy: dict[str, str],
) -> list[tuple[_ElemInfo, _ElemInfo]]:
    """Every (base entry, head entry) pair of the SAME logical structure
    (any kind: case, loop, sequence, event, disable, In Place Element) across
    versions — same UID kept by LabVIEW, or matched by ``_match_elements``'s
    exact/fuzzy dataflow identity (a re-keyed structure). A mismatched type at
    a shared uid (LabVIEW recycling a uid for a different kind of node) is
    skipped — same guard as the constant modified-check's type guard."""
    cand = [(u, u) for u in sorted(a.keys() & b.keys(), key=uid_sort)]
    h2b = {**exact, **fuzzy}
    cand += [(u, h2b[u]) for u in sorted(h2b, key=uid_sort)]
    pairs: list[tuple[_ElemInfo, _ElemInfo]] = []
    for base_uid, head_uid in cand:
        ea, eb = a.get(base_uid), b.get(head_uid)
        if ea is None or eb is None or ea.kind != "structure":
            continue
        if type(ea.op) is not type(eb.op):
            continue
        pairs.append((ea, eb))
    return pairs


def _matched_struct_pairs(
    a: dict[str, _ElemInfo],
    b: dict[str, _ElemInfo],
    exact: dict[str, str],
    fuzzy: dict[str, str],
) -> list[tuple[_ElemInfo, _ElemInfo]]:
    """The frame-bearing (Case/Sequence/Event/Disable) subset of
    ``_matched_structure_pairs``, whose FRAME SETS can be diffed."""
    return [
        (ea, eb)
        for ea, eb in _matched_structure_pairs(a, b, exact, fuzzy)
        if frames_of(ea.op) is not None
    ]


def _condition_key(
    graph: InMemoryVIGraph,
    wires: list[Wire],
    vi_self: str,
    t: TunnelTerminal,
    to_head: Mapping[str, str],
    constants: Mapping[str, str],
) -> tuple[object, str] | None:
    """What drives a Conditional tunnel's condition terminal, comparable across
    versions: a key and the name to show (``not_x``, ``True``). The key is the
    feeding node (via ``to_head``) and name; a constant is keyed by its value
    alone. None when the tunnel isn't Conditional."""
    if t.condition_terminal is None:
        return None
    wire = condition_source(wires, t)
    if wire is None:
        return None, "unwired"
    name = condition_name(graph, wire, constants)
    if wire.source.node_id in constants:
        return ("constant", name), name
    wiring = terminal_wiring(wires, vi_self, t.condition_terminal, to_head)
    return (tuple(n for _, n, _ in wiring), name), name


def _condition_detail(
    before: tuple[object, str] | None,
    after: tuple[object, str] | None,
) -> str | None:
    """``condition ← <source>`` (plus ``(was <old>)``) when the wire driving
    a Conditional tunnel's condition is new or changed; None otherwise."""
    if after is None or (before is not None and before[0] == after[0]):
        return None
    detail = f"condition ← {after[1]}"
    if before is not None:
        detail += f" (was {before[1]})"
    return detail


def _struct_tunnel_changes(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    entry_a: _ElemInfo,
    entry_b: _ElemInfo,
    tunnels: StructureTunnels,
    wires_a: list[Wire],
    wires_b: list[Wire],
    va: str,
    vb: str,
    to_head: Mapping[str, str],
    layout_a: Layout | None,
    layout_b: Layout | None,
) -> list[ElementChange]:
    """Each changed border terminal of a matched structure — a tunnel replaced
    by a shift register, indexing toggled, Conditional set, a tunnel added or
    removed — as its OWN ``kind="tunnel"`` change, highlighted on the tunnel
    itself: ``element`` is its kind in LabVIEW's words (``shift register``),
    ``label`` what it carries (``error in``), and a modified one's ``detail``
    the kind transition (``tunnel → shift register``). A Conditional tunnel's
    condition wire belongs to the tunnel too: a new or rewired condition adds
    ``condition ← <source>`` to that tunnel's own ``detail``.

    The wire diff compares the wires on tunnel ends (``_wire_changes``); the
    kind of a tunnel and the wires of a tunnel that was added or removed, or the
    condition wire of a Conditional tunnel, are this tunnel change's. Tunnels are
    correlated across versions by ``correlate_tunnels``: by kept terminal UID,
    then by the outside wiring they carry (neighbour node + terminal, then
    neighbour node alone); whatever is left on one side only was added or
    removed."""
    pairs, removed, added = tunnels.pairs, tunnels.removed, tunnels.added
    struct_a, struct_b = uid_of(entry_a.op.id), uid_of(entry_b.op.id)
    consts_a, consts_b = constant_names(graph_a, va), constant_names(graph_b, vb)
    changes: list[ElementChange] = []

    def change(
        t: TunnelTerminal,
        kind: str,
        entry: _ElemInfo,
        struct_uid: str,
        layout: Layout | None,
        **extra: Any,
    ) -> ElementChange:
        uid = uid_of(t.id)
        graph, wires = (graph_a, wires_a) if kind == "removed" else (graph_b, wires_b)
        return ElementChange(
            uid,
            t.id,
            "tunnel",
            kind,
            carried_name(graph, wires, t.id) or "",
            _node_bounds(layout, uid),
            element=tunnel_kind_name(t),
            container_uid=entry.container_uid,
            location_after=None if kind == "removed" else entry_b.location,
            location_before=None if kind == "added" else entry_a.location,
            structure_uid=struct_uid,
            **extra,
        )

    for ta, tb in pairs:
        before, after = tunnel_kind_name(ta), tunnel_kind_name(tb)
        parts = [f"{before} → {after}"] if before != after else []
        condition = _condition_detail(
            _condition_key(graph_a, wires_a, va, ta, to_head, consts_a),
            _condition_key(graph_b, wires_b, vb, tb, {}, consts_b),
        )
        if condition is not None:
            parts.append(condition)
        if parts:
            changes.append(
                change(
                    tb,
                    "modified",
                    entry_b,
                    struct_b,
                    layout_b,
                    bounds_before=_node_bounds(layout_a, uid_of(ta.id)),
                    detail=", ".join(parts),
                )
            )
    for t in added:
        condition = _condition_detail(
            None, _condition_key(graph_b, wires_b, vb, t, {}, consts_b)
        )
        changes.append(
            change(t, "added", entry_b, struct_b, layout_b, detail=condition)
        )
    changes += [change(t, "removed", entry_a, struct_a, layout_a) for t in removed]
    return changes


# ── Constant diff (task: constants as first-class change elements) ─────
#
# Constants participate in the change-map as ``kind="constant"`` elements at ANY
# nesting depth — added/removed/modified alike — so a constant added inside a new
# case frame highlights on the diagram (box + numbered badge), lists in the flat
# CHANGES/JSON with a count, and places in the netlist tree at its true
# containment, exactly like a node change.
#
# A constant keeps its UID across saves (measured over 25 consecutive revision
# pairs of JKI VI Tester VIs: 333 of 334 constants kept theirs; the other was
# deleted), so the same UID is the same constant, whatever its value or type.
# For the rare constant that does get a new UID, leftovers are paired by NAME,
# by CONNECTION (the canonical consumer terminals it feeds), and by LOCALITY
# (location). VALUE
# is the CLASSIFIER (paired + equal → unchanged/collapsed; paired + differing →
# modified), never the identity, so a value edit reads as one modified constant
# rather than a remove+add.
#
# This pass does NOT use the generic ``correlate_by_keys`` ladder (which the
# terminal pass does): its final tier is a value+type+locality MULTISET
# CANCELLATION (identical unnamed constants in the same frame simply annihilate,
# emitting nothing), not the 1:1 bucket-pop-then-classify the helper models — plus
# a tier-1 "anchored" gate that the helper has no notion of. Forcing it through
# the shared ladder would contort both, so it
# stays bespoke; the shared helper is for kinds with a plain key ladder.


def _const_type(c: Constant) -> str | None:
    """FAITHFUL type label for a constant, used both for display and for
    change-detection equality (never ``to_python()`` — see LAW in
    ``models.py``'s ``LVType.type_descriptor()``)."""
    return c.lv_type.type_descriptor() if c.lv_type else None


def _const_consumers(
    wires: list[Wire],
    vi_self: str,
    base_side: bool,
    b_of_h: Mapping[str, str],
) -> dict[str, set[tuple[str, object]]]:
    """Constant-uid -> the set of its canonical consumers ``(node_uid, term)``.

    A constant appears in the wire table as a wire SOURCE; its consumers are the
    ``dest`` ends. Consumer node uids are canonicalized to BASE space (head uids
    mapped back through the node matching ``b_of_h``) and the VI's own
    connector-pane self node to the fixed ``__self__`` sentinel, so a constant's
    connection identity survives a new UID or requalification. The consumer TERMINAL
    (index when known, else its trailing uid) distinguishes two constants feeding
    different inputs of the SAME node."""
    out: dict[str, set[tuple[str, object]]] = {}
    for w in wires:
        dest_node = w.dest.node_id
        if dest_node == vi_self:
            cnode = "__self__"
        else:
            cuid = uid_of(dest_node)
            cnode = cuid if base_side else b_of_h.get(cuid, cuid)
        term: object = (
            w.dest.index if w.dest.index is not None else uid_of(w.dest.terminal_id)
        )
        out.setdefault(uid_of(w.source.node_id), set()).add((cnode, term))
    return out


def _constant_changes(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    va: str,
    vb: str,
    a: dict[str, _ElemInfo],
    b: dict[str, _ElemInfo],
    exact: dict[str, str],
    fuzzy: dict[str, str],
    layout_a: Layout | None,
    layout_b: Layout | None,
    wires_a: list[Wire],
    wires_b: list[Wire],
    matching: FrameMatching,
) -> list[ElementChange]:
    """All constant changes as ``kind="constant"`` ``ElementChange``s. See the
    section header above for the identity model; ``matching`` maps the before
    version's frames onto the after version's."""
    consts_a = {uid_of(c.id): c for c in graph_a.get_constants(va)}
    consts_b = {uid_of(c.id): c for c in graph_b.get_constants(vb)}

    b_of_h = {h: base for base, h in {**exact, **fuzzy}.items()}
    anchored: set[str] = (a.keys() & b.keys()) | set(exact) | set(fuzzy) | {"__self__"}
    cons_a = _const_consumers(wires_a, va, True, b_of_h)
    cons_b = _const_consumers(wires_b, vb, False, b_of_h)

    # Added/removed constants carry their incident wire "chain" (the feed wire
    # to/from the consumer), drawn in the add/remove colour on selection exactly
    # like an added/removed NODE's chain (that wire is itself new/gone). A
    # MODIFIED constant's wiring is unchanged, so it gets no chain — same as a
    # modified node. The VALUE (old→new for modified) is stamped into ``detail``
    # — it survives in the JSON and the ``--verbose`` text tree — but the VIEWER
    # LIST deliberately doesn't render it (a string value can be arbitrarily
    # long); the concise row is just the type label, the diagram panes show the
    # actual values.
    def added(cb: Constant) -> ElementChange:
        uid = uid_of(cb.id)
        cu, location = _constant_locality(cb, b)
        chain_paths, chain_sinks = _chain(layout_b, wires_b, _node_incident(uid))
        return ElementChange(
            uid,
            cb.id,
            "constant",
            "added",
            _const_label(cb),
            _node_bounds(layout_b, uid),
            detail=value_disp(cb.value),
            chain_paths=chain_paths,
            chain_sinks=chain_sinks,
            container_uid=cu,
            location_after=location,
        )

    def removed(ca: Constant) -> ElementChange:
        uid = uid_of(ca.id)
        cu, location = _constant_locality(ca, a)
        chain_paths, chain_sinks = _chain(layout_a, wires_a, _node_incident(uid))
        return ElementChange(
            uid,
            ca.id,
            "constant",
            "removed",
            _const_label(ca),
            _node_bounds(layout_a, uid),
            detail=value_disp(ca.value),
            chain_paths=chain_paths,
            chain_sinks=chain_sinks,
            container_uid=cu,
            location_before=location,
        )

    def modified(ca: Constant, cb: Constant) -> ElementChange:
        uid = uid_of(cb.id)
        cu, location = _constant_locality(cb, b)
        return ElementChange(
            uid,
            cb.id,
            "constant",
            "modified",
            _const_label(cb),
            _node_bounds(layout_b, uid),
            bounds_before=_node_bounds(layout_a, uid),
            detail=transition(value_disp(ca.value), value_disp(cb.value)),
            container_uid=cu,
            location_after=location,
            location_before=_constant_locality(ca, a)[1],
        )

    changes: list[ElementChange] = []

    # ── Tier 0: same UID — same constant; a value or type change is modified. ──
    for uid in sorted(consts_a.keys() & consts_b.keys(), key=uid_sort):
        ca, cb = consts_a[uid], consts_b[uid]
        if _const_type(ca) != _const_type(cb) or repr(ca.value) != repr(cb.value):
            changes.append(modified(ca, cb))

    left_a = [
        consts_a[u] for u in sorted(consts_a.keys() - consts_b.keys(), key=uid_sort)
    ]
    left_b = [
        consts_b[u] for u in sorted(consts_b.keys() - consts_a.keys(), key=uid_sort)
    ]

    # A constant's locality, comparable across the versions: a before location
    # is mapped onto the after version's frames through the frame pairing (a
    # frame can move, change its value or sit in a structure with a new uid).
    def _where(c: Constant, elems: dict[str, _ElemInfo]) -> tuple[object, ...]:
        location = _constant_locality(c, elems)[1]
        if elems is a:
            return matching.before_key(location)
        return FrameMatching.after_key(location)

    # ── Tier 1: pair leftovers by reconstructed identity (name + connection +
    # locality), 1:1. VALUE is NOT in the key, so a value-only edit still pairs
    # (→ modified); equal value collapses to unchanged (only the UID changed). ──
    def ident(
        c: Constant,
        cons: dict[str, set[tuple[str, object]]],
        elems: dict[str, _ElemInfo],
    ) -> tuple[tuple, bool]:
        ccons = frozenset(cons.get(uid_of(c.id), set()))
        where = _where(c, elems)
        anchored_here = c.label is not None or any(n in anchored for n, _ in ccons)
        return (c.label, where, ccons), anchored_here

    b_by_key: dict[tuple, list[Constant]] = defaultdict(list)
    for cb in left_b:
        key, anch = ident(cb, cons_b, b)
        if anch:
            b_by_key[key].append(cb)
    paired_a: set[str] = set()
    paired_b: set[str] = set()
    for ca in left_a:
        key, anch = ident(ca, cons_a, a)
        if not anch or not b_by_key.get(key):
            continue
        cb = b_by_key[key].pop(0)
        paired_a.add(uid_of(ca.id))
        paired_b.add(uid_of(cb.id))
        if _const_type(ca) != _const_type(cb) or repr(ca.value) != repr(cb.value):
            changes.append(modified(ca, cb))
        # else: only the UID changed → unchanged (collapse, emit nothing).

    rem_a = [c for c in left_a if uid_of(c.id) not in paired_a]
    rem_b = [c for c in left_b if uid_of(c.id) not in paired_b]

    # ── Tier 2: value+type multiset collapse, scoped per frame: identical
    # constants in the SAME frame cancel as unchanged; anything left is a real
    # add/remove. ──
    def vkey(c: Constant, elems: dict[str, _ElemInfo]) -> tuple:
        where = _where(c, elems)
        return (repr(c.value), _const_type(c) or "unknown", where)

    b_by_vkey: dict[tuple, list[Constant]] = defaultdict(list)
    for cb in rem_b:
        b_by_vkey[vkey(cb, b)].append(cb)
    for ca in rem_a:
        bucket = b_by_vkey.get(vkey(ca, a))
        if bucket:
            bucket.pop(0)  # cancels a same-value/type/frame added constant.
        else:
            changes.append(removed(ca))
    for cb in sorted(
        (c for lst in b_by_vkey.values() for c in lst),
        key=lambda c: uid_sort(uid_of(c.id)),
    ):
        changes.append(added(cb))

    return changes


def _fp_terminals(graph: InMemoryVIGraph, vi: str, direction: str) -> list[FPTerminal]:
    """The VI's own FP controls (``direction=="input"``) or indicators
    (``"output"``) — every one with a BD terminal, connector-pane or not
    (``public_only=False``). Filtered to ``FPTerminal`` so the correlation keys
    (``fp_dco_uid``, ``is_indicator``) are available; the same enumeration the
    renderer walks (``render/scene.py``)."""
    terms = (
        graph.get_inputs(vi, public_only=False)
        if direction == "input"
        else graph.get_outputs(vi, public_only=False)
    )
    return [t for t in terms if isinstance(t, FPTerminal)]


_TerminalPairs = list[
    tuple[list[tuple[FPTerminal, FPTerminal]], list[FPTerminal], list[FPTerminal]]
]


def _terminal_pairs(
    graph_a: InMemoryVIGraph, graph_b: InMemoryVIGraph, va: str, vb: str
) -> _TerminalPairs:
    """The VI's controls and indicators with a block-diagram terminal, correlated
    across versions per direction (inputs, then outputs) by a key ladder: FP DCO
    uid (the front-panel object identity, which survives a rename), then name
    (for any whose uid churned). Each entry is ``(pairs, only before, only
    after)``. The pairs also tell the panel diff which controls are the same."""
    return [
        correlate_by_keys(
            _fp_terminals(graph_a, va, direction),
            _fp_terminals(graph_b, vb, direction),
            [lambda t: t.fp_dco_uid or None, lambda t: t.name or None],
        )
        for direction in ("input", "output")
    ]


def _panel_diff(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    va: str,
    vb: str,
    term_pairs: _TerminalPairs,
) -> PanelDiff:
    """The panel changes of the two versions, with the terminals' control pairs
    as the controls already correlated."""
    preset = [
        (ta.fp_dco_uid, tb.fp_dco_uid)
        for pairs, _, _ in term_pairs
        for ta, tb in pairs
        if ta.fp_dco_uid and tb.fp_dco_uid
    ]
    terminals_a = frozenset(
        t.fp_dco_uid
        for pairs, only_a, _ in term_pairs
        for t in [*(ta for ta, _ in pairs), *only_a]
        if t.fp_dco_uid
    )
    terminals_b = frozenset(
        t.fp_dco_uid
        for pairs, _, only_b in term_pairs
        for t in [*(tb for _, tb in pairs), *only_b]
        if t.fp_dco_uid
    )
    return diff_panels(
        graph_a.get_vi_front_panel(va),
        graph_b.get_vi_front_panel(vb),
        preset=preset,
        terminals_a=terminals_a,
        terminals_b=terminals_b,
        default_pairs=_pane_default_pairs(graph_a, graph_b, va, vb),
    )


def _pane_default_pairs(
    graph_a: InMemoryVIGraph, graph_b: InMemoryVIGraph, va: str, vb: str
) -> frozenset[tuple[str, str]]:
    """The control pairs whose default value the connector-pane change compares:
    connector-pane terminals of the same name in both versions
    (``_diff_connector_pane``), as ``(uid before, uid after)``."""
    pairs: set[tuple[str, str]] = set()
    for get_a, get_b in (
        (graph_a.get_inputs, graph_b.get_inputs),
        (graph_a.get_outputs, graph_b.get_outputs),
    ):
        map_a, map_b = _terminal_map(get_a(va)), _terminal_map(get_b(vb))
        for name in map_a.keys() & map_b.keys():
            ta, tb = map_a[name], map_b[name]
            if (
                isinstance(ta, FPTerminal)
                and isinstance(tb, FPTerminal)
                and ta.fp_dco_uid
                and tb.fp_dco_uid
            ):
                pairs.add((ta.fp_dco_uid, tb.fp_dco_uid))
    return frozenset(pairs)


def panel_element_change(pc: PanelChange) -> ElementChange:
    """A panel-only change as an ``ElementChange``: it is in the front panel's
    picture alone, so it has no block-diagram geometry."""
    return ElementChange(
        pc.uid,
        pc.uid,
        pc.kind,
        pc.change,
        pc.label,
        detail=pc.detail,
        element=pc.element,
        cosmetic=pc.cosmetic,
        pictures=(Picture.FRONT_PANEL,),
        fp_uid=pc.fp_uid,
        fp_bounds=pc.bounds,
        fp_bounds_before=pc.bounds_before,
        fp_location_after=pc.location_after,
        fp_location_before=pc.location_before,
    )


def _in_front_panel(c: ElementChange) -> bool:
    return Picture.FRONT_PANEL in c.pictures


def _in_block_diagram(c: ElementChange) -> bool:
    return Picture.BLOCK_DIAGRAM in c.pictures


def _with_panel(c: ElementChange, pc: PanelChange | None) -> ElementChange:
    """``c`` (a control's terminal change) also in the panel picture, carrying
    the panel object's uid, rects, tab pages and panel facts; ``c`` itself when
    the control has no panel change."""
    if pc is None:
        return c
    c.pictures = (Picture.BLOCK_DIAGRAM, Picture.FRONT_PANEL)
    c.fp_uid = pc.fp_uid
    c.fp_bounds = pc.bounds
    c.fp_bounds_before = pc.bounds_before
    c.fp_location_after = pc.location_after
    c.fp_location_before = pc.location_before
    c.panel_detail = pc.detail or None
    return c


def _terminal_changes(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    va: str,
    vb: str,
    layout_a: Layout | None,
    layout_b: Layout | None,
    wires_a: list[Wire],
    wires_b: list[Wire],
    term_pairs: _TerminalPairs,
    panel: PanelDiff,
) -> list[ElementChange]:
    """FP control/indicator add / remove / retype / rename / caption change as
    ``kind="terminal"`` ``ElementChange``s.

    Controls/indicators live on the VINode as ``FPTerminal``s (not operations),
    so the node/constant passes never see them — a whole added or removed
    control is otherwise invisible, only its wire shows. Correlate the SAME
    control across versions by its FRONT-PANEL DCO uid (``fp_dco_uid`` — the FP
    object's identity, which survives a label RENAME and, empirically, stays
    stable across versions while the BD terminal uid can churn), then by
    ``name`` for any whose DCO uid churned/absent. A matched pair with a changed
    faithful type label is a RETYPE and with a changed ``name`` a RENAME — both
    ``modified`` carrying the old→new in ``detail``. Genuine renames always keep
    the DCO uid, so they're caught by the uid tier; a leftover pair where BOTH
    the uid AND the name changed is indistinguishable from delete+add, so it's
    reported as add+remove (never a manufactured rename). ``bounds`` come from
    each side's own BD-terminal uid in ``Layout.node_bounds`` (the same lookup
    ``render/scene.py`` uses to draw the terminal box). Frame-parking of a
    terminal placed inside a case/sequence frame is a v1 gap — the box still
    highlights from its absolute bounds, it just isn't hidden with its frame.

    A control's panel facts (``panel``: moved, resized, recoloured, ...) join the
    terminal's change when the terminal changed too (one change, in both
    pictures); the panel's changes nobody claimed are the caller's.
    """

    def word(t: FPTerminal) -> str:
        return "indicator" if t.is_indicator else "control"

    def added(tb: FPTerminal) -> ElementChange:
        chain_paths, chain_sinks = _chain(
            layout_b, wires_b, _term_incident(uid_of(tb.id))
        )
        return _with_panel(
            ElementChange(
                uid_of(tb.id),
                tb.id,
                "terminal",
                "added",
                tb.name or "(unnamed)",
                _node_bounds(layout_b, uid_of(tb.id)),
                element=word(tb),
                chain_paths=chain_paths,
                chain_sinks=chain_sinks,
            ),
            panel.claim_control(None, tb.fp_dco_uid),
        )

    def removed(ta: FPTerminal) -> ElementChange:
        chain_paths, chain_sinks = _chain(
            layout_a, wires_a, _term_incident(uid_of(ta.id))
        )
        return _with_panel(
            ElementChange(
                uid_of(ta.id),
                ta.id,
                "terminal",
                "removed",
                ta.name or "(unnamed)",
                _node_bounds(layout_a, uid_of(ta.id)),
                element=word(ta),
                chain_paths=chain_paths,
                chain_sinks=chain_sinks,
            ),
            panel.claim_control(ta.fp_dco_uid, None),
        )

    def modified(ta: FPTerminal, tb: FPTerminal) -> ElementChange | None:
        """A retype, rename and/or caption change, or None when the pair is
        unchanged."""
        type_a = ta.lv_type.type_descriptor() if ta.lv_type else "Any"
        type_b = tb.lv_type.type_descriptor() if tb.lv_type else "Any"
        parts = identity_details(
            (ta.name, tb.name),
            (type_a, type_b),
            ((ta.caption, ta.caption_visible), (tb.caption, tb.caption_visible)),
        )
        if not parts:
            return None
        pc = panel.claim_control(ta.fp_dco_uid, tb.fp_dco_uid)
        if pc is not None and pc.detail:
            parts.append(pc.detail)
        return _with_panel(
            ElementChange(
                uid_of(tb.id),
                tb.id,
                "terminal",
                "modified",
                tb.name or "(unnamed)",
                _node_bounds(layout_b, uid_of(tb.id)),
                bounds_before=_node_bounds(layout_a, uid_of(ta.id)),
                detail="; ".join(parts),
                element=word(tb),
            ),
            pc,
        )

    changes: list[ElementChange] = []
    for pairs, only_a, only_b in term_pairs:
        for ta, tb in pairs:
            mc = modified(ta, tb)
            if mc is not None:
                changes.append(mc)
        changes.extend(added(tb) for tb in only_b)
        changes.extend(removed(ta) for ta in only_a)

    return changes


def _matched_node_pairs(
    a: dict[str, _ElemInfo],
    b: dict[str, _ElemInfo],
    exact: dict[str, str],
    fuzzy: dict[str, str],
) -> list[tuple[_ElemInfo, _ElemInfo]]:
    """Every (base, head) pair of the SAME logical leaf NODE across versions —
    same uid kept by LabVIEW, or exact/fuzzy-matched — with matching op types
    (a recycled-uid type flip is skipped). The counterpart of
    ``_matched_struct_pairs`` for node-level (not structure) diffs."""
    pairs: list[tuple[_ElemInfo, _ElemInfo]] = []
    seen: set[tuple[str, str]] = set()
    cand = [(u, u) for u in a.keys() & b.keys()]
    cand += list({**exact, **fuzzy}.items())
    for base_uid, head_uid in sorted(cand, key=lambda p: uid_sort(p[0])):
        ea, eb = a.get(base_uid), b.get(head_uid)
        if ea is None or eb is None or (base_uid, head_uid) in seen:
            continue
        seen.add((base_uid, head_uid))
        if ea.kind == "node" and eb.kind == "node" and type(ea.op) is type(eb.op):
            pairs.append((ea, eb))
    return pairs


def _term_delta_detail(
    added: list[Terminal],
    removed: list[Terminal],
) -> str:
    """``+field, -param`` summary of a node's added/removed terminals — naming
    each by its resolved display name (stamped once at load, so an nMux field
    reads the same here as in a wire change), falling back to ``dir[index]``
    when unnamed."""

    def lab(t: Terminal) -> str:
        return _terminal_display_name(t) or t.name or f"{t.direction}[{t.index}]"

    return ", ".join([f"+{lab(t)}" for t in added] + [f"-{lab(t)}" for t in removed])


def _terminal_place(entry: _ElemInfo) -> Callable[[Terminal], object]:
    """What tells the terminals of a matched node apart in both versions: the
    connector position, or for a data node of a Timed Loop or Timed Sequence the
    number of the field the terminal shows. A data node's terminal can be switched
    to another field where it is, and showing one more field moves those below it."""
    if entry.timed is not None:
        return lambda t: (t.direction, t.xtunnel_id)
    return lambda t: (t.direction, t.index)


def _node_terminal_changes(
    a: dict[str, _ElemInfo],
    b: dict[str, _ElemInfo],
    exact: dict[str, str],
    fuzzy: dict[str, str],
    layout_a: Layout | None,
    layout_b: Layout | None,
) -> tuple[list[ElementChange], set[str]]:
    """A MATCHED node whose OWN terminal SET changed — a variadic node
    (Bundle/Unbundle-By-Name reading more/fewer fields, Build Array), an Invoke/
    Property node whose method/property list changed, or a subVI whose connector
    pane changed — reported as ONE node ``modified`` with the field/param delta.

    Correlated by ``_terminal_place`` via ``correlate_by_keys``, so a re-keyed but
    structurally identical node yields nothing (no false positive). A pure
    retype/rename at a STABLE position is deliberately NOT reported here: that's
    a noisier, separate concern (e.g. a cluster-field class rename would otherwise
    flag every node using the class).

    Returns the changes AND the uids of the added/removed terminals, so the
    caller feeds them into ``changed_terms`` — the new/gone field wires then fold
    into this node's story instead of surfacing as standalone wire changes,
    exactly as an added/removed node's incident wires already do."""
    changes: list[ElementChange] = []
    changed_terms: set[str] = set()
    for ea, eb in _matched_node_pairs(a, b, exact, fuzzy):
        _, removed, added = correlate_by_keys(
            ea.op.terminals,
            eb.op.terminals,
            [_terminal_place(eb)],
        )
        if not (added or removed):
            continue
        uid_h, uid_b = uid_of(eb.op.id), uid_of(ea.op.id)
        changes.append(
            ElementChange(
                uid_h,
                eb.op.id,
                "node",
                "modified",
                _elem_label(eb),
                _node_bounds(layout_b, uid_h),
                bounds_before=_node_bounds(layout_a, uid_b),
                detail=_term_delta_detail(added, removed),
                container_uid=eb.container_uid,
                location_after=eb.location,
                location_before=ea.location,
            )
        )
        changed_terms |= {uid_of(t.id) for t in added}
        changed_terms |= {uid_of(t.id) for t in removed}
    return changes, changed_terms


def _variable_node_changes(
    a: dict[str, _ElemInfo],
    b: dict[str, _ElemInfo],
    exact: dict[str, str],
    fuzzy: dict[str, str],
    layout_a: Layout | None,
    layout_b: Layout | None,
) -> list[ElementChange]:
    """A MATCHED global variable node that now reads or writes another control,
    of another Global VI, or in the other direction -- and a matched Shared
    Variable node that now reads or writes another variable or the other way --
    reported as ONE node ``modified`` carrying ``<before> -> <after>``."""
    changes: list[ElementChange] = []
    for ea, eb in _matched_node_pairs(a, b, exact, fuzzy):
        if isinstance(ea.op, GlobalVariableNode) and isinstance(
            eb.op, GlobalVariableNode
        ):
            before = _global_variable_identity(ea.op)
            after = _global_variable_identity(eb.op)
        elif isinstance(ea.op, SharedVariableNode) and isinstance(
            eb.op, SharedVariableNode
        ):
            before = _shared_variable_text(ea.op)
            after = _shared_variable_text(eb.op)
        else:
            continue
        if before == after:
            continue
        uid_h, uid_b = uid_of(eb.op.id), uid_of(ea.op.id)
        changes.append(
            ElementChange(
                uid_h,
                eb.op.id,
                "node",
                "modified",
                _elem_label(eb),
                _node_bounds(layout_b, uid_h),
                bounds_before=_node_bounds(layout_a, uid_b),
                detail=transition(before, after),
                container_uid=eb.container_uid,
                location_after=eb.location,
                location_before=ea.location,
            )
        )
    return changes


def _settings_changes(
    mod_a: NetlistModule,
    mod_b: NetlistModule,
    a: dict[str, _ElemInfo],
    b: dict[str, _ElemInfo],
    exact: dict[str, str],
    fuzzy: dict[str, str],
    layout_a: Layout | None,
    layout_b: Layout | None,
    existing: list[ElementChange],
) -> list[ElementChange]:
    """A MATCHED node or structure whose settings differ -- a Compound Arithmetic
    mode, a loop's stop condition or parallel options, a case's Case Insensitive
    Match, a Feedback Node's delay or initializer, a shift register's initializer,
    a Shared Variable's path, a setting of an Input Node's or Express VI's
    configuration -- reported as ONE ``modified`` carrying
    ``mode: and -> or``. A node that is already ``modified`` (its terminals
    changed) gains the text in its ``detail``."""
    holders_a = holders_by_uid(mod_a)
    holders_b = holders_by_uid(mod_b)
    modified = {(c.kind, c.uid): c for c in existing if c.change == "modified"}
    pairs = [*_matched_node_pairs(a, b, exact, fuzzy)]
    pairs += _matched_structure_pairs(a, b, exact, fuzzy)
    changes: list[ElementChange] = []
    for ea, eb in pairs:
        uid_a, uid_b = uid_of(ea.op.id), uid_of(eb.op.id)
        before, after = holders_a.get(uid_a), holders_b.get(uid_b)
        if before is None or after is None:
            continue
        parts = [settings_change_text(before, after)]
        parts += configuration_changes(
            node_configuration(ea.op, ea.timed), node_configuration(eb.op, eb.timed)
        )
        text = "; ".join(part for part in parts if part)
        if not text:
            continue
        prior = modified.get((eb.kind, uid_b))
        if prior is not None:
            prior.detail = f"{prior.detail}; {text}" if prior.detail else text
            continue
        changes.append(
            ElementChange(
                uid_b,
                eb.op.id,
                eb.kind,
                "modified",
                _elem_label(eb),
                _node_bounds(layout_b, uid_b),
                bounds_before=_node_bounds(layout_a, uid_a),
                detail=text,
                container_uid=eb.container_uid,
                location_after=eb.location,
                location_before=ea.location,
            )
        )
    return changes


def diff_uid(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    vi_name_a: str,
    vi_name_b: str,
) -> ChangeMap:
    """Build a UID-keyed change-map for two VI versions.

    Unlike matching operations by name/count (which misses added/removed
    instances of repeated names), this matches every node and structure by
    its stable LabVIEW UID. The UIDs are exactly those the renderer emits as
    ``data-node`` / ``data-lv-struct``, so the map binds onto the rendered SVG
    with no reconciliation. Wire endpoints and modified-node detection layer
    on top of this (see tasks #10/#11). This is the single source of truth
    for the visual overlay (``--format html``/``json``) AND the ``diff``
    TEXT report (both the concise default and ``--verbose`` -- see
    ``format_diff``/``_netlist_diff``).
    """
    va, vb = vi_name_a, vi_name_b

    a: dict[str, _ElemInfo] = {}
    b: dict[str, _ElemInfo] = {}
    _collect_elements(graph_a, va, graph_a.top_level_nodes(va), a)
    _collect_elements(graph_b, vb, graph_b.top_level_nodes(vb), b)
    _stamp_timed_owners(a)
    _stamp_timed_owners(b)

    # Geometry sidecar (present only when the graph was loaded with layout=True).
    # node_bounds is keyed by the raw heap uid, which is exactly our trailing UID.
    layout_a = graph_a.get_layout(va)
    layout_b = graph_b.get_layout(vb)

    # Match the UID-set leftovers by dataflow, and COLLAPSE every match to
    # unchanged. EXACT = identical wiring: the same node LabVIEW re-keyed. FUZZY =
    # the same NODE (same operation, mostly-same wiring) whose difference is a
    # changed WIRE, not a changed node — so at the node level it's unchanged too.
    # The wire delta itself is a WIRING change, surfaced only by a wire-level diff
    # (task #10); we do not fake it as a node modification here.
    wires_a = graph_a.get_wires(va)
    wires_b = graph_b.get_wires(vb)
    mod_a = build_netlist_from_graph(graph_a, va)
    mod_b = build_netlist_from_graph(graph_b, vb)
    exact, fuzzy = _match_elements(a, b, _incident(wires_a, va), _incident(wires_b, vb))
    matched_a = exact.keys() | fuzzy.keys()
    matched_b = set(exact.values()) | set(fuzzy.values())

    cmap = ChangeMap()
    # Added: head-only node/structure with no dataflow counterpart in base.
    # Its "chain" — every wire incident to it — is drawn in the add color.
    for uid in b.keys() - a.keys() - matched_b:
        entry = b[uid]
        op, kind = entry.op, entry.kind
        # chain_paths (wire-route geometry) is only meaningful for a NODE's
        # own incident wires; a structure's "chain" would be every wire
        # anywhere inside it (task #27 -- viewer-only geometry, noise even
        # in the map, and never used for a structure highlight).
        chain, chain_sinks = (
            _chain(layout_b, wires_b, _node_incident(uid))
            if kind == "node"
            else (None, None)
        )
        cmap.changes.append(
            ElementChange(
                uid,
                op.id,
                kind,
                "added",
                _elem_label(entry),
                _node_bounds(layout_b, uid),
                chain_paths=chain,
                chain_sinks=chain_sinks,
                container_uid=entry.container_uid,
                location_after=entry.location,
            )
        )
    # Removed: base-only node/structure with no dataflow counterpart in head.
    for uid in a.keys() - b.keys() - matched_a:
        entry = a[uid]
        op, kind = entry.op, entry.kind
        chain, chain_sinks = (
            _chain(layout_a, wires_a, _node_incident(uid))
            if kind == "node"
            else (None, None)
        )
        cmap.changes.append(
            ElementChange(
                uid,
                op.id,
                kind,
                "removed",
                _elem_label(entry),
                _node_bounds(layout_a, uid),
                chain_paths=chain,
                chain_sinks=chain_sinks,
                container_uid=entry.container_uid,
                location_before=entry.location,
            )
        )
    # Frame set matching: within every Case/Sequence/Event/Disable structure
    # matched across versions (same uid, or exact/fuzzy dataflow match), its
    # frames paired (``ChangeMap.frame_pairs``) and a whole frame added/removed,
    # or the same frame's selector/index value changed. Done before the constant
    # pass, which compares locations through the pairing; the frame changes are
    # reported further down.
    frame_results = [
        _struct_frame_changes(
            graph_a, graph_b, va, vb, entry_a, entry_b, {**exact, **fuzzy}
        )
        for entry_a, entry_b in _matched_struct_pairs(a, b, exact, fuzzy)
    ]
    cmap.frame_pairs = sorted(
        (pairs for _, pairs in frame_results), key=lambda fp: uid_sort(fp.after)
    )

    # Constant changes (added/removed/modified), as ``kind="constant"`` elements
    # at any nesting depth — matched by name/connection/locality, classified by
    # value (see ``_constant_changes``). Reuses the exact/fuzzy node matching for
    # cross-version consumer identity.
    cmap.changes.extend(
        _constant_changes(
            graph_a,
            graph_b,
            va,
            vb,
            a,
            b,
            exact,
            fuzzy,
            layout_a,
            layout_b,
            wires_a,
            wires_b,
            FrameMatching(cmap.frame_pairs),
        )
    )

    # FP control/indicator changes (added/removed/retyped/renamed), as
    # ``kind="terminal"`` elements. These live on the VINode (not as operations),
    # so they're outside the node/constant passes; correlated by front-panel DCO
    # uid then name (see ``_terminal_changes``).
    term_pairs = _terminal_pairs(graph_a, graph_b, va, vb)
    panel = _panel_diff(graph_a, graph_b, va, vb, term_pairs)
    cmap.changes.extend(
        _terminal_changes(
            graph_a,
            graph_b,
            va,
            vb,
            layout_a,
            layout_b,
            wires_a,
            wires_b,
            term_pairs,
            panel,
        )
    )
    # What the panel changed that no terminal's change carries: the panel
    # picture's own changes.
    cmap.changes.extend(panel_element_change(pc) for pc in panel.remaining())
    cmap.fp_frame_pairs = panel.frame_pairs

    # Node terminal-SET changes: a matched node (Bundle/Unbundle-By-Name, an
    # Invoke/Property node, a subVI) whose own field/param terminals were
    # added/removed — reported as a node ``modified`` with the delta, its new/
    # gone terminals folding their wires in (below).
    node_term_changes, node_changed_terms = _node_terminal_changes(
        a,
        b,
        exact,
        fuzzy,
        layout_a,
        layout_b,
    )
    cmap.changes.extend(node_term_changes)
    cmap.changes.extend(_variable_node_changes(a, b, exact, fuzzy, layout_a, layout_b))
    cmap.changes.extend(
        _settings_changes(
            mod_a,
            mod_b,
            a,
            b,
            exact,
            fuzzy,
            layout_a,
            layout_b,
            cmap.changes,
        )
    )

    # Sub-node terminal uids the wire diff can't infer from node membership
    # (they hang off a node that IS in ``unchanged`` — an FP terminal off the VI
    # ``__self__`` node, or a matched node's own field terminal). Their new/gone
    # wires fold into the owning element's story. Everything else the wire diff
    # suppresses (added/removed nodes, constants, tunnels) falls out of "endpoint
    # node not in ``unchanged``" — no owner enumeration needed.
    changed_terms = {
        c.uid
        for c in cmap.changes
        if c.kind == "terminal"
        and c.change in ("added", "removed")
        and _in_block_diagram(c)
    }
    changed_terms |= node_changed_terms

    # Wire endpoint changes (#10): for every input terminal on an unchanged
    # node, compare its effective (tunnel-contracted) source across versions.
    # Reuses the exact/fuzzy node matching computed above.
    matched_structures = _matched_structure_pairs(a, b, exact, fuzzy)
    tunnels, identity = pair_tunnels(
        graph_a,
        graph_b,
        [(ea.op, eb.op) for ea, eb in matched_structures],
        wires_a,
        wires_b,
        va,
        vb,
        {**exact, **fuzzy},
        cmap.frame_pairs,
    )
    cmap.changes.extend(
        _wire_changes(
            graph_a,
            graph_b,
            va,
            vb,
            a,
            b,
            exact,
            fuzzy,
            layout_a,
            layout_b,
            identity,
            diff_net_names(mod_a),
            diff_net_names(mod_b),
            changed_terms,
        )
    )

    # Frame set changes (matched above, before the constant pass).
    for frame_changes, _ in frame_results:
        cmap.changes.extend(frame_changes)

    # Border-terminal changes on every matched structure (loops included): a
    # tunnel turned shift register, indexing toggled, a tunnel added/removed —
    # one change per tunnel.
    for (entry_a, entry_b), struct_tunnels in zip(matched_structures, tunnels):
        cmap.changes.extend(
            _struct_tunnel_changes(
                graph_a,
                graph_b,
                entry_a,
                entry_b,
                struct_tunnels,
                wires_a,
                wires_b,
                va,
                vb,
                {**exact, **fuzzy},
                layout_a,
                layout_b,
            )
        )

    # VI-level (container-less) AUTHORED changes: the VI's own connector pane
    # and its Properties facet, as ordinary ``ElementChange`` leaves (``kind``
    # "connector_pane"/"property") -- exactly like a constant or a node, not a
    # bespoke parallel report. Their location is always None (there is no
    # containing structure), so they render at the ROOT of the netlist tree,
    # LEADING every node/structure change (see ``_netlist_diff``'s
    # ``_sort_key``). VI HEALTH (is_broken) is deliberately NOT diffed: it is
    # an emergent characteristic (like file size), not an authored change --
    # the diff shows the CAUSE (a deleted subVI, a retyped wire) and
    # brokenness is read off the VI itself (describe / the index health_*
    # columns), never as a diff row. See the diff-philosophy note.
    ctx_a, ctx_b = graph_a.get_vi_context(va), graph_b.get_vi_context(vb)
    cmap.changes.extend(_diff_connector_pane(graph_a, graph_b, va, vb))
    cmap.changes.extend(_diff_vi_properties(ctx_a.properties, ctx_b.properties))

    # Common UIDs and all matched pairs are unchanged at the node level — a node
    # wrapped in a new case, moved, re-keyed, or with only a wire added/removed is
    # not itself a changed node. EXCEPT a node whose own terminal SET changed:
    # ``_node_terminal_changes`` emitted a ``modified`` for it, so it's not in the
    # unchanged tally. (A pure config/retype at a stable terminal position is
    # still deferred — it must distinguish a genuine reconfigure from a UID
    # recycle, and would reintroduce class-rename noise.)
    _node_modified = {
        c.uid for c in cmap.changes if c.kind == "node" and c.change == "modified"
    }
    cmap.common_node_uids = sorted(
        (
            uid
            for uid in a.keys() & b.keys()
            if a[uid].kind == "node" and uid not in _node_modified
        ),
        key=uid_sort,
    )
    # Provisional display order: structures first, then added < removed <
    # modified, then by UID. This is only a deterministic TIEBREAK now -- the
    # real, user-facing order is the tree's own containment order, applied
    # next.
    # Tunnel changes keep the order they were emitted in (a structure's border
    # order, inputs first), which the tree then lists under their structure.
    _rank = {"added": 0, "removed": 1, "modified": 2}
    _emitted = {id(c): i for i, c in enumerate(cmap.changes)}

    def _provisional(c: ElementChange) -> tuple[bool, int, tuple[int, object]]:
        if c.kind == "tunnel":
            return (True, len(_rank), (2, _emitted[id(c)]))
        return (c.kind != "structure", _rank.get(c.change, 3), uid_sort(c.uid))

    cmap.changes.sort(key=_provisional)
    _reorder_by_tree(cmap, graph_a, graph_b, va, vb)
    return cmap


def _reorder_by_tree(
    cmap: ChangeMap,
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    va: str,
    vb: str,
) -> None:
    """Reorder ``cmap.changes`` in place to match the STRUCTURAL (containment)
    order the tree (``_netlist_diff``/``netlist_diff_rows``) actually renders
    changes in -- so the flat ``CHANGES`` list (``cmap.to_dict``), the tree,
    and the on-diagram ``.hl-num`` badges all number ``1, 2, 3, ...`` reading
    top-to-bottom, instead of the tree's containment-first traversal
    scrambling numbers assigned by the structures-then-uid sort above.

    Builds the SAME netlist-diff rows the tree renders (constants and terminals
    now carry real uids and are ordered alongside everything else), takes the
    order in which change uids FIRST appear walking those rows top-to-bottom
    (pre-order containment, per ``_netlist_diff``'s own ``_sort_key``/
    ``source_order`` -- dataflow/topological order is NOT used here), and
    re-sorts ``cmap.changes`` by it. A change with no row at all (should not
    happen once every kind the tree renders is accounted for, but tolerated
    defensively) keeps its relative position from the tiebreak sort above,
    trailing after every change that DOES have a row -- ``list.sort`` is
    stable, so ties (including the shared "no row" bucket) preserve the
    incoming relative order.

    Must run INSIDE ``diff_uid`` (not deferred to ``format_diff``/
    ``netlist_diff_rows``): those helpers -- and the standalone probe script
    used to verify this fix -- read ``cmap.changes`` straight from a
    ``diff_uid()`` call, so the reorder has to be baked into the ChangeMap
    itself for the flat list and the tree to ever agree.
    """
    if not cmap.changes:
        return  # nothing to reorder -- skip building the netlist for nothing
    rows = _netlist_diff(graph_a, graph_b, va, vb, cmap, detailed=False)
    tree_order: dict[str, int] = {}
    for r in rows:
        if r.uid is not None and r.uid not in tree_order:
            tree_order[r.uid] = len(tree_order)
    past_every_uid = len(tree_order)
    cmap.changes.sort(key=lambda c: tree_order.get(c.uid, past_every_uid))


# ── Diff TEXT report: ONE recursive netlist-form tree, concise default +
# --verbose, both projected from the same UID-keyed ChangeMap ──────────
#
# ``format_diff`` is the sole ``lvkit diff`` TEXT entry point. Both tiers
# read the SAME ``diff_uid()`` ChangeMap -- the denoised, UID-keyed engine
# that also backs ``--format json``/``html`` -- so the text can never show a
# change the viewer doesn't (or vice versa), and the SAME containment
# locality (``container_uid``/location) drives both the text tree here
# and the viewer's Tree toggle (``render/templates/diff_viewer.html``), so
# they can never drift apart. Every change reads INLINE (a change
# GUTTER +/-/~ in column 0, then netlist SYNTAX -- an ``instance_line`` for a
# node, a ``scope_header`` for a structure) at whatever depth its own
# containment puts it, recursing into structures/frames exactly like the
# diagram itself nests them. Only the
# DEPTH differs between tiers:
#
#   * concise (default): the tree, changes only.
#   * --verbose: the SAME tree, PLUS ``kind="signature"`` rows (the VI's own
#     connector-pane interface -- a distinct concern ``diff_uid`` doesn't
#     otherwise cover; the only kind gated to verbose-only -- Properties/
#     Health rows show in BOTH tiers), a modified constant's old→new detail
#     instead of just its name, and a trailing unchanged-node tally.
#
# Geometry (bounds/path/chain_paths) is never touched by either tier --
# logical change only, exactly like a code diff.

# One frame of the tree: (structure uid, side, frame position, the structure's
# uid on that side). The structure is named by its after uid whenever it has one
# (a matched structure, even one whose uid changed), so it shows once; a frame
# only the before version has (a removed frame, or one in a removed structure)
# is addressed on the before side.
Segment = tuple[str, str, int, str]

# The dedicated glyph for a CONSTANT change -- a small circle, giving a constant
# row the same leading kind marker as node (``◻``)/wire (``↔``)/scope (``⬚``)
# rows so the change column stays aligned. Node/structure changes render as
# netlist syntax and a wire change is plain connectivity text; only a constant
# keeps this glyph, via ``_constant_leaf_text``. Constants ARE in ``cmap`` now
# (as ``kind="constant"`` elements at any nesting depth -- ``_constant_changes``).
_CONST_GLYPH = "○"


def _segments(c: ElementChange, matching: FrameMatching) -> tuple[Segment, ...]:
    """The frames ``c`` sits in, as tree segments — the containment chain
    ``_netlist_diff`` recurses by, for every change kind (node/wire/structure/
    frame/value) alike. A change is placed by its after location; a removed one
    by its before location, each frame moved to its after structure and partner
    frame (``ChangeMap.frame_pairs``) when it has one. ``()`` on the VI's own
    diagram."""
    if c.location_after is not None:
        return tuple(
            (s.structure, "after", s.frame, s.structure) for s in c.location_after
        )
    segs: list[Segment] = []
    for s in c.location_before or ():
        after = matching.after_structure(s.structure)
        partner = matching.after_frame(s.structure, s.frame)
        segs.append(
            (after, "after", partner, after)
            if after is not None and partner is not None
            else (after or s.structure, "before", s.frame, s.structure)
        )
    return tuple(segs)


@dataclass
class NetlistDiffRow:
    """One line of the netlist-form diff tree, STRUCTURED instead of a
    pre-formatted string -- the shared IR ``_netlist_diff`` now returns, so
    text (``rows_to_text``) and non-text consumers (the HTML viewer's Tree
    view -- ``netlist_diff_rows``/``rows_to_json``) project the SAME rows
    instead of the text renderer and the viewer maintaining two parallel
    tree-builders."""

    change: str | None  # "added" | "removed" | "modified" | None (context)
    depth: int  # nesting depth -- 2 spaces (text) / one indent (UI)
    text: str  # netlist-syntax content, NO gutter/indent baked in
    uid: str | None  # stable node/structure/wire uid, or None (context/const)
    kind: str  # "scope" | "frame" | "node" | "wire" | "constant"
    # | "terminal" | "property" | "health"


def rows_to_text(rows: list[NetlistDiffRow]) -> list[str]:
    """Render structured rows back to the exact gutter+indent strings the
    text report has always emitted -- ``format_diff``'s output must stay
    byte-identical across this refactor (Phase 2's text is the contract)."""
    return [f"{_gutter(r.change)} {'  ' * r.depth}{r.text}" for r in rows]


def _constant_leaf_text(c: ElementChange, *, detailed: bool) -> str:
    """One constant change leaf's netlist text: the constant KIND glyph
    (``_CONST_GLYPH``) plus the type label. The glyph gives the row the same
    leading marker as node (``◻``)/wire (``↔``)/scope (``⬚``) rows so the change
    column stays aligned. Concise (viewer + default text) shows NO value — the
    row stays short and a string value can be arbitrarily long. ``detailed``
    (``--verbose``) appends the value (added/removed) or the ``old -> new``
    transition (modified) from ``c.detail``, mapped to ASCII via
    ``_ascii_arrows``. The +/-/~ change tag lives in ``NetlistDiffRow.change``."""
    if not detailed or not c.detail:
        return f"{_CONST_GLYPH} {c.label}"
    detail = _ascii_arrows(c.detail)
    sep = ":" if c.change == "modified" else " ="
    return f"{_CONST_GLYPH} {c.label}{sep} {detail}"


# The glyph for a VI-level Properties/Health change -- U+25A4 "SQUARE WITH
# HORIZONTAL FILL", the SAME glyph the render viewer's properties-panel toggle
# button uses (``render/properties_panel.py``'s ``PROPERTIES_GLYPH``), so a
# property/health row in the netlist tree reads with the same visual mark as
# the popover that shows its full context. A signature change instead uses
# ``_TERMINAL_GLYPH`` (below) -- it IS a connector-pane terminal, the same
# kind of thing a control/indicator change is.
_METADATA_GLYPH = "▤"


def _metadata_leaf_text(c: ElementChange, *, detailed: bool) -> str:
    """One property or connector-pane change leaf's netlist text: the kind's
    glyph plus its ``label`` (a curated field name for a property, or
    ``"{direction} {name}"`` for a connector-pane terminal), plus -- for a
    value TRANSITION only (``c.detail`` set, i.e. every property change and a
    connector-pane retype) -- ``": old -> new"`` (ASCII arrows via
    ``_ascii_arrows``). A connector-pane added/removed carries no ``detail``
    (the label already says it all -- same convention as node/constant
    added/removed), so it renders as bare ``glyph + label``. Unlike
    ``_constant_leaf_text``, this NEVER gates on ``detailed`` -- a property
    row has always shown its full old -> new value in both text tiers (see
    ``format_diff``'s docstring), and a connector-pane row's own verbose-only
    VISIBILITY is decided by the caller (``format_diff``), not by hiding its
    detail here."""
    glyph = _TERMINAL_GLYPH if c.kind == "connector_pane" else _METADATA_GLYPH
    if not c.detail:
        return f"{glyph} {c.label}"
    return f"{glyph} {c.label}: {_ascii_arrows(c.detail)}"


# The glyph for an FP control/indicator (terminal) change -- a small box, same
# leading-marker role as ``_CONST_GLYPH``/node/wire/scope so the change column
# stays aligned. ``c.element`` ("control"/"indicator") names the kind of thing.
_TERMINAL_GLYPH = "▭"


def _terminal_leaf_text(c: ElementChange, *, detailed: bool) -> str:
    """One terminal change leaf's netlist text: the terminal glyph + the
    control/indicator word + its name. ``--verbose`` (``detailed``) appends the
    ``old -> new`` retype/rename transition from ``c.detail`` (ASCII arrows); the
    concise text appends only the control's panel facts (moved, resized, ...).
    The +/-/~ change tag lives in ``NetlistDiffRow.change``."""
    head = f"{_TERMINAL_GLYPH} {c.element or 'terminal'} {c.label}"
    detail = c.detail if detailed else c.panel_detail
    return f"{head}: {_ascii_arrows(detail)}" if detail else head


# The glyph for a structure border terminal (tunnel / shift register / count
# terminal) change -- a small filled block, like the tunnel LabVIEW draws.
_TUNNEL_GLYPH = "▪"


def _tunnel_leaf_text(c: ElementChange, *, detailed: bool) -> str:
    """One tunnel change leaf's netlist text: the tunnel glyph + its kind in
    LabVIEW's words (``c.element``) + what it carries (``c.label``), plus --
    for a modified tunnel -- the ``old -> new`` kind transition and/or its
    new ``condition = <source>`` (ASCII arrows), in both text tiers: that IS
    the change."""
    head = f"{_TUNNEL_GLYPH} {c.element}" + (f" ({c.label})" if c.label else "")
    return f"{head}: {_ascii_arrows(c.detail)}" if c.detail else head


def _panel_leaf_text(c: ElementChange, *, detailed: bool) -> str:
    """One front-panel change leaf's netlist text: the box glyph, the object's
    word (``control``, ``free label``, ``tab page``, ...) and its name, then what
    changed (``old -> new``, ASCII arrows) -- in both text tiers, since a panel
    change IS what changed (moved, resized, recoloured)."""
    head = " ".join(filter(None, (_TERMINAL_GLYPH, c.element or c.kind, c.label)))
    return f"{head}: {_ascii_arrows(c.detail)}" if c.detail else head


def panel_order(c: ElementChange) -> tuple[float, float, str]:
    """A panel change's place in the list: top-left first (row, then column) in
    the panel picture, the uid breaking ties."""
    rect = c.fp_bounds or c.fp_bounds_before
    return (rect[1], rect[0], c.uid) if rect is not None else (0.0, 0.0, c.uid)


def front_panel_rows(changes: list[ElementChange], depth: int) -> list[NetlistDiffRow]:
    """The ``Front Panel:`` group of the diff tree: its heading and one leaf per
    panel-only change, in panel order. Empty when there is none."""
    own = sorted(
        (c for c in changes if _in_front_panel(c) and not _in_block_diagram(c)),
        key=panel_order,
    )
    if not own:
        return []
    rows = [
        NetlistDiffRow(
            change=None,
            depth=depth,
            text="Front Panel:",
            uid="group:front_panel",
            kind="heading",
        )
    ]
    rows.extend(
        NetlistDiffRow(
            change=c.change,
            depth=depth + 1,
            text=_panel_leaf_text(c, detailed=False),
            uid=c.uid,
            kind=c.kind,
        )
        for c in own
    )
    return rows


# Per-kind netlist leaf-text renderer (glyph + text), the second half of the
# change-kind registry above — kept here because it references the helpers just
# defined. ``_netlist_diff``'s leaf switch dispatches through this, so a new
# glyph-leaf kind adds one entry instead of another ``elif`` branch. node/wire
# aren't here: they render as real netlist instance/connectivity lines, not a
# glyph+label (see ``node_content``/``wire_content``).
_LEAF_TEXT: dict[str, Callable[..., str]] = {
    "constant": _constant_leaf_text,
    "terminal": _terminal_leaf_text,
    "property": _metadata_leaf_text,
    "connector_pane": _metadata_leaf_text,
    "tunnel": _tunnel_leaf_text,
    **{kind: _panel_leaf_text for kind in PANEL_KINDS},
}


_TAG = {"added": "+", "removed": "-", "modified": "~"}


def _gutter(change: str | None) -> str:
    """One gutter char: the change tag, or a space for context (unchanged)."""
    return _TAG[change] if change is not None else " "


def _ascii_arrows(detail: str) -> str:
    """Map the unicode diff arrows a change ``detail`` carries to the netlist's
    locked ASCII syntax (``←`` -> ``=``, ``→`` -> ``->``). The netlist text
    output is ASCII-only, so every ``detail`` spliced into a row (wire changes,
    case/sequence frame value changes) must pass through here."""
    return detail.replace("←", "=").replace("→", "->")


def _walk_netlist_order(items: list[NetlistItem]) -> list[str]:
    """Pre-order uids of every instance/scope in ``items``, recursing into
    each scope's frame bodies -- i.e. the VI's own source/dataflow order
    (``_build_items_gn`` walks operations in ``_node_order_key`` order, see
    the deterministic-node-order rule). Feeds ``_netlist_diff``'s
    ``source_order`` so siblings at a container render interleaved in this
    order instead of structures-first/leaves-second."""
    order: list[str] = []
    for item in items:
        if isinstance(item, NetlistIndicatorDrive | NetlistControlRead):
            continue
        order.append(item.uid)
        if isinstance(item, NetlistScope):
            for frame in item.frames:
                order.extend(_walk_netlist_order(frame.body))
    return order


def _netlist_diff(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    va: str,
    vb: str,
    cmap: ChangeMap,
    *,
    detailed: bool,
) -> list[NetlistDiffRow]:
    """The recursive containment tree, rendered in NETLIST form as
    STRUCTURED rows, grouped
    by ``by_path``/``child_uids``/``values_of`` over ``_segments``
    -- containment locality is proven and unchanged; the emitted TYPE is a
    ``NetlistDiffRow`` (not a pre-formatted ``str``), and every struct_uid
    at a path (whether it changed itself or merely contains changes) gets
    its own ``scope_header`` row, so nested changes always show their
    enclosing ``case (selector):``/``while (...):``/etc. context.

    Both netlists are built fresh from the two graphs (the SAME projection
    ``describe --verbose`` uses) and indexed by uid so a changed node/
    structure's full instance/scope (its real inputs/outputs/selector) can be
    rendered as netlist syntax, not just the change-map's own label/detail.

    ``format_diff`` renders these rows to text via ``rows_to_text`` (byte-
    identical to Phase 2); ``netlist_diff_rows`` exposes them unrendered for
    the HTML viewer's Tree view (Phase 3).

    Sibling order within a container is the VI's own SOURCE/dataflow order,
    not "structures first, then leaves": ``source_order`` is built from a
    pre-order walk of ``mod_b``'s body (head -- the version most changes
    render against), with ``mod_a``'s walk filling in a position for any
    uid ONLY present there (a removed instance/scope, appended after every
    surviving uid in its running-index order). ``render`` then sorts each
    container's structure uids AND leaf node/wire changes together by
    ``source_order.get(uid, <past every known uid>)``, tiebroken by
    ``uid_sort`` for determinism when a uid has no netlist position at all
    (e.g. a wire change keyed by its own terminal uid, not a node/scope uid).
    """
    mod_b = build_netlist_from_graph(graph_b, vb)
    mod_a = build_netlist_from_graph(graph_a, va)
    inst_b, scope_b = index_module(mod_b)
    inst_a, scope_a = index_module(mod_a)
    amb_b = ambiguous_bares(mod_b)
    amb_a = ambiguous_bares(mod_a)
    names_b = diff_net_names(mod_b)
    names_a = diff_net_names(mod_a)

    source_order: dict[str, int] = {
        uid: i for i, uid in enumerate(_walk_netlist_order(mod_b.body))
    }
    for uid in _walk_netlist_order(mod_a.body):
        if uid not in source_order:
            source_order[uid] = len(source_order)
    _past_every_uid = len(source_order)

    def _sort_key(uid: str) -> tuple[int, int, object]:
        # Connector-pane + Property are VI-level (container-less) AUTHORED
        # changes, keyed by a synthetic "kind:field" uid that never appears in
        # either side's netlist -- they'd otherwise fall past EVERY real uid
        # (tied at ``_past_every_uid``). Give them a LEADING rank (-1, before
        # every real source_order position, which is >= 0) so they lead the
        # root's output -- a module-level VI change is high-signal, like a code
        # diff's file-header hunk before the body. Connector-pane leads (rank
        # 0); property rows then order by their popover GROUP + alpha field
        # (``_PROPERTY_GROUP_RANK``), so the diff list reads in the SAME order
        # as the properties popover the reader cross-references.
        prefix, _, field = uid.partition(":")
        if prefix == "connector_pane":
            return (-1, 0, uid)
        if prefix == "property":
            return (-1, 10 + _PROPERTY_GROUP_RANK.get(field, 9), field)
        rank, tie = uid_sort(uid)
        return (source_order.get(uid, _past_every_uid), rank, tie)

    elems = [c for c in cmap.changes if c.kind in _TREE_KINDS and _in_block_diagram(c)]
    panel_rows = front_panel_rows(cmap.changes, 0)
    frame_elems = [c for c in cmap.changes if c.kind in _FRAME_KINDS]
    matching = FrameMatching(cmap.frame_pairs)
    by_path: dict[tuple[Segment, ...], list[ElementChange]] = {}
    for c in elems:
        by_path.setdefault(_segments(c, matching), []).append(c)
    frame_change_at: dict[tuple[Segment, ...], ElementChange] = {
        _segments(c, matching): c for c in frame_elems
    }

    def node_content(c: ElementChange) -> str:
        """A node change leaf's content: the real netlist instance line for
        THIS change's own side (head for added/modified, base for removed),
        falling back to the change-map's own label when the uid isn't a
        netlist instance at all (a modified CONSTANT -- constants aren't
        netlist instances; this also sidesteps the unicode ``→`` a
        constant's ``detail`` carries, since the fallback never uses it). A
        modified node's row ends with what changed, its ``detail``."""
        if c.change == "removed":
            inst, amb, names = inst_a.get(c.uid), amb_a, names_a
        else:
            inst, amb, names = inst_b.get(c.uid), amb_b, names_b
        if inst is None:
            return c.label
        modified = c.change == "modified"
        line = instance_line(inst, amb, names, modified=modified)
        if modified and c.detail:
            line += f" ({_ascii_arrows(c.detail)})"
        return line

    def struct_content(uid: str) -> str:
        """A structure's ``scope_header`` line content, from whichever side
        actually has it (head first, then base -- an unchanged structure
        exists on both; an added one only on head, removed only on base). A
        modified structure's line ends with what changed, its ``detail``.
        Falls back to the change-map's own label (never crashes) on the
        (should-never-happen) case neither side's netlist has this uid."""
        struct_c = next(
            (c for c in elems if c.uid == uid and c.kind == "structure"), None
        )
        changed = struct_c.detail if struct_c and struct_c.change == "modified" else ""
        scope = scope_b.get(uid)
        if scope is not None:
            line = scope_header(scope, amb_b, names_b)
            return f"{line} ({_ascii_arrows(changed)})" if changed else line
        scope = scope_a.get(uid)
        if scope is not None:
            return scope_header(scope, amb_a, names_a)
        return struct_c.label if struct_c is not None else uid

    def frame_label(segment: Segment) -> str:
        """The faithful DISPLAY text for one frame: the frame's own netlist
        label on its side (the netlist lists a structure's frames in the graph's
        frame order, and every location names a frame that side has)."""
        _, side, position, side_uid = segment
        scope = (scope_b if side == "after" else scope_a).get(side_uid)
        if scope is None or position >= len(scope.frames):
            raise AssertionError(
                f"the {side} netlist has no frame {position} of structure {side_uid}"
            )
        return scope.frames[position].label

    def wire_content(c: ElementChange, siblings: list[ElementChange]) -> str | None:
        """ASCII connectivity line for a standalone wire change, or ``None``
        to suppress it. An ADDED or REMOVED wire is suppressed when a NODE with
        the SAME change value is ALSO rendered at this exact containment path --
        an ADDED wire already shown inline by an added node's own
        ``instance_line`` (its inputs/outputs ARE the wires), so a separate wire
        leaf would just repeat it. A wire whose change value DIFFERS from the
        sibling node's (e.g. a REMOVED wire sharing a path with an ADDED node) is
        NOT redundant with that node's instance line -- it must still show;
        a deletion must always show. A MODIFIED wire always shows: a modified
        node's line names the new source, not that the wire moved to it.
        Otherwise: the change-map's own
        label/detail verbatim (never invent a name -- the #13 gap: a
        degenerate ``"x"`` label is rendered as-is), with any unicode arrow
        mapped to the locked ASCII syntax (``<-``/``->`` become ``=``/``->``)."""
        if c.change != "modified" and any(
            s.kind == "node" and s.change == c.change for s in siblings if s is not c
        ):
            return None
        detail = _ascii_arrows(c.detail or "")
        return f"{c.label} {detail}" if detail else c.label

    def child_uids(path: tuple[Segment, ...]) -> list[str]:
        """Distinct struct uids appearing at depth ``len(path)`` among every
        change chain that starts with ``path``, ordered by the VI's own
        source/dataflow order (``_sort_key`` / ``source_order``), NOT by
        first-appearance in ``cmap.changes``. ``_reorder_by_tree`` mutates that
        list (it re-sorts by the very rows this builds), so keying ordering off
        it would make the tree -- and the badge numbers derived from it --
        non-idempotent across re-runs."""
        depth = len(path)
        uids: set[str] = set()
        for c in cmap.changes:
            segs = _segments(c, matching)
            if len(segs) > depth and segs[:depth] == path:
                uids.add(segs[depth][0])
        return sorted(uids, key=_sort_key)

    def frames_of(path: tuple[Segment, ...], struct_uid: str) -> list[Segment]:
        """Distinct frames of ``struct_uid`` carrying changes at ``path``, in
        the VI's own frame order (the after version's frames by position, then
        before-only frames) -- NOT first-appearance over the mutated
        ``cmap.changes`` (see ``child_uids``), so nested-frame row order and
        badge numbers are idempotent."""
        depth = len(path)
        found: set[Segment] = set()
        for c in cmap.changes:
            segs = _segments(c, matching)
            if (
                len(segs) > depth
                and segs[:depth] == path
                and segs[depth][0] == struct_uid
            ):
                found.add(segs[depth])
        return sorted(found, key=lambda s: (s[1] != "after", s[2]))

    def render_struct_children(
        struct_uid: str,
        path: tuple[Segment, ...],
        depth: int,
    ) -> list[NetlistDiffRow]:
        rows: list[NetlistDiffRow] = []
        for segment in frames_of(path, struct_uid):
            child_path = (*path, segment)
            fc = frame_change_at.get(child_path)
            body = render(child_path, depth + 1)
            if fc is not None or body:
                detail = (
                    f" {_ascii_arrows(fc.detail)}"
                    if (fc is not None and fc.detail)
                    else ""
                )
                rows.append(
                    NetlistDiffRow(
                        change=fc.change if fc is not None else None,
                        depth=depth,
                        text=f'"{frame_label(segment)}":{detail}',
                        uid=fc.uid if fc is not None else None,
                        kind="frame",
                    )
                )
                rows.extend(body)
        return rows

    def render(path: tuple[Segment, ...], depth: int) -> list[NetlistDiffRow]:
        rows: list[NetlistDiffRow] = []
        here = by_path.get(path, [])
        # VI-level authored changes render at the ROOT under their own group
        # HEADING ("Connector pane", then "Properties"), LEADING the diagram
        # changes. The headings are glyph-less ``kind="heading"`` rows (NOT the
        # ``scope`` structure kind, which would wear the case/loop ⬚ glyph in
        # the viewer). Their location is always None, so they only ever land
        # at ``path == ()``. Each group's leaves keep their own uid
        # (clickable/selectable) and popover-order ``_sort_key``; the folder
        # header carries a synthetic ``group:{kind}`` uid (no CHANGES entry).
        vi_group_present = False
        if not path:
            for gkind, gtitle in (
                ("connector_pane", "Connector pane"),
                ("property", "Properties"),
            ):
                gleaves = sorted(
                    (c for c in here if c.kind == gkind),
                    key=lambda c: _sort_key(c.uid),
                )
                if not gleaves:
                    continue
                vi_group_present = True
                rows.append(
                    NetlistDiffRow(
                        change=None,
                        depth=depth,
                        text=f"{gtitle}:",
                        uid=f"group:{gkind}",
                        kind="heading",
                    )
                )
                for gc in gleaves:
                    rows.append(
                        NetlistDiffRow(
                            change=gc.change,
                            depth=depth + 1,
                            text=_LEAF_TEXT[gkind](gc, detailed=detailed),
                            uid=gc.uid,
                            kind=gkind,
                        )
                    )
        struct_by_uid = {
            c.uid: c
            for c in here
            if c.kind == "structure" and c.change in ("added", "removed", "modified")
        }
        # Tunnel changes list under their structure's header (a tunnel sits on
        # the structure's border, at the structure's own locality).
        tunnels_by_struct: dict[str, list[ElementChange]] = {}
        for c in here:
            if c.kind == "tunnel" and c.structure_uid is not None:
                tunnels_by_struct.setdefault(c.structure_uid, []).append(c)
        # A structure's OWN header must render even with NO descendant at
        # all -- an empty/childless added case, or (always) a Loop/flat
        # Sequence: neither is ``is_interactive_struct``, so its children
        # never gain its uid as a location step (they pass its own
        # locality straight through -- see ``_collect_elements``), meaning
        # ``child_uids`` alone would never surface it. So the struct uid SET
        # is the union: every structure genuinely AT this path, plus any
        # further uid only discoverable via a descendant's chain (an
        # UNCHANGED container with changed contents). Dedup order here
        # doesn't matter -- ``_sort_key`` below re-orders everything.
        struct_uids: list[str] = []
        seen: set[str] = set()
        for uid in [*struct_by_uid, *tunnels_by_struct, *child_uids(path)]:
            if uid not in seen:
                seen.add(uid)
                struct_uids.append(uid)
        # Interleave structures and leaf node/wire changes AT THIS CONTAINER
        # in the VI's own source/dataflow order (``_sort_key`` /
        # ``source_order``) -- a code diff reads top-to-bottom, not
        # structures-first-then-statements.
        siblings: list[tuple[tuple[int, int, object], str, object]] = []
        siblings += ((_sort_key(uid), "struct", uid) for uid in struct_uids)
        siblings += (
            (_sort_key(c.uid), "leaf", c)
            for c in here
            # property/connector_pane are rendered above under their group
            # folder (root only), and tunnels under their structure's header —
            # never as loose siblings.
            if c.kind in _LEAF_KINDS
            and c.kind not in ("property", "connector_pane", "tunnel")
        )
        siblings.sort(key=lambda s: s[0])
        # When VI-level groups lead the ROOT, wrap the diagram changes under a
        # matching glyph-less "Block Diagram:" folder so all three concerns
        # read as parallel groups (nothing floats at column 0). A pure code
        # diff (no VI-level groups) stays ungrouped -- rows render flush as
        # before.
        content_depth = depth
        if not path and (vi_group_present or panel_rows) and siblings:
            rows.append(
                NetlistDiffRow(
                    change=None,
                    depth=depth,
                    text="Block Diagram:",
                    uid="group:block_diagram",
                    kind="heading",
                )
            )
            content_depth = depth + 1
        for _, tag, payload in siblings:
            if tag == "struct":
                uid = payload
                assert isinstance(uid, str)
                struct_c = struct_by_uid.get(uid)
                rows.append(
                    NetlistDiffRow(
                        change=struct_c.change if struct_c is not None else None,
                        depth=content_depth,
                        text=struct_content(uid),
                        uid=uid,
                        kind="scope",
                    )
                )
                rows.extend(
                    NetlistDiffRow(
                        change=tc.change,
                        depth=content_depth + 1,
                        text=_tunnel_leaf_text(tc, detailed=detailed),
                        uid=tc.uid,
                        kind="tunnel",
                    )
                    # Already in border order (inputs first) — see outer_tunnels.
                    for tc in tunnels_by_struct.get(uid, [])
                )
                rows.extend(render_struct_children(uid, path, content_depth + 1))
                continue
            c = payload
            assert isinstance(c, ElementChange)
            if c.kind == "node":
                rows.append(
                    NetlistDiffRow(
                        change=c.change,
                        depth=content_depth,
                        text=node_content(c),
                        uid=c.uid,
                        kind="node",
                    )
                )
            elif c.kind == "wire":
                content = wire_content(c, here)
                if content is not None:
                    rows.append(
                        NetlistDiffRow(
                            change=c.change,
                            depth=content_depth,
                            text=content,
                            uid=c.uid,
                            kind="wire",
                        )
                    )
            elif c.kind in _LEAF_TEXT:
                # constant / terminal (and any future glyph-leaf kind): one
                # ``glyph + text`` renderer per kind, registered in ``_LEAF_TEXT``.
                rows.append(
                    NetlistDiffRow(
                        change=c.change,
                        depth=content_depth,
                        text=_LEAF_TEXT[c.kind](c, detailed=detailed),
                        uid=c.uid,
                        kind=c.kind,
                    )
                )
        if not path:
            rows.extend(panel_rows)
        return rows

    return render((), 0)


def format_diff(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    vi_name_a: str,
    vi_name_b: str,
    *,
    verbose: bool = False,
) -> str:
    """The ``lvkit diff`` TEXT report: ONE recursive composition tree (see
    the module section header above), both tiers over the same ``diff_uid``
    ChangeMap. Empty string means no changes -- the caller (``cmd_diff``)
    prints "No changes detected."

    Property/Health/Signature changes are ordinary ``ElementChange`` leaves
    inside the ChangeMap now (``kind="property"``/``"health"``/``"signature"``,
    see ``diff_uid``). They render at the ROOT of the tree (container-less,
    no location), LEADING every node/structure change (see
    ``_netlist_diff``'s ``_sort_key``). Properties/Health show in BOTH tiers
    (a VI going protected or broken is high-signal enough to always show);
    Signature stays verbose-only, so its rows are filtered out of the concise
    tier here.
    """
    va, vb = vi_name_a, vi_name_b
    cmap = diff_uid(graph_a, graph_b, va, vb)

    rows = _netlist_diff(graph_a, graph_b, va, vb, cmap, detailed=verbose)
    if not verbose:
        # Connector pane is verbose-only in text -- drop its leaves AND the
        # now-empty "Connector pane:" group folder header.
        rows = [
            r
            for r in rows
            if r.kind != "connector_pane" and r.uid != "group:connector_pane"
        ]

    sections: list[str] = []
    if rows:
        sections.append("\n".join(rows_to_text(rows)))

    if verbose and sections and cmap.common_node_uids:
        # #26: a pure reposition (same/re-keyed wiring) is already collapsed
        # to unchanged by diff_uid's own matching -- there is no separate
        # "moved" signal to count, so this is an unchanged-node TALLY, never
        # a reposition count. Only shown alongside a REAL change (an
        # untouched VI is "No changes detected.", not a tally of nothing).
        sections.append(f"({len(cmap.common_node_uids)} unchanged nodes)")

    return "\n\n".join(sections)


def diff_to_dict(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    vi_name_a: str,
    vi_name_b: str,
) -> dict[str, Any]:
    """The full ``lvkit diff`` as a JSON-ready dict -- ``diff_uid(...).to_dict()``
    plus a ``"before"``/``"after"`` identification pair (see #114: a diff's
    JSON body used to carry no VI identity at all, so a response read apart
    from the request that produced it -- routine once several diffs are in
    flight, since MCP tool calls dispatch concurrently, not serialized --
    couldn't be matched back to its file pair). Mirrors ``typedef_to_dict``'s
    existing ``{"typedef": name, "path": key, ...}`` convention, one block per
    side. Property/Health/Signature changes are ordinary ``ElementChange``
    entries inside ``"changes"`` now (``kind`` ``"property"``/``"health"``/
    ``"signature"``), exactly like a constant or a node -- there is no longer
    a separate top-level ``"signature"``/``"properties"``/``"health"`` array
    (JSON always includes all three, unlike the text report's verbose-only
    gating of Signature)."""
    va, vb = vi_name_a, vi_name_b
    result = diff_uid(graph_a, graph_b, va, vb).to_dict()
    result["before"] = {"name": graph_a.vi_display_name(va), "path": va}
    result["after"] = {"name": graph_b.vi_display_name(vb), "path": vb}
    return result


def netlist_diff_rows(
    graph_a: InMemoryVIGraph,
    graph_b: InMemoryVIGraph,
    vi_name_a: str,
    vi_name_b: str,
    *,
    detailed: bool = False,
) -> list[NetlistDiffRow]:
    """The SAME structured rows ``format_diff`` renders to text, exposed for
    NON-text consumers -- the HTML viewer's Tree view, so the viewer renders
    the identical netlist-diff tree as ``lvkit diff`` prints, not a client-side
    reconstruction of it. Resolves VI names, builds the ``diff_uid`` change
    map exactly like ``format_diff`` does, then returns ``_netlist_diff``'s
    rows unrendered -- Property/Health/Signature rows included alongside
    every other kind."""
    va, vb = vi_name_a, vi_name_b
    cmap = diff_uid(graph_a, graph_b, va, vb)
    return _netlist_diff(graph_a, graph_b, va, vb, cmap, detailed=detailed)


def rows_to_json(rows: list[NetlistDiffRow]) -> list[dict]:
    """JSON-ready dicts for the HTML viewer's ``__NETLIST_TREE__`` payload
    (one dict per ``NetlistDiffRow`` field, verbatim)."""
    return [
        {
            "change": r.change,
            "depth": r.depth,
            "text": r.text,
            "uid": r.uid,
            "kind": r.kind,
        }
        for r in rows
    ]


# ── Comparison helpers ────────────────────────────────────────────────


def _diff_connector_pane(
    ga: InMemoryVIGraph,
    gb: InMemoryVIGraph,
    va: str,
    vb: str,
) -> list[ElementChange]:
    """The VI's own connector-pane interface, diffed input/output-terminal by
    name, as ``kind="connector_pane"`` ``ElementChange`` leaves -- a terminal
    added/removed, or a matched (same name, both sides) terminal's type
    changing. ``uid``/``full_id`` are synthetic (``"connector_pane:{direction}:
    {name}"`` -- there is no stable LabVIEW UID for a connector-pane
    terminal), and ``label`` keeps the direction so input/output stay
    distinguishable (``"input Tree"``). Geometry/locality are always None --
    the connector pane is a VI-level facet, not a diagram element (see
    ``diff_uid``, which renders these at the tree's ROOT). Only a type change
    carries a ``detail`` transition; added/removed say it all with the label
    alone, matching every other kind's added/removed convention."""
    changes: list[ElementChange] = []
    for direction in ("input", "output"):
        if direction == "input":
            terms_a = ga.get_inputs(va)
            terms_b = gb.get_inputs(vb)
        else:
            terms_a = ga.get_outputs(va)
            terms_b = gb.get_outputs(vb)

        map_a = _terminal_map(terms_a)
        map_b = _terminal_map(terms_b)

        for name in sorted(set(map_a) | set(map_b)):
            uid = f"connector_pane:{direction}:{name}"
            label = f"{direction} {name}"
            if name not in map_a:
                changes.append(
                    ElementChange(uid, uid, "connector_pane", "added", label)
                )
            elif name not in map_b:
                changes.append(
                    ElementChange(uid, uid, "connector_pane", "removed", label)
                )
            else:
                detail = _pane_terminal_detail(map_a[name], map_b[name])
                if detail:
                    changes.append(
                        ElementChange(
                            uid,
                            uid,
                            "connector_pane",
                            "modified",
                            label,
                            detail=detail,
                        )
                    )

    # VI-level: the connector PATTERN (conId) itself changing -- a re-paned VI.
    pat_a = ga.get_vi_context(va).connector_pattern_id
    pat_b = gb.get_vi_context(vb).connector_pattern_id
    if pat_a != pat_b:
        changes.append(
            ElementChange(
                "connector_pane:pattern",
                "connector_pane:pattern",
                "connector_pane",
                "modified",
                "connector pattern",
                detail=transition(pat_a, pat_b),
            )
        )
    return changes


_DISPOSITION_NAME = {
    int(ParsedWiringRule.INVALID): "unknown",
    int(ParsedWiringRule.REQUIRED): "Required",
    int(ParsedWiringRule.RECOMMENDED): "Recommended",
    int(ParsedWiringRule.OPTIONAL): "Optional",
    int(ParsedWiringRule.DYNAMIC_DISPATCH): "Dynamic Dispatch",
}


def _pane_terminal_detail(a: Terminal, b: Terminal) -> str | None:
    """The ``old → new`` detail for a matched connector-pane terminal whose
    authored CONTRACT changed -- its type, disposition (requirement level),
    default value, or connector slot. ``None`` when nothing authored changed
    (a pure reorder never lands here: terminals match by name). Multiple changed
    facets join with ``;`` so one terminal is one change leaf (uid is per-name)."""
    facets: list[str] = []

    type_a = a.type_label()
    type_b = b.type_label()
    if type_a != type_b:
        facets.append(transition(type_a, type_b))

    # Full disposition (requirement level) is an authored contract change, so a
    # diff surfaces EVERY transition -- including Recommended<->Optional, which
    # describe deliberately collapses to its unmarked baseline (describe only
    # marks Required). The diff is finer-grained than describe here, on purpose.
    if a.wiring_rule != b.wiring_rule:
        facets.append(
            transition(
                _DISPOSITION_NAME.get(a.wiring_rule, "unknown"),
                _DISPOSITION_NAME.get(b.wiring_rule, "unknown"),
            )
        )

    default = default_change(a.default_value, b.default_value)
    if default is not None:
        facets.append(default)

    if a.index != b.index:
        facets.append(transition(f"slot {a.index}", f"slot {b.index}"))

    return "; ".join(facets) if facets else None


# Curated boolean VI Properties/KindProps flags -> display name, sourced from
# the ONE canonical maps in ``graph.models``
# (``CURATED_PROPERTY_FLAGS``/``CURATED_KIND_FLAGS``) so the diff, the netlist
# header spec, and the render-viewer's status chips can never drift into
# different flag sets -- see those maps' docstrings for what's included/
# excluded and why.
_PROPERTY_BOOL_FIELDS: tuple[tuple[str, str], ...] = tuple(
    CURATED_PROPERTY_FLAGS.items()
)
_KIND_BOOL_FIELDS: tuple[tuple[str, str], ...] = tuple(CURATED_KIND_FLAGS.items())


# Enum-valued ``ExecutionProps`` fields diffed as TRANSITIONS (old.value ->
# new.value), exactly like ``lock_state`` -- never folded into the bool-flag
# map (see ``CURATED_PROPERTY_FLAGS``'s docstring). The display name IS the
# raw field name (no curated alias, unlike ``lock_state``'s "lock").
_PROPERTY_ENUM_FIELDS: tuple[str, ...] = ("priority", "reentrancy", "exec_system")


def _mk_metadata_change(
    kind: str,
    field: str,
    label: str,
    old: object,
    new: object,
) -> ElementChange:
    """One VI-level Properties change as a ``kind="property"``
    ``ElementChange`` leaf -- ALWAYS a value transition (the field itself can
    never be added/removed; every VI has every one of these fields -- a fixed
    schema), so ``change`` is always "modified".

    ``field`` is the RAW property field name (e.g. ``lock_state``): it keys
    the synthetic ``uid``/``full_id`` (``"{kind}:{field}"``) AND, in the diff
    viewer, matches the properties popover's ``data-key`` so selecting the
    change scrolls to + highlights that popover row, and drives the row's
    popover-order sort (``_PROPERTY_GROUP_RANK``). ``label`` is the DISPLAY
    name shown in the diff row (curated, e.g. ``lock``). Geometry/locality are
    always None (see ``diff_uid``, which renders these at the tree's ROOT)."""
    uid = f"{kind}:{field}"
    detail = transition(old, new)
    return ElementChange(uid, uid, kind, "modified", label, detail=detail)


def _diff_vi_properties(pa: VIProperties, pb: VIProperties) -> list[ElementChange]:
    """Curated VI Properties changes: ``lock_state`` plus the enum fields in
    ``_PROPERTY_ENUM_FIELDS`` (all enum TRANSITIONS) plus the high-signal
    ``ExecutionProps`` flags in ``_PROPERTY_BOOL_FIELDS``, PLUS ``kind``'s
    ``typedef_status`` (an enum TRANSITION, exactly like ``lock_state``) and
    the ``_KIND_BOOL_FIELDS`` (``kind`` is a sub-struct of ``VIProperties``,
    not a separate facet -- see ``KindProps``). Every field is a fixed part
    of the VI Properties schema -- a changed field is always an old -> new
    VALUE transition, never an add/remove (see ``_mk_metadata_change``).
    Everything else on ``VIProperties`` (``lv_version``, ``vi_type``,
    window/toolbar/instance settings) is deliberately never compared -- see
    the diff philosophy note on ``_PROPERTY_BOOL_FIELDS``."""
    changes: list[ElementChange] = []
    if pa.lock_state != pb.lock_state:
        changes.append(
            _mk_metadata_change(
                "property",
                "lock_state",
                "lock",
                pa.lock_state.value,
                pb.lock_state.value,
            )
        )
    for field_name in _PROPERTY_ENUM_FIELDS:
        old_enum = getattr(pa.execution, field_name)
        new_enum = getattr(pb.execution, field_name)
        if old_enum != new_enum:
            changes.append(
                _mk_metadata_change(
                    "property",
                    field_name,
                    field_name,
                    old_enum.value,
                    new_enum.value,
                )
            )
    for field_name, label in _PROPERTY_BOOL_FIELDS:
        old_val = getattr(pa.execution, field_name)
        new_val = getattr(pb.execution, field_name)
        if old_val != new_val:
            changes.append(
                _mk_metadata_change(
                    "property",
                    field_name,
                    label,
                    bool_str(old_val),
                    bool_str(new_val),
                )
            )
    if pa.kind.typedef_status != pb.kind.typedef_status:
        changes.append(
            _mk_metadata_change(
                "property",
                "typedef_status",
                "typedef_status",
                pa.kind.typedef_status.value,
                pb.kind.typedef_status.value,
            )
        )
    for field_name, label in _KIND_BOOL_FIELDS:
        old_val = getattr(pa.kind, field_name)
        new_val = getattr(pb.kind, field_name)
        if old_val != new_val:
            changes.append(
                _mk_metadata_change(
                    "property",
                    field_name,
                    label,
                    bool_str(old_val),
                    bool_str(new_val),
                )
            )
    return changes


# ── Utility functions ─────────────────────────────────────────────────


def _terminal_map(terminals: list[Terminal]) -> dict[str, Terminal]:
    """Map terminals by name."""
    return {t.name: t for t in terminals if t.name}


def _const_label(c: Constant) -> str:
    """Short FAITHFUL label for a constant in a frame diff (``type_descriptor()``
    already handles the error-cluster case internally)."""
    type_str = c.lv_type.type_descriptor() if c.lv_type else "unknown"
    return f"{type_str} constant"
