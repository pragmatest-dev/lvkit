"""Join the graph (semantics) with the layout (geometry) into a Scene.

This is the one place that reads BOTH the graph and the heap-derived
``Layout`` — everywhere else in the renderer only sees one or the other.
The result, ``Scene``, is a backend-agnostic view model: drawing code never
touches the graph or the raw heap XML again.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..graph.core import InMemoryVIGraph
from ..graph.models import (
    AnyGraphNode,
    CaseStructureNode,
    ConstantNode,
    DisableStructureNode,
    EventStructureNode,
    FormulaNode,
    LoopNode,
    PrimitiveNode,
    SequenceNode,
    StructureNode,
    VINode,
    Wire,
    WireEnd,
)
from ..graph.node_configuration import input_node_settings
from ..graph.op_walk import _selector_label
from ..graph.operations import frame_position, position_of, structure_frames
from ..graph.timed_structure import (
    TimedOwner,
    data_node_title,
    timed_owners,
    timing_field_of,
)
from ..models import (
    FPTerminal,
    LoopKind,
    LVType,
    LVTypeKind,
    Terminal,
    TunnelMode,
    TunnelTerminal,
    XDataNodeRole,
    _is_error_cluster,
)
from ..parser.constants import (
    TUNNEL_CLASS_CASE_SEL,
    TUNNEL_CLASS_EVENT_DYNAMIC,
    TUNNEL_CLASS_EVENT_TIMEOUT,
)
from ..parser.layout import (
    Layout,
    Point,
    Rect,
    build_layout,
    bundle_aggregate_columns,
)
from ..parser.nodes.unhandled import is_unhandled_class, unhandled_node_label
from ..parser.wire_table import FAITHFUL_WIRE_TABLE
from .backend import SvgBackend
from .glyph import ArithGlyph, CompoundArithGlyph, Glyph, wrap_label
from .glyphs.decorations import DecorationGlyph, PictureGlyph, decoration_glyph
from .lane_pass import BranchCtx, apply_lane_pass
from .nodes import (
    _CLUSTER_MUX_TYPES,
    GlyphContext,
    node_doc_url,
    resolve_glyph,
    resolve_subvi_source,
    string_const_display,
)
from .style import WireStyle, numeric_repr, type_family, wire_style
from .wire_router import WireRouter, _compress, straighten_faithful

logger = logging.getLogger(__name__)


def _is_boundary_mux(node: AnyGraphNode, graph: InMemoryVIGraph) -> bool:
    """A structure-boundary data multiplexer that LabVIEW never draws as a box.

    An ``nMux`` ("Node Multiplexer") is EITHER a visible Bundle/Unbundle By Name
    — a box listing accessed field NAMES — OR the compiler's shift-register/
    tunnel muxer, which merges a whole value at a structure boundary and is never
    drawn. The RELIABLE discriminator is the field-access terminals: a real
    Bundle/Unbundle always has ``nmux_role=="list"`` terminals (one per accessed
    field); the compiler muxer has NONE (``list`` role is only assigned to
    Bundle/Unbundle field DCOs — see construction.py::_enrich_nmux_terminals).

    So skip drawing ONLY the fieldless compiler muxer. A Bundle/Unbundle is
    ALWAYS drawn even when its cluster type's field NAMES don't resolve (e.g. a
    typedef whose VCTP failed to serialize): the glyph falls back to ``[index]``
    labels rather than leaving a blank hole. Field-name resolution must never
    decide whether a user node is visible.
    """
    if node.node_type != "nMux":
        return False
    return not any(t.nmux_role == "list" for t in node.terminals)


@dataclass(frozen=True)
class RenderTerminal:
    """A terminal joined to its on-diagram center point (and heap rect)."""

    terminal: Terminal
    center: Point
    # The terminal's own heap ``termBounds`` rect (absolute). Kept because some
    # glyphs (arithmetic triangles) are sized/placed from the union of their
    # terminal rects, not the 32x32 node box — see draw.py::draw_node.
    bounds: Rect | None = None


@dataclass(frozen=True)
class RenderFPTerminal:
    """A front-panel control/indicator terminal placed on the diagram."""

    terminal: FPTerminal
    bounds: Rect
    center: Point
    label_visible: bool = True
    # Absolute rect of the terminal's on-diagram label at its DEVELOPER-PLACED
    # position (``Layout.label_bounds`` — the fPTerm's own ``<label>`` child,
    # ~one line of text: left of an input, right of an output, above/below).
    # None when the heap carried no label rect; the renderer then falls back to
    # the default 'centered just above the terminal' offset.
    label_bounds: Rect | None = None
    # Frame path of the interactive-structure frame this terminal sits in
    # (derived from the node it wires to) — so an indicator placed inside a
    # case/sequence frame hides with that frame instead of showing in all of
    # them. () = base/always-visible (the usual boundary terminal).
    frame_path: FramePath = ()


# Root->leaf (raw structure uid, str(frame position)) segments naming which
# interactive-structure frame(s) an item belongs to -- a frame is addressed by
# its position in its structure's ``frames``; what a person sees for it is its
# label (``Scene.frame_labels``). () =
# base/always-visible (top level, inside a loop, or inside a flat sequence —
# only CASE structures and STACKED sequences are interactive, see
# _frame_path).
FramePath = tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class RenderLabel:
    """A constant's developer-authored OWNED LABEL (free text) drawn at its heap
    position (``Layout.label_bounds``). ``text`` may hold embedded newlines
    (LabVIEW owned labels are multi-line)."""

    text: str
    bounds: Rect


def _header_label(
    node: AnyGraphNode, owner: TimedOwner | None, graph: InMemoryVIGraph
) -> str | None:
    """``RenderNode.header_label``; a data node with a label of its own keeps it."""
    title = data_node_title(owner.role if owner is not None else None, node.label)
    if title is not None:
        return title
    if node.node_type and is_unhandled_class(node.node_type, graph.primitive_catalog):
        return unhandled_node_label(node.node_type, graph.primitive_catalog)
    return None


def _configuration(
    node: AnyGraphNode, owner: TimedOwner | None, wired_dest: frozenset[str]
) -> tuple[str, ...]:
    """``RenderNode.configuration``: the settings of an Input Node, a setting whose
    input terminal receives a wire reading as wired."""
    if (
        owner is None
        or owner.role is not XDataNodeRole.INPUT
        or not isinstance(node, PrimitiveNode)
    ):
        return ()
    wired = {
        timing_field_of(t)
        for t in node.terminals
        if t.direction == "input" and t.id in wired_dest
    }
    return tuple(input_node_settings(node, {f for f in wired if f is not None}))


@dataclass(frozen=True)
class RenderNode:
    """A non-structure graph node (primitive, SubVI call, constant, ...)."""

    node: AnyGraphNode
    bounds: Rect
    # Resolved once here (the graph-driven join point) via the P2 resolver
    # chain (render/nodes.py::resolve_glyph) — draw.py never sees the graph,
    # only this already-resolved Glyph, per the "backend-agnostic view
    # model" rule. resolve_glyph() never returns None (FallbackBoxResolver
    # always succeeds), so this is required, not optional.
    glyph: Glyph
    # The node's DOCUMENT-LOCAL id (its uid), i.e. ``node.id`` with the
    # ``vi_key::`` prefix stripped (same ``_strip_prefix`` the sibling data-* ids
    # use). This is what ``data-node`` emits — a within-SVG match key for the JS
    # hover panel and the docs NAV map — so the SVG never carries the absolute
    # source path (the vi_key). Never a cross-corpus identity; the graph still
    # keys everything by the full ``node.id``/``vi_key``.
    dom_id: str = ""
    terminals: list[RenderTerminal] = field(default_factory=list)
    label_visible: bool = True
    frame_path: FramePath = ()
    # A constant's owned-label free text (task #77), when it has one.
    owned_label: RenderLabel | None = None
    # A SubVI's own source .vi, RELATIVE (POSIX separators) to the rendered
    # (top-level) VI's directory (task #76) — click-navigation identity, INERT
    # here: the renderer never emits links/JS, only this data-carrying
    # attribute (draw.py turns it into ``data-lv-vi-rel``; the VS Code
    # extension supplies the behavior). None for non-VINode nodes and for any
    # SubVI whose source doesn't resolve to a project-local file (see
    # ``_subvi_rel_path``).
    subvi_rel: str | None = None
    # The NI docs page of the node's primitive or vi.lib VI (``node_doc_url``), read
    # from the graph's catalog here so the drawing never needs the graph.
    doc_url: str | None = None
    # The hover header shown in place of the node's stored name: how a node of a
    # class lvkit has no handler for is named (``unhandled_node_label``, from the
    # run's catalog, as its box is), or a data node's role; None for every other
    # node.
    header_label: str | None = None
    # What an Input Node is set to, one ``name: value`` line per setting
    # (``input_node_settings``); empty for every other node.
    configuration: tuple[str, ...] = ()


@dataclass(frozen=True)
class RenderBorderTerminal:
    """A structure border glyph (loop N/i/cond, case selector, shift reg).

    ``terminal`` is the graph Terminal when one exists (N/lMax, shift
    registers, auto-index tunnels, case selector); it's None for the loop
    index/test DCOs (i/cond), which the graph doesn't model as full
    Terminal objects — their existence is instead guaranteed by the
    structure kind (see ``_LOOP_GUARANTEED_KINDS``).

    ``glyph_kind`` is the fixed decoration to draw: "N", "i", "cond",
    "sr_down", "sr_up", "autoindex" (array index/accumulate — [ ] brackets),
    "concatenate" (auto-concatenating output tunnel — two side-by-side
    type-color blocks), "tunnel" (last-value passthrough — a filled type-color
    block), "tunnel_condition" (a Conditional tunnel's ``?`` condition
    terminal), "selector", or None. ``color`` is the type color for a filled
    "tunnel"/"concatenate" glyph, the "autoindex" brackets, and the
    "tunnel_condition" outline.
    """

    terminal: Terminal | None
    bounds: Rect
    glyph_kind: str | None = None
    color: str | None = None
    # For a "cond" (while-loop conditional) terminal: True when the loop is
    # Continue-if-True (draw green) rather than the default Stop-if-True (red).
    # Sourced from the loop node's ``stop_condition_inverted`` (heap bit 16).
    cond_continue: bool = False
    # For an OUTPUT "tunnel": the set of frames (str(position)) in
    # which this tunnel is left unwired. LabVIEW's "Use Default If Unwired" —
    # the tunnel draws with a hole (default value) ONLY in those frames, solid
    # in the frames that do wire it. Empty = always solid. Per-frame because the
    # border terminal is redrawn inside each frame group (see draw.draw_scene).
    unwired_frames: frozenset[str] = frozenset()
    # The developer HID this border terminal via LabVIEW's "Visible Items"
    # (loop i/N/cond only — see LoopNode.hidden_border_terminals). The glyph is
    # still emitted (so the scene stays complete and a future "show hidden"
    # viewer toggle can reveal it), but draw.py skips it by default.
    hidden: bool = False


@dataclass(frozen=True)
class RenderStructure:
    """A structure node (loop, case, sequence, in-place element)."""

    node: StructureNode
    bounds: Rect
    border_terminals: list[RenderBorderTerminal] = field(default_factory=list)
    # This structure's OWN interactive-ancestor path (computed from its
    # parent chain) — non-empty when this structure itself sits inside
    # another CASE structure's or STACKED sequence's frame, so its
    # border/chrome draws inside that ancestor's frame group instead of the
    # base layer.
    frame_path: FramePath = ()
    # Raw (VI-name-stripped) uid of this structure — the stable key into
    # Scene.default_frame / Scene.frame_values for selector chrome (case or
    # stacked sequence).
    raw_uid: str = ""
    # Flat-sequence film-strip divider x-positions (absolute), one per
    # inter-frame boundary (frames 1..N-1) — from Layout.sequence_dividers.
    # Empty for every other structure kind.
    dividers: list[float] = field(default_factory=list)


@dataclass(frozen=True)
class RenderWireNet:
    """One source terminal's wires, grouped (a fan-out is one net)."""

    source: Wire | None  # the first wire in the net, for source metadata
    style: WireStyle
    branches: list[list[Point]] = field(default_factory=list)
    # The raw uid of the sink terminal each branch ends at, parallel to
    # ``branches``.
    sinks: list[str] = field(default_factory=list)
    junctions: list[Point] = field(default_factory=list)
    # Receiving-terminal points where source/dest normalized types differ —
    # LabVIEW's implicit-conversion coercion dot (see style.coercion_key).
    coercion_dots: list[Point] = field(default_factory=list)
    frame_path: FramePath = ()
    # Raw uid of the INNERMOST structure containing BOTH endpoints, or None for
    # a wire at the root diagram / not fully contained. This is the net's
    # CONTAINMENT owner — the composite render tree draws each net inside its
    # container's diagram so a container body occludes wires behind it but never
    # its own inner wires (see _innermost_common_container).
    container_uid: str | None = None


@dataclass(frozen=True)
class RenderCoercionDot:
    """One arithmetic-primitive coercion dot (scene.py::_arith_coercion_dots),
    frame-tagged like every other scene item so a dot on a hidden case
    frame's node stays hidden until that frame is selected."""

    point: Point
    frame_path: FramePath = ()


@dataclass(frozen=True)
class RenderDecoration:
    """A block-diagram decoration (cosm shape) placed for drawing: a pure-visual
    Flat Frame / Line / Arrow. ``dom_id`` (the raw heap uid) keys its paint rank
    in ``Scene.z_order`` so it interleaves with nodes in LabVIEW's zPlaneList
    order; ``container_uid`` is the raw uid of the structure it lives in (None at
    the root). Never a graph node."""

    dom_id: str
    bounds: Rect
    glyph: DecorationGlyph
    container_uid: str | None = None


@dataclass(frozen=True)
class Scene:
    """Backend-agnostic view model for one VI's block diagram."""

    bounds: Rect
    # The VI's own extracted icon raster (_ICON.png), from the layout build_scene
    # used — carried so a consumer (the render aside / viewer) can show the real
    # icon without a second heap read (graph.get_layout is None when the graph
    # was loaded without layout=True). Not drawn into the diagram itself.
    icon_png: Path | None = None
    fp_terminals: list[RenderFPTerminal] = field(default_factory=list)
    nodes: list[RenderNode] = field(default_factory=list)
    structures: list[RenderStructure] = field(default_factory=list)
    wire_nets: list[RenderWireNet] = field(default_factory=list)
    coercion_dots: list[RenderCoercionDot] = field(default_factory=list)
    # raw struct uid (case or stacked sequence) -> default selector value
    # (str), and -> the ordered list of ALL selector values — the SVG
    # selector chrome's click-to-cycle metadata (see draw.py's lv-selector /
    # __init__.py's JS).
    default_frame: dict[str, str] = field(default_factory=dict)
    frame_values: dict[str, list[str]] = field(default_factory=dict)
    # raw struct uid -> {selector-value identity -> faithful DISPLAY label}
    # (enum item names, "No Error"/"Error", quoted strings, "a, b", "a..b").
    # Keyed by the same identity strings as ``frame_values`` so the JS/frame
    # paths stay stable; only the shown text differs.
    frame_labels: dict[str, dict[str, str]] = field(default_factory=dict)
    # raw struct uid of ERROR-cluster case structures -> {selector value ->
    # True if that frame is the No-Error (green) case, else False (red)}.
    error_frame_no_error: dict[str, dict[str, bool]] = field(default_factory=dict)
    # Z-ORDER paint rank per raw uid (from Layout.z_order) — LabVIEW's back-to-
    # front zPlaneList order. The composite render tree sorts each container's
    # children by this so a later (higher-rank) sibling occludes earlier ones.
    # Render-only paint order; containment comes from each node's own parent.
    z_order: dict[str, int] = field(default_factory=dict)
    # WIRE paint rank per source terminal uid (from Layout.wire_z) — LabVIEW's
    # separate signalList order (wires are NOT in zPlaneList). The composite
    # sorts each container's wire nets by this so crossings paint in that order.
    wire_z: dict[str, int] = field(default_factory=dict)
    # Block-diagram decorations (cosm shapes) — pure visual, drawn z-ordered with
    # nodes in each container's diagram (never graph nodes).
    decorations: list[RenderDecoration] = field(default_factory=list)


def _strip_prefix(qualified_id: str, vi_name: str) -> str:
    prefix = f"{vi_name}::"
    if qualified_id.startswith(prefix):
        return qualified_id[len(prefix) :]
    return qualified_id


def _is_stacked_sequence(node: AnyGraphNode) -> bool:
    return isinstance(node, SequenceNode) and not node.sequence_kind.drawn_flat


def _frame_path(
    node: AnyGraphNode,
    by_id: dict[str, AnyGraphNode],
    vi_name: str,
) -> FramePath:
    """Root->leaf ``(raw_struct_uid, str(frame position))`` segments for each
    interactive-structure ancestor of ``node`` — walks the ``parent`` chain.

    Scope is CASE structures and STACKED sequences (roadmap #17 + this
    feature): loops and flat sequences are skipped, so their children always
    get ``()`` (base/always-visible), matching their unchanged
    show-everything rendering.
    """
    segs: list[tuple[str, str]] = []
    cur: AnyGraphNode | None = node
    while cur is not None and cur.parent:
        parent = by_id.get(cur.parent)
        if parent is None:
            break
        if isinstance(
            parent,
            (CaseStructureNode, DisableStructureNode, EventStructureNode),
        ) or _is_stacked_sequence(parent):
            raw = _strip_prefix(parent.id, vi_name)
            segs.append((raw, _frame_address(parent, cur)))
        cur = parent
    segs.reverse()
    return tuple(segs)


def _frame_address(
    struct: AnyGraphNode, item: AnyGraphNode | FPTerminal | TunnelTerminal
) -> str:
    """How a frame-path segment names ``item``'s frame of ``struct``: the
    frame's position (``operations.frame_position`` of the frame key ``item``
    carries)."""
    position = frame_position(structure_frames(struct), item.frame)
    return str(position if position is not None else item.frame)


def _fp_terminal_frame_path(
    t: FPTerminal,
    by_id: dict[str, AnyGraphNode],
    vi_name: str,
) -> FramePath | None:
    """Structural ``FramePath`` for an FP terminal's on-diagram GLYPH, seeded
    from the terminal's own ``parent``/``frame`` stamp (see
    ``graph/construction.py``'s FP-terminal frame-attribution pass) instead
    of a ``GraphNode``'s ``_frame_path`` walk — an ``FPTerminal`` isn't
    itself a graph node (one ``FPTerminal`` is shared VI-wide, not one per
    on-diagram placement, since the same control can be referenced from
    multiple frames), so it can't just BE the ``node`` that walk starts
    from. This mirrors that walk: the terminal's immediate parent structure
    is the leaf segment (using the terminal's own ``frame``), then any
    further ancestors come from that structure's OWN ``_frame_path``.

    Returns ``None`` (never ``()``) when the terminal wasn't stamped (it was
    never referenced via an sRN inside a frame) so callers can fall back to
    the wire-connectivity heuristic instead of wrongly treating it as
    confirmed always-visible base content.
    """
    if t.parent is None:
        return None
    parent = by_id.get(t.parent)
    if parent is None:
        return None
    segs = list(_frame_path(parent, by_id, vi_name))
    if isinstance(
        parent,
        (CaseStructureNode, DisableStructureNode, EventStructureNode),
    ) or _is_stacked_sequence(parent):
        segs.append((_strip_prefix(parent.id, vi_name), _frame_address(parent, t)))
    return tuple(segs)


def encode_frame_path(path: FramePath) -> str:
    """``"struct:position;struct2:position2"`` — root->leaf, insertion order
    (already deterministic: built by walking the parent chain of nodes returned
    in sorted, byte-reproducible order by ``iter_nodes``)."""
    return ";".join(f"{s}:{v}" for s, v in path)


def _frame_compatible(node_path: FramePath, wire_path: FramePath) -> bool:
    """Whether ``node_path`` content COULD ever be visible at the same time
    as ``wire_path`` content, for SOME assignment of every interactive
    structure's active frame.

    Two frame paths are compatible unless they disagree on the SAME
    structure's required value (e.g. case ``701`` needs ``"1"`` for one and
    ``"2"`` for the other — those two frames are mutually exclusive, so a
    node exclusive to frame 2 can never actually obstruct a wire that's
    only ever drawn in frame 1, no matter how their heap-derived bounding
    boxes happen to overlap). A structure that appears in only one of the
    two paths doesn't constrain anything — some other combination of
    clicks could still bring both into view, so it stays a real obstacle.
    """
    wire_vals = dict(wire_path)
    for struct_id, value in node_path:
        wire_value = wire_vals.get(struct_id)
        if wire_value is not None and wire_value != value:
            return False
    return True


def _is_default_visible(path: FramePath, default_frame: dict[str, str]) -> bool:
    """Whether every segment of ``path`` matches that case's default frame
    (vacuously True for ``()`` — base content stays always-visible/fatal)."""
    return all(default_frame.get(s) == v for s, v in path)


def _shown_index(idx: int | None, n_frames: int, default: int = 0) -> int:
    """The frame index to open a stacked structure on: ``idx`` when it is a
    valid local frame index (``0 <= idx < n_frames``), else ``default``. One
    place for the range check every structure branch in ``_frame_info`` shares.
    (The parser already range-checks a ``dIdx``-derived ``displayed_frame``, but
    a case's may instead come from the dataspace selector table, so the guard is
    still load-bearing here.)"""
    return idx if idx is not None and 0 <= idx < n_frames else default


def _frame_info(
    nodes: list[AnyGraphNode],
    vi_name: str,
    graph: InMemoryVIGraph,
) -> tuple[
    dict[str, str],
    dict[str, list[str]],
    dict[str, dict[str, str]],
    dict[str, dict[str, bool]],
]:
    """raw struct uid -> the default frame, -> the ordered list of ALL frames
    (selector chrome click-to-cycle metadata), -> faithful DISPLAY labels per
    frame, and -> for error-cluster cases, which frames are the No-Error
    (green) frame. A frame is named by its position (``str``) in the
    structure's ``frames``; only ``frame_labels`` holds what a person sees.

    Cases open on the frame LabVIEW last displayed, else their No-Error /
    default / first frame; stacked sequences open on ``node.displayed_frame``
    (the heap ``dIdx`` when it is a valid local index — see
    ``parser/nodes/base.parse_displayed_frame``), else frame 0.
    """
    default_frame: dict[str, str] = {}
    frame_values: dict[str, list[str]] = {}
    frame_labels: dict[str, dict[str, str]] = {}
    error_no_error: dict[str, dict[str, bool]] = {}
    for node in nodes:
        if isinstance(node, CaseStructureNode) and node.frames:
            raw = _strip_prefix(node.id, vi_name)
            positions = [str(i) for i in range(len(node.frames))]
            frame_values[raw] = positions
            sel_t = (
                graph.get_terminal(node.selector_terminal)
                if node.selector_terminal
                else None
            )
            lv_type = sel_t.lv_type if sel_t else None
            is_error = bool(lv_type and _is_error_cluster(lv_type))
            # Open on the frame LabVIEW last displayed (from the dataspace
            # selector table). Without it (BD-only load), an error cluster
            # opens on its No-Error (main-path) frame — LabVIEW's convention and
            # where the logic lives — NOT the Error frame, which is the semantic
            # default. Otherwise fall back to the default frame, else frame 0.
            shown = None
            di = _shown_index(node.displayed_frame, len(node.frames), default=-1)
            if di >= 0:
                shown = node.frames[di]
            if shown is None and is_error:
                shown = next(
                    (f for f in node.frames if f.is_no_error),
                    None,
                )
            if shown is None:
                shown = next(
                    (f for f in node.frames if f.is_default),
                    node.frames[0],
                )
            default_frame[raw] = str(position_of(node.frames, shown))
            frame_labels[raw] = {
                position: _selector_label(f, lv_type, is_error)
                for position, f in zip(positions, node.frames, strict=True)
            }
            if is_error:
                # The No-Error (green) frame is the status==False case; every
                # other frame — the "Error" frame, including when it
                # is the structure's default — is red.
                error_no_error[raw] = {
                    position: f.is_no_error
                    for position, f in zip(positions, node.frames, strict=True)
                }
        elif isinstance(node, DisableStructureNode) and node.frames:
            # Disable structure: no runtime selector / no lv_type to derive a
            # faithful display label from — CaseFrame.selector_value already
            # IS the display text ("Enabled"/"Disabled"/a symbol condition/
            # "Frame N"), so each frame's label is that value.
            raw = _strip_prefix(node.id, vi_name)
            positions = [str(i) for i in range(len(node.frames))]
            frame_values[raw] = positions
            frame_labels[raw] = {
                position: str(f.selector_value)
                for position, f in zip(positions, node.frames, strict=True)
            }
            # Prefer the SAVED VISIBLE frame (heap ``dIdx``, range-checked) — the
            # frame the user had open when the VI was saved. For a Conditional
            # Disable this can differ from the ENABLED subdiagram: you can save
            # while viewing a disabled frame (issue #30). When there is no valid
            # ``dIdx`` (an out-of-range legacy ordinal / INT_MIN sentinel on a
            # plain Diagram Disable), fall back to showing the enabled
            # subdiagram — the code that compiles/runs: the "Enabled" label,
            # then ``active_frame`` (``activeDiag``, the enabled index), then
            # default/first.
            di = _shown_index(node.displayed_frame, len(node.frames), default=-1)
            shown = node.frames[di] if di >= 0 else None
            if shown is None:
                shown = next(
                    (f for f in node.frames if str(f.selector_value) == "Enabled"),
                    None,
                )
            af = _shown_index(node.active_frame, len(node.frames), default=-1)
            if shown is None and af >= 0:
                shown = node.frames[af]
            if shown is None:
                shown = next(
                    (f for f in node.frames if f.is_default),
                    node.frames[0],
                )
            default_frame[raw] = str(position_of(node.frames, shown))
        elif (
            isinstance(node, SequenceNode)
            and not node.sequence_kind.drawn_flat
            and node.frames
        ):
            # Open a stacked sequence on the frame LabVIEW last displayed (heap
            # ``dIdx``, range-checked in the parser), else frame 0.
            raw = _strip_prefix(node.id, vi_name)
            frame_values[raw] = [str(i) for i in range(len(node.frames))]
            default_frame[raw] = str(
                _shown_index(node.displayed_frame, len(node.frames))
            )
        elif isinstance(node, EventStructureNode) and node.frames:
            # Event structure: keyed by frame INDEX (like a stacked sequence,
            # not a case) — the active frame is chosen at runtime by whichever
            # event fires, not a selector wire/value. frame_labels carries
            # each frame's event_label — faithful for the displayed frame,
            # reconstructed from its EventSpec for every other frame (falls
            # back to "[N]" when unresolvable) — see EventFrame /
            # parser/nodes/event.py.
            raw = _strip_prefix(node.id, vi_name)
            values = [str(i) for i in range(len(node.frames))]
            frame_values[raw] = values
            default_frame[raw] = str(
                _shown_index(node.displayed_frame, len(node.frames))
            )
            frame_labels[raw] = {
                str(i): f.event_label for i, f in enumerate(node.frames)
            }
    return default_frame, frame_values, frame_labels, error_no_error


# String-constant glyph text metrics — keep in sync with
# ConstantGlyph.text_size and glyph._draw_wrapped's pad/line_h.
_CONST_TEXT_SIZE = 9.0
_CONST_PAD = 2.5
_CONST_LINE_H = _CONST_TEXT_SIZE + 2.0


def _string_const_lines(display: str, box_w: float, measure: SvgBackend) -> int:
    """Number of wrapped rows a string constant's DISPLAY text occupies at our
    font in a box of width ``box_w`` — honoring explicit newlines, then greedy
    word-wrap (identical to ConstantGlyph._draw_wrapped, minus the height cap)."""
    avail_w = box_w - 2 * _CONST_PAD
    n = 0
    for seg in display.split("\n"):
        if not seg:
            n += 1
            continue
        if avail_w <= 0:
            n += 1
            continue
        n += max(1, len(wrap_label(seg, avail_w, measure, _CONST_TEXT_SIZE, 100000)))
    return max(1, n)


def _trim_string_const_geom(
    graph: InMemoryVIGraph,
    vi_name: str,
    layout: Layout,
) -> tuple[dict[str, Rect], dict[str, Point]]:
    """Trimmed geometry for string-constant boxes (task #27). Anchored at the
    heap TOP-LEFT: x1/y1 and width are untouched; ONLY the bottom edge (y2)
    moves UP to the wrapped-text height at our font (never past the heap
    bottom — we only trim empty vertical space, never grow). The oversized
    heap boxes (LabVIEW's own larger font) otherwise make some interior wires
    unroutable.

    Returns (raw uid -> trimmed node bounds, raw uid -> its output terminal
    center clamped onto the shrunk box) so the router obstacle, the drawn box,
    and the wire attach point all use the same shrunk rect."""
    measure = SvgBackend()
    bounds_out: dict[str, Rect] = {}
    centers_out: dict[str, Point] = {}
    for node in graph.iter_nodes(vi_name):
        if not isinstance(node, ConstantNode) or type_family(node.lv_type) != "string":
            continue
        raw = _strip_prefix(node.id, vi_name)
        b = layout.node_bounds.get(raw)
        if b is None:
            continue
        x1, y1, x2, y2 = b
        raw_val = node.raw_value if node.value is None else node.value
        display = string_const_display(raw_val)
        n = _string_const_lines(display, x2 - x1, measure)
        needed = 2 * _CONST_PAD + n * _CONST_LINE_H
        new_bottom = min(y2, y1 + needed)
        if new_bottom >= y2:
            continue  # nothing to trim
        bounds_out[raw] = (x1, y1, x2, new_bottom)
        # The heap terminal center sits at the box's vertical MIDDLE and does
        # NOT follow the box, so after trimming it would dangle below the
        # shrunk box. Re-anchor it to the NEW box: right edge (x2), vertical
        # middle of the shrunk rect — so the wire attaches to the box's right
        # edge, not empty space. (Output exits right, so x2 is the attach x.)
        centers_out[raw] = (x2, (y1 + new_bottom) / 2)
    return bounds_out, centers_out


def _formula_border_centers(
    by_id: dict[str, AnyGraphNode],
    vi_name: str,
    layout: Layout,
) -> dict[str, tuple[float, float]]:
    """New attach points for every Formula Node terminal: its heap Y kept, but X
    snapped to the box's LEFT border (inputs) or RIGHT border (outputs) so the
    wire ends on the tunnel drawn there rather than at the terminal's interior
    heap point (which the opaque box would cover)."""
    out: dict[str, tuple[float, float]] = {}
    for node in by_id.values():
        if not isinstance(node, FormulaNode):
            continue
        raw = _strip_prefix(node.id, vi_name)
        bounds = layout.node_bounds.get(raw)
        if bounds is None:
            continue
        x1, _, x2, _ = bounds
        for t in node.terminals:
            key = _strip_prefix(t.id, vi_name)
            center = layout.terminal_centers.get(key)
            if center is None:
                continue
            out[key] = (x1 if t.direction != "output" else x2, center[1])
    return out


def _render_terminals(
    node: AnyGraphNode,
    layout: Layout,
    vi_name: str,
    node_bounds: Rect | None = None,
) -> list[RenderTerminal]:
    result: list[RenderTerminal] = []
    for t in node.terminals:
        key = _strip_prefix(t.id, vi_name)
        center = layout.terminal_centers.get(key)
        if center is None:
            logger.debug("no geometry for terminal %s", t.id)
            continue
        result.append(
            RenderTerminal(
                terminal=t,
                center=center,
                bounds=layout.node_bounds.get(key),
            )
        )
    if node.node_type in _CLUSTER_MUX_TYPES and node_bounds is not None:
        result = _reposition_mux_terminals(result, node_bounds)
    return result


def _reposition_mux_terminals(
    terminals: list[RenderTerminal],
    node_bounds: Rect,
) -> list[RenderTerminal]:
    """Give a Bundle's two aggregate terminals DISTINCT connector-pane boxes.

    A Bundle-By-Name ``nMux`` has TWO aggregate terminals — the input source
    cluster and the output assembled cluster — that share ONE heap DCO box (the
    output owns it; the input aliases it with no box of its own). Left as-is they
    resolve to the SAME rect, so the hover connector-panel treats them as one
    shared slot and cannot tell input from output — it then draws the input
    cluster entering on the same side as the output (the reported tooltip
    "double-drive"). Give each its own column: the OUTPUT keeps its real box (the
    EDGE column, flush to the node's exposed side — right for the usual
    right-hand aggregate); the INPUT takes the equal-width column immediately on
    the field-facing side of it — the empty band the heap leaves between the
    field cells and the box. ``draw._term_side_and_frac`` then reads the edge box
    as its exposed side and the interior column as TOP — LabVIEW's connector pane
    (input cluster in at the top, output cluster out at the exposed side), and
    the two boxes' union is the full aggregate width the glyph draws its two
    columns across.

    This sets only the panel/glyph geometry (``bounds``). The on-diagram wire
    endpoint of the position-less input is corrected separately, before wire
    decode, in ``layout._reanchor_nmux_aggregate_inputs`` (keep the two in step);
    the wires themselves are LabVIEW's own decoded geometry, never re-routed. An
    Unbundle (a single aggregate that already owns its edge box) is left alone.
    """
    aggs = [rt for rt in terminals if rt.terminal.nmux_role == "agg"]
    agg_box = next((rt.bounds for rt in aggs if rt.bounds is not None), None)
    if agg_box is None or len(aggs) < 2:
        return terminals
    interior, edge = bundle_aggregate_columns(agg_box, node_bounds)
    out: list[RenderTerminal] = []
    for rt in terminals:
        if rt.terminal.nmux_role == "agg" and rt.bounds == agg_box:
            box = edge if rt.terminal.direction == "output" else interior
            out.append(replace(rt, bounds=box))
        else:
            out.append(rt)
    return out


# TunnelTerminal.tunnel_type -> fixed glyph kind, for border terminals the
# graph DOES model (they're real wireable dataflow terminals: N/lMax takes
# an optional input wire, SR/auto-index carry real data). "selector" also
# matches by name because the graph tags it that way (construction.py)
# rather than always setting tunnel_type="caseSel".
#
# "eventTimeout"/"eventDyn" are an Event Structure's own two bespoke border
# DCOs (see parser/nodes/event.py): the ``eventTimeOut`` value input (top-left
# HOURGLASS box, in the position a For-Loop's N terminal occupies) and the
# ``eventDynDCO`` dynamic-event-registration refnum pair (small GREEN boxes at
# their real heap position — LabVIEW places them top+bottom in some VIs,
# left+right in others; position is heap geometry, not assumed here).
_TUNNEL_GLYPH_KIND = {
    "lMax": "N",
    "lSR": "sr_down",
    "rSR": "sr_up",
    "lpTun": "autoindex",
    TUNNEL_CLASS_CASE_SEL: "selector",
    TUNNEL_CLASS_EVENT_TIMEOUT: "eventTimeout",
    TUNNEL_CLASS_EVENT_DYNAMIC: "eventDyn",
    "initFeedback": "feedback_init",
}

# Border terminals a loop is GUARANTEED to have, purely as a function of
# ``LoopNode.loop_type`` — a For Loop always has N (top-left) and i
# (bottom-left); a While Loop always has i (bottom-left) and a stop
# condition (bottom-right). The graph doesn't model i/cond as Terminal
# objects (they're not wireable inputs), so their existence comes from
# this structure-type table, not from finding a graph Terminal or even a
# successfully-parsed DCO — only their POSITION comes from heap geometry.
_LOOP_GUARANTEED_KINDS: dict[LoopKind, tuple[str, ...]] = {
    LoopKind.FOR: ("N", "i"),
    LoopKind.WHILE: ("i", "cond"),
    LoopKind.TIMED: ("i", "cond"),
}


def _structure_borders(
    node: StructureNode,
    layout: Layout,
    vi_name: str,
    wired_dest: frozenset[str] = frozenset(),
) -> list[RenderBorderTerminal]:
    result: list[RenderBorderTerminal] = []
    consumed: set[str] = set()
    kinds_present: set[str] = set()

    # Loop border-terminal KINDS ("i"/"N"/"cond") the developer hid via
    # LabVIEW's "Visible Items" — the glyph is still emitted (scene stays
    # complete; a future "show hidden" toggle can reveal it) but tagged
    # ``hidden`` so draw.py skips it by default. Only loops carry this.
    hidden_kinds: frozenset[str] = (
        node.hidden_border_terminals if isinstance(node, LoopNode) else frozenset()
    )

    # Per-frame inner tunnel terminals, grouped by their outer tunnel — used to
    # detect "Use Default If Unwired" output tunnels (an output tunnel left
    # unwired in some frame). A valid VI must have the option enabled for such a
    # tunnel, so unwired-in-a-frame is a sound, data-only signal.
    inner_by_outer: dict[str, list[TunnelTerminal]] = {}
    term_by_id = {t.id: t for t in node.terminals}
    for t in node.terminals:
        if isinstance(t, TunnelTerminal) and t.boundary == "inner" and t.paired_id:
            inner_by_outer.setdefault(t.paired_id, []).append(t)

    # 1. Border terminals the graph models as real Terminals (N/lMax, shift
    # registers, auto-index tunnels, case selector).
    for t in node.terminals:
        if not (isinstance(t, TunnelTerminal) and t.boundary == "outer"):
            continue
        raw = _strip_prefix(t.id, vi_name)
        rect = layout.node_bounds.get(raw)
        if rect is None:
            continue
        glyph_kind = _TUNNEL_GLYPH_KIND.get(t.tunnel_type)
        if (
            glyph_kind is None
            and isinstance(node, CaseStructureNode)
            and t.id == node.selector_terminal
        ):
            glyph_kind = "selector"
        if t.tunnel_type == "lpTun":
            # Glyph from the loop tunnel's own aggregation MODE — the single
            # source of truth is the parsed ``TunnelMode`` on the terminal, NOT
            # a parallel geometry flag (which lumped concatenating in with
            # indexing and mislabelled passthrough inputs as auto-index):
            #   INDEXING     -> [ ] auto-index brackets (array in / accumulate
            #                   out; input OR output — LabVIEW calls both this)
            #   CONCATENATING-> the side-by-side concatenate glyph (output-only)
            #   LAST_VALUE /
            #   PASSTHROUGH  -> a plain filled block in the wire type color
            if t.mode == TunnelMode.INDEXING:
                glyph_kind = "autoindex"
            elif t.mode == TunnelMode.CONCATENATING and t.direction == "output":
                glyph_kind = "concatenate"
            else:
                glyph_kind = "tunnel"
        if glyph_kind is None:
            # A plain data tunnel (case/sequence border passthrough): LabVIEW
            # draws it as a solid block in the WIRE TYPE COLOR, never a flat
            # gray/white box. Anything else the graph models on the border is
            # already a real, wireable dataflow terminal, so default to tunnel.
            glyph_kind = "tunnel"
        # Tunnels, shift registers, and the selector carry the WIRE TYPE COLOR
        # in LabVIEW (orange DBL, blue I32, mustard error, ...) — not gray/white.
        color = (
            wire_style(t.lv_type).color
            if glyph_kind
            in (
                "autoindex",
                "concatenate",
                "tunnel",
                "sr_down",
                "sr_up",
                "selector",
                "feedback_init",
            )
            else None
        )
        # OUTPUT data tunnel: the frame VALUES whose per-frame inner terminal is
        # not a wire destination → unwired in that frame → hollow there only.
        unwired_frames: frozenset[str] = frozenset()
        if glyph_kind == "tunnel" and t.direction == "output":
            unwired_frames = frozenset(
                _frame_address(node, inner)
                for inner in inner_by_outer.get(t.id, [])
                if inner.frame is not None and inner.id not in wired_dest
            )
        # Dynamic-event terminals draw ONLY when toggled on ("Show Dynamic
        # Event Terminals") — which is exactly when LabVIEW emits real bounds
        # for them; a hidden pair carries no/degenerate bounds, so skip it.
        # (Every eventStruct in the current corpus has them on with real
        # bounds, so this is a defensive no-op there; it is the correct
        # data-driven gate rather than decoding a version-confounded objFlags
        # bit — a toggled-off terminal simply has nothing to draw.)
        if glyph_kind == "eventDyn":
            gx1, gy1, gx2, gy2 = rect
            if gx2 - gx1 <= 0 or gy2 - gy1 <= 0:
                continue
        result.append(
            RenderBorderTerminal(
                terminal=t,
                bounds=rect,
                glyph_kind=glyph_kind,
                color=color,
                unwired_frames=unwired_frames,
                hidden=glyph_kind in hidden_kinds,
            )
        )
        consumed.add(raw)
        if glyph_kind:
            kinds_present.add(glyph_kind)
        # A Conditional tunnel's condition terminal: a plain Boolean input on
        # the loop (not itself a tunnel), drawn at its own saved bounds --
        # just inside the border, under its tunnel.
        condition = term_by_id.get(t.condition_terminal or "")
        condition_rect = (
            layout.node_bounds.get(_strip_prefix(condition.id, vi_name))
            if condition is not None
            else None
        )
        if condition is not None and condition_rect is not None:
            result.append(
                RenderBorderTerminal(
                    terminal=condition,
                    bounds=condition_rect,
                    glyph_kind="tunnel_condition",
                    color=wire_style(condition.lv_type).color,
                )
            )

    raw_struct_uid = _strip_prefix(node.id, vi_name)
    border_uids = layout.structure_border_uids.get(raw_struct_uid, [])

    # 2. Border glyphs GUARANTEED by the structure kind (i/cond, and N as a
    # defensive fallback) but not modeled as graph Terminals — position
    # only from heap geometry, matched by the DCO's fixed glyph kind.
    if isinstance(node, LoopNode):
        for kind in _LOOP_GUARANTEED_KINDS[node.loop_type]:
            if kind in kinds_present:
                continue  # already rendered via a real graph Terminal (N)
            match = next(
                (
                    u
                    for u in border_uids
                    if u not in consumed and layout.border_terminal_kind.get(u) == kind
                ),
                None,
            )
            if match is None:
                logger.debug(
                    "no heap geometry for guaranteed %r border terminal on %s (%s)",
                    kind,
                    node.id,
                    node.loop_type,
                )
                continue
            result.append(
                RenderBorderTerminal(
                    terminal=None,
                    bounds=layout.border_terminals[match],
                    glyph_kind=kind,
                    hidden=kind in hidden_kinds,
                    cond_continue=(
                        kind == "cond"
                        and getattr(node, "stop_condition_inverted", False)
                    ),
                )
            )
            consumed.add(match)
            kinds_present.add(kind)

    # 3. Any leftover border DCO (e.g. a case selector the graph didn't tag,
    # or a kind this structure's type doesn't guarantee) — geometry-only,
    # drawn as an undecorated box rather than a guessed glyph.
    for uid in border_uids:
        if uid in consumed:
            continue
        rect = layout.border_terminals.get(uid)
        if rect is not None:
            result.append(
                RenderBorderTerminal(
                    terminal=None,
                    bounds=rect,
                    glyph_kind=layout.border_terminal_kind.get(uid),
                )
            )
            consumed.add(uid)
    return result


def _wire_carrier_type(
    src_type: LVType | None,
    dest_types: list[LVType | None],
) -> LVType | None:
    """The type a wire visually carries, reconciled from BOTH endpoints.

    An auto-indexing For-Loop tunnel's inner terminal is typed as the ARRAY it
    indexes, but it emits ONE ELEMENT per iteration. So a wire from an array
    source into a scalar (non-array) destination — i.e. the array's element
    type — carries the element (a THIN wire), not the array. Everywhere else
    the source type already is the carried type.
    """
    if (
        src_type is not None
        and src_type.kind == LVTypeKind.ARRAY
        and src_type.element_type is not None
    ):
        if any(dt is not None and dt.kind != LVTypeKind.ARRAY for dt in dest_types):
            return src_type.element_type
    return src_type


_STUB = 9.0  # length a wire exits/enters a terminal along its edge normal


def _exit_side(
    direction: str | None,
    center: Point,
    bounds: Rect | None,
    border: bool = False,
    toward: Point | None = None,
) -> Point:
    """Unit normal a wire leaves/enters a terminal on.

    LabVIEW dataflow runs left→right: a node's OUTPUT exits to the RIGHT and an
    INPUT is entered from the LEFT — regardless of where the tiny clickable
    termBounds actually sits (a primitive's output termBounds is near the node
    centre, not its visual apex, so a nearest-edge guess picks the wrong side).
    Only fall back to nearest-edge for terminals with no clear direction.

    ``border=True`` is for a STRUCTURE BORDER terminal (tunnel / shift
    register) — those don't follow left→right dataflow direction at all,
    they sit ON one edge of their OWNING STRUCTURE (``bounds`` must be the
    structure's own bounds) and exit perpendicular to it: top/bottom edge →
    vertical normal, left/right edge → horizontal normal.

    A border terminal has an INNER face (toward the structure interior) and
    an OUTER face (away from it) on that same edge. When ``toward`` (the
    wire's OTHER endpoint) is given, the normal is chosen by which face the
    other endpoint is on: an endpoint INSIDE the structure attaches on the
    INNER face (normal points inward, wire stays in the frame); an endpoint
    OUTSIDE attaches on the OUTER face. Without ``toward`` the plain
    nearest-edge (outward) normal is returned.
    """
    if not border:
        if direction == "output":
            return (1.0, 0.0)
        if direction == "input":
            return (-1.0, 0.0)
    if bounds is None:
        return (1.0, 0.0)
    x1, y1, x2, y2 = bounds
    cx, cy = center
    d = {
        (1.0, 0.0): x2 - cx,
        (-1.0, 0.0): cx - x1,
        (0.0, 1.0): y2 - cy,
        (0.0, -1.0): cy - y1,
    }
    outward = min(d, key=lambda k: d[k])
    if border and toward is not None:
        inside = x1 <= toward[0] <= x2 and y1 <= toward[1] <= y2
        if inside:
            return (-outward[0], -outward[1])  # inner face: point into the frame
        return outward  # outer face
    return outward


def _stub(
    center: Point,
    bounds: Rect | None,
    direction: str | None,
    border: bool = False,
    obstacles: list[Rect] | None = None,
    owner: Rect | None = None,
    toward: Point | None = None,
) -> Point:
    """The point a wire's own exit/entry stub starts/ends at, ``_STUB`` px
    out from ``center`` along its edge normal.

    ``toward`` (the wire's OTHER endpoint) selects a border terminal's
    inner-vs-outer face — see ``_exit_side``.

    When ``obstacles`` is given (the router's own obstacle list), the stub
    length backs off (9, 7, 5, 3, 1, 0 px) if the full-length stub would
    land inside a DIFFERENT node's box — two sibling nodes occasionally sit
    close enough (even overlapping, e.g. an array/cluster shell drawn
    tightly around its element constants) that a full-length stub pokes
    into the neighbor, making that endpoint geometrically unreachable
    without crossing it. Backing off keeps the stub (and so the routed
    wire) outside every node but its own; at 0px it's just the terminal
    center, always valid.
    """
    sx, sy = _exit_side(direction, center, bounds, border, toward)
    if obstacles is None:
        return (center[0] + sx * _STUB, center[1] + sy * _STUB)
    for length in (_STUB, 7.0, 5.0, 3.0, 1.0, 0.0):
        pt = (center[0] + sx * length, center[1] + sy * length)
        if not _point_in_other_obstacle(pt, obstacles, owner):
            return pt
    return center


def _point_in_other_obstacle(
    pt: Point,
    obstacles: list[Rect],
    owner: Rect | None,
) -> bool:
    x, y = pt
    for obstacle in obstacles:
        if obstacle == owner:
            continue
        bx1, by1, bx2, by2 = obstacle
        if bx1 + 1 < x < bx2 - 1 and by1 + 1 < y < by2 - 1:
            return True
    return False


def _wire_edge_point(
    center: Point,
    bounds: Rect | None,
    direction: str | None,
    border: bool = False,
) -> Point:
    """The point on a terminal's bounds where its wire attaches — the edge in
    the wire direction (the router's ``_exit_side`` normal), not a hardcoded
    side. A coercion dot sits here: on the primitive's border where the wire
    crosses in, for a terminal of any orientation."""
    if bounds is None:
        return center
    nx, ny = _exit_side(direction, center, bounds, border)
    x1, y1, x2, y2 = bounds
    cx, cy = center
    if nx < 0:
        return (x1, cy)
    if nx > 0:
        return (x2, cy)
    if ny < 0:
        return (cx, y1)
    return (cx, y2)


def _entry_edge_point(center: Point, bounds: Rect | None, toward: Point) -> Point:
    """The point on a terminal's ``bounds`` on the side the wire ACTUALLY enters
    — the edge of the rect crossed by the ray from ``center`` toward the wire's
    entry stub (``toward``). Used to seat a coercion dot on a big border-terminal
    glyph (a For-Loop's N/i) at the wire, not in the middle where it obscures the
    label. Falls back to ``center`` when the terminal has no known box."""
    if bounds is None:
        return center
    cx, cy = center
    tx, ty = toward
    x1, y1, x2, y2 = bounds
    dx, dy = tx - cx, ty - cy
    if abs(dx) >= abs(dy):
        return (x1 if dx <= 0 else x2, cy)
    return (cx, y1 if dy <= 0 else y2)


def _wire_role(term: Terminal | None, fallback: str) -> str | None:
    """The terminal's role for wire-stub purposes: "output" (exits right) or
    "input" (enters from the left).

    ``Terminal.direction`` is CONNECTOR-PANE direction (from the VI's own
    signature), which is inverted from how the terminal behaves as a wire
    endpoint on THIS VI's own diagram: a control (``direction="input"`` — data
    flows into the VI through it) is drawn on the block diagram as a box that
    a wire leaves, i.e. it acts as an "output" stub; an indicator
    (``direction="output"``) is a box a wire arrives at, i.e. an "input"
    stub. Only ``FPTerminal`` (the VI's own boundary terminals drawn on its
    own diagram) needs this inversion — ordinary node terminals (primitives,
    SubVI calls, structure borders) already use "input"/"output" as their
    visual wire role.
    """
    if term is None:
        return fallback
    if isinstance(term, FPTerminal):
        return "input" if term.is_indicator else "output"
    return term.direction


def _term_owner_bounds(
    graph: InMemoryVIGraph,
    vi_name: str,
    layout: Layout,
) -> dict[str, Rect]:
    """raw terminal uid -> its owning node's bounds (for exit-side lookup)."""
    owner: dict[str, Rect] = {}
    for node in graph.iter_nodes(vi_name):
        nb = layout.node_bounds.get(_strip_prefix(node.id, vi_name))
        if nb is None:
            continue
        for t in node.terminals:
            owner[_strip_prefix(t.id, vi_name)] = nb
    vinode = graph.get_graph_node(vi_name)
    if vinode is not None:  # FP terminals own their own box
        for t in vinode.terminals:
            raw = _strip_prefix(t.id, vi_name)
            b = layout.node_bounds.get(raw)
            if b is not None:
                owner[raw] = b
    return owner


def _wire_path(
    w: Wire,
    graph: InMemoryVIGraph,
    by_id: dict[str, AnyGraphNode],
    vi_name: str,
) -> FramePath:
    """The frame path a wire belongs to, from its endpoints' nodes.

    A wire touching a case structure's or stacked sequence's INNER tunnel
    terminal belongs to that tunnel's owning frame (the tunnel's node IS the
    structure itself, per construction.py — its own ``_frame_path`` gives
    the structure's ANCESTOR path, to which we append this tunnel's own
    frame segment). A wire touching an FP terminal (a front-panel control's
    on-diagram glyph, e.g. an Event Structure's registered event-source
    control) uses THAT terminal's own structural frame path — its "node" is
    the whole VI (``by_id`` only holds structural operation/structure nodes,
    never the VI itself), so it can't go through the ordinary node lookup
    below at all. A wire touching an ordinary node belongs to that node's
    frame path. The most-specific (longest/deepest) endpoint wins — wires
    never span two sibling frames, they route through the border tunnel, so
    the shallower endpoint (the tunnel/structure itself) is always a prefix
    of the other.
    """
    cands: list[FramePath] = []
    for end in (w.source, w.dest):
        term = graph.get_terminal(end.terminal_id)
        if isinstance(term, FPTerminal):
            struct_path = _fp_terminal_frame_path(term, by_id, vi_name)
            if struct_path is not None:
                cands.append(struct_path)
                continue
        node = by_id.get(end.node_id)
        if node is None:
            continue
        if (
            isinstance(term, TunnelTerminal)
            and term.boundary == "inner"
            and term.frame is not None
        ):
            base = _frame_path(node, by_id, vi_name)
            token = _frame_address(node, term)
            cands.append(base + ((_strip_prefix(node.id, vi_name), token),))
        else:
            cands.append(_frame_path(node, by_id, vi_name))
    return max(cands, key=len) if cands else ()


def _endpoint_containers(
    end: WireEnd,
    graph: InMemoryVIGraph,
    by_id: dict[str, AnyGraphNode],
    vi_name: str,
    fp_containment: dict[str, list[str]] | None = None,
) -> list[str]:
    """Raw uids of the structures whose frame this endpoint lives IN, ordered
    innermost (leaf) → outermost (root).

    An endpoint lives in a structure's frame when:
    * its node is nested inside (the structure is an ANCESTOR via the parent
      chain — interior nodes and arbitrary nesting), or
    * it is one of the structure's own INNER tunnel/shift-register/selector
      terminals (``boundary == "inner"`` — the inner face is on the frame
      side). Inner and outer tunnels often share the same center point, so
      inner-vs-outer is read from the graph terminal, never from geometry.
    * it is an FP TERMINAL's on-diagram glyph referenced from inside a
      frame — an ``FPTerminal`` isn't itself a graph node (see
      ``_fp_terminal_frame_path``'s docstring), so ``by_id.get(end.node_id)``
      below finds nothing for it and would wrongly report "no containment"
      (the #53/#72 bug: a wire touching an FP terminal escaped its frame's
      confinement entirely — its coercion dot, and the wire itself, drew
      unconditionally at the ROOT instead of inside the frame's toggle/clip
      group). Resolved via the SAME structural walk ``_wire_path`` already
      uses for this exact terminal kind, just reordered to this function's
      innermost->outermost contract (``_fp_terminal_frame_path`` returns
      root->leaf).

    ``fp_containment`` is a wire-connectivity CONTAINMENT inference (see
    ``build_scene``), used only when ``_fp_terminal_frame_path`` returns
    ``None`` (a terminal never placed via an sRN — e.g. a plain VI-level
    indicator wired to from inside a structure, never "placed on" the
    diagram at all). It is DELIBERATELY not the same thing as ``fp_frame``
    (the SELECTABLE-frame visibility inference used for the terminal's own
    glyph placement): that one only walks INTERACTIVE structures (case/
    event/disable/stacked-sequence), since a non-interactive structure (a
    loop, a plain flat sequence) has no "which frame is active" question to
    answer — but it DOES still occlude paint order, so general CONTAINMENT
    (every ancestor structure, interactive or not — the same
    ``_containment_of`` a normal node endpoint already gets) is the correct
    signal here, not frame-visibility. Verified: FPGA_v1.vi's "GPS status"
    indicator is wired to from a node inside a flat-sequence inside a while
    loop; the existing ``fp_frame`` heuristic finds nothing for it (neither
    structure is "interactive"), while ``fp_containment`` correctly inherits
    the wire's source's own containment (the flat-sequence, then the loop)."""
    term = graph.get_terminal(end.terminal_id)
    if isinstance(term, FPTerminal):
        # ``_fp_terminal_frame_path`` answers a DIFFERENT question --  "which
        # SELECTABLE frame is this glyph visible in" (for show/hide toggling)
        # -- it climbs through EVERY ancestor but only ever RECORDS an
        # interactive one (case/disable/event/stacked-sequence), so when the
        # terminal's own IMMEDIATE parent isn't interactive (a loop, or an
        # UNSTACKED flat sequence whose frames all show at once), that
        # parent is SKIPPED from its result even if FURTHER ancestors above
        # it are interactive and still get recorded -- a non-empty result is
        # therefore NOT proof the immediate parent is already included
        # (verified bug: FPGA_v1.vi's "FPGA TimeStamp(ns)" indicator is
        # parented to an unstacked flat sequence, 1185, nested inside two
        # further case structures -- ``_fp_terminal_frame_path`` returns
        # those two outer cases but never 1185 itself, so the wire feeding
        # this indicator shared nothing with its source's own containment,
        # which DOES start with 1185, and got occluded). So: always start
        # from the terminal's own real immediate parent (whatever its type),
        # then add any further INTERACTIVE ancestors ``_fp_terminal_frame_path``
        # finds, for completeness -- this subsumes both the GPS-status case
        # (parent non-interactive, no further interactive ancestors either)
        # and GTR's "Slide" terminal (parent itself interactive, already the
        # sole entry either way).
        containers: list[str] = []
        if term.parent is not None:
            parent = by_id.get(term.parent)
            if isinstance(parent, StructureNode):
                containers.append(_strip_prefix(parent.id, vi_name))
        struct_path = _fp_terminal_frame_path(term, by_id, vi_name)
        if struct_path:
            containers.extend(
                uid for uid, _ in reversed(struct_path) if uid not in containers
            )
        if not containers and fp_containment is not None:
            return fp_containment.get(end.terminal_id, [])
        return containers
    node = by_id.get(end.node_id)
    if node is None:
        return []
    out: list[str] = []
    if (
        isinstance(term, TunnelTerminal)
        and term.boundary == "inner"
        and isinstance(node, StructureNode)
    ):
        out.append(_strip_prefix(node.id, vi_name))  # inner face -> inside this frame
    cur = by_id.get(node.parent) if node.parent else None
    while cur is not None:
        if isinstance(cur, StructureNode):
            out.append(_strip_prefix(cur.id, vi_name))
        cur = by_id.get(cur.parent) if cur.parent else None
    return out


def _wire_exempt_structures(
    w: Wire,
    graph: InMemoryVIGraph,
    by_id: dict[str, AnyGraphNode],
    vi_name: str,
    fp_containment: dict[str, list[str]] | None = None,
) -> frozenset[str]:
    """Raw uids of the structures a wire may legitimately overlap (NOT treated
    as obstacles for it) — every structure EITHER endpoint lives inside (the
    CONTAINS relationship; see ``_endpoint_containers``).

    A structure the wire merely CONNECTS TO on its OUTER face is NOT exempt:
    its interior stays a solid obstacle, so an EXTERNAL wire approaches the
    tunnel from outside and stops at the border (Correction 2 attaches such a
    wire on the OUTER face, reachable by hugging the exterior) instead of
    cutting across the whole box.
    """
    return frozenset(
        _endpoint_containers(w.source, graph, by_id, vi_name, fp_containment)
    ) | frozenset(
        _endpoint_containers(w.dest, graph, by_id, vi_name, fp_containment)
    )


def _innermost_common_container(
    w: Wire,
    graph: InMemoryVIGraph,
    by_id: dict[str, AnyGraphNode],
    vi_name: str,
    fp_containment: dict[str, list[str]] | None = None,
) -> str | None:
    """Raw uid of the INNERMOST structure that contains BOTH endpoints, or
    None if the wire is not fully contained (e.g. external -> outer tunnel).

    A fully-contained wire must be CONFINED to this structure's interior so
    the router can't path out of the frame and back to dodge an interior
    obstacle. ``_endpoint_containers`` is ordered leaf→root, so the first
    container common to both endpoints is the deepest (nesting handled).
    """
    src = _containment_of(w.source, graph, by_id, vi_name, fp_containment)
    dst = set(_containment_of(w.dest, graph, by_id, vi_name, fp_containment))
    for uid in src:
        if uid in dst:
            return uid
    return None


def _containment_of(
    end: WireEnd,
    graph: InMemoryVIGraph,
    by_id: dict[str, AnyGraphNode],
    vi_name: str,
    fp_containment: dict[str, list[str]] | None = None,
) -> list[str]:
    """Structures this endpoint lives inside, innermost→outermost — the general
    containment rule for a WIRE endpoint: its node's ancestor structures PLUS,
    when the endpoint sits ON a structure's own border (a loop's ``i``/``cond``,
    a shift-register, a selector, a tunnel's inner face), that structure itself
    as the innermost.

    A tunnel's OUTER face lives in the diagram AROUND its structure, so it gets
    only that structure's ancestors, exactly what ``_endpoint_containers``
    returns. Otherwise a wire from a VI's own terminal to an outer face would
    file the terminal under the structure: a structure draws only the nets of
    its shown frame, and such a net has no frame, so it would never be drawn."""
    containers = _endpoint_containers(end, graph, by_id, vi_name, fp_containment)
    term = graph.get_terminal(end.terminal_id)
    if isinstance(term, TunnelTerminal) and term.boundary == "outer":
        return containers
    node = by_id.get(end.node_id)
    if isinstance(node, StructureNode):
        own = _strip_prefix(node.id, vi_name)
        if own not in containers:
            containers = [own, *containers]  # the endpoint's own structure is innermost
    return containers


def _build_wire_nets(
    graph: InMemoryVIGraph,
    vi_name: str,
    layout: Layout,
    render_nodes: list[RenderNode],
    render_structures: list[RenderStructure],
    scene_bounds: Rect,
    by_id: dict[str, AnyGraphNode],
    fp_containment: dict[str, list[str]] | None = None,
) -> list[RenderWireNet]:
    # Exclude ONLY the true internal pass-throughs: a tunnel/shift-register's
    # own outer<->inner pairing (paired_id). Do NOT exclude every same-structure
    # wire — real border-to-border dataflow (e.g. the loop count N feeding a
    # pass-through tunnel to a downstream node) lives between two distinct border
    # terminals of one structure and MUST stay visible.
    paired: set[frozenset[str]] = set()
    for node in graph.iter_nodes(vi_name):
        for t in node.terminals:
            pid = getattr(t, "paired_id", None)
            if pid:
                paired.add(frozenset((t.id, pid)))

    wires = [
        w
        for w in graph.get_wires(vi_name, include_internal=True)
        if frozenset((w.source.terminal_id, w.dest.terminal_id)) not in paired
    ]

    # Group by (source terminal, frame path) — a fan-out net whose branches
    # land in different case/stacked-sequence frames splits into one
    # RenderWireNet per frame
    # (junctions recomputed per group below), so hidden-frame branches don't
    # leak into the base/other-frame net.
    by_group: dict[tuple[str, FramePath], list[Wire]] = {}
    order: list[tuple[str, FramePath]] = []
    for w in wires:
        path = _wire_path(w, graph, by_id, vi_name)
        key = (w.source.terminal_id, path)
        if key not in by_group:
            by_group[key] = []
            order.append(key)
        by_group[key].append(w)

    all_points = list(layout.terminal_centers.values())
    owner = _term_owner_bounds(graph, vi_name, layout)

    # Body bounds of every structure, keyed by raw uid — the CONFINEMENT rect
    # for a wire fully contained by it (its interior; the selector banner is
    # above the body and stays outside, so a contained wire can't stray into
    # its own container's banner either).
    struct_body_by_uid = {rs.raw_uid: rs.bounds for rs in render_structures}

    # Obstacles are NODES *and* STRUCTURE footprints (each structure's true heap
    # bounds — the selector sits INSIDE those bounds, so there is no separate
    # banner rect) — a wire must not run over or under a For/While Loop, Case, or
    # Sequence box it has nothing to do with, exactly as it must not cross a node.
    # Routers are built per (frame path, exempt-structure set, confinement rect):
    #   * frame path — a node/structure only in a mutually-exclusive
    #     case/stacked-sequence frame is never on screen at the same time as a
    #     wire outside that frame, so it can't obstruct it even where their
    #     heap boxes overlap (frames reuse screen space). See _frame_compatible.
    #   * exempt structures — CONTAINS-ONLY: a structure is dropped from the
    #     obstacle set only when the wire LIVES INSIDE it (an endpoint node is
    #     nested in it, or the endpoint is its own inner tunnel terminal). A
    #     structure the wire merely connects to on its OUTER face is NOT exempt;
    #     its interior stays a hard obstacle. See _wire_exempt_structures.
    #   * confinement — a fully-contained wire's router is bounded to its
    #     innermost container's interior, so A* can't leave the frame to
    #     detour (see _innermost_common_container).
    # Each key takes few distinct values per VI, so the cache keeps routing
    # cheap despite the per-wire exemption/confinement.
    node_bounds_by_path: dict[FramePath, list[Rect]] = {}
    structs_by_path: dict[FramePath, list[tuple[str, Rect]]] = {}
    routers: dict[
        tuple[FramePath, frozenset[str], Rect | None],
        tuple[WireRouter, list[Rect]],
    ] = {}

    def _router_for(
        path: FramePath,
        exempt: frozenset[str],
        confine: Rect | None,
    ) -> tuple[WireRouter, list[Rect]]:
        cached = routers.get((path, exempt, confine))
        if cached is not None:
            return cached
        if path not in node_bounds_by_path:
            node_bounds_by_path[path] = [
                rn.bounds
                for rn in render_nodes
                if _frame_compatible(rn.frame_path, path)
            ]
            structs_by_path[path] = [
                (rs.raw_uid, rs.bounds)
                for rs in render_structures
                if _frame_compatible(rs.frame_path, path)
            ]
        obstacles = node_bounds_by_path[path] + [
            b for uid, b in structs_by_path[path] if uid not in exempt
        ]
        entry = (WireRouter(obstacles, confine or scene_bounds), obstacles)
        routers[(path, exempt, confine)] = entry
        return entry

    nets: list[RenderWireNet] = []
    # (net index in `nets`, branch index) -> the obstacle/owner/confinement
    # context that branch was routed against, so the lane pass can reject any
    # offset that would violate the router's own obstacle/containment rules.
    branch_ctx: dict[tuple[int, int], BranchCtx] = {}
    for key in order:
        src_key, path = key
        group = by_group[key]
        raw_src = _strip_prefix(src_key, vi_name)
        src_center = layout.terminal_centers.get(raw_src)
        if src_center is None:
            logger.debug(
                "no geometry for source terminal %s; dropping wire(s)",
                src_key,
            )
            continue

        source_term = graph.get_terminal(src_key)
        src_num = numeric_repr(source_term.lv_type if source_term else None)
        src_owner = owner.get(raw_src)
        # A structure border terminal (tunnel/shift-register) exits
        # perpendicular to whichever edge of its OWNING STRUCTURE it sits
        # on — NOT forced left->right like an ordinary node terminal.
        src_border = isinstance(source_term, TunnelTerminal)
        # An output exits RIGHT (dataflow is left->right), not toward whatever
        # edge its tiny termBounds happens to sit near.
        src_dir = _wire_role(source_term, "output")

        branches: list[list[Point]] = []
        sinks: list[str] = []
        coercion_dots: list[Point] = []
        dest_types: list[LVType | None] = []
        for w in group:
            raw_dst = _strip_prefix(w.dest.terminal_id, vi_name)
            dst_center = layout.terminal_centers.get(raw_dst)
            if dst_center is None:
                logger.debug(
                    "no geometry for dest terminal %s; dropping wire",
                    w.dest.terminal_id,
                )
                continue
            exempt = _wire_exempt_structures(w, graph, by_id, vi_name, fp_containment)
            confine_uid = _innermost_common_container(
                w, graph, by_id, vi_name, fp_containment
            )
            confine = struct_body_by_uid.get(confine_uid) if confine_uid else None
            router, obstacles = _router_for(path, exempt, confine)
            dest_term = graph.get_terminal(w.dest.terminal_id)
            dest_types.append(dest_term.lv_type if dest_term else None)
            dst_owner = owner.get(raw_dst)
            dst_border = isinstance(dest_term, TunnelTerminal)
            dst_dir = _wire_role(dest_term, "input")
            # A border terminal's stub direction picks the INNER vs OUTER face
            # by which side of the structure the OTHER endpoint sits on
            # (toward=). A plain node's stub is direction-based; toward is
            # ignored, so src_out is identical across branches there.
            src_out = _stub(
                src_center,
                src_owner,
                src_dir,
                src_border,
                obstacles,
                src_owner,
                toward=dst_center,
            )
            # enter from the left, unless it's a border terminal (perpendicular
            # to its structure's edge, inner/outer face toward the source)
            dst_in = _stub(
                dst_center,
                dst_owner,
                dst_dir,
                dst_border,
                obstacles,
                dst_owner,
                toward=src_center,
            )
            # The router's endpoint-owner exemption lets a wire pass through
            # exactly its own node's box near that endpoint. A TUNNEL/border
            # endpoint's "owner" is the whole STRUCTURE — but its contact
            # point sits ON the border (outside the interior test) and, for an
            # external wire, the interior must stay blocked, so we must NOT
            # hand the router a structure-sized exemption. Pass None for
            # border endpoints (an internal wire's structure is already
            # exempt via _wire_exempt_structures, so it isn't an obstacle
            # anyway); plain node endpoints keep their own-box exemption.
            src_route_owner = None if src_border else src_owner
            dst_route_owner = None if dst_border else dst_owner
            # FAITHFUL_WIRE_TABLE: when a signal's compressedWireTable heap blob
            # decoded (in layout, by exact known endpoints), draw LabVIEW's OWN
            # full wire polyline VERBATIM — its own source/sink anchors and bends,
            # the wire's actual block-diagram geometry. NO terminal-center
            # override, NO stub, NO auto-router: the decode IS the wire, and the
            # lane pass skips it too (BranchCtx.faithful). The auto-router runs
            # ONLY when the decode fails (the rare fallback), splicing its bends
            # between the terminal centers. The lookup is keyed by the DEST
            # terminal uid — graph and heap agree on it exactly, a pure identity
            # lookup. src_out/dst_in are still computed above regardless — the
            # coercion-dot placement below (_entry_edge_point) needs dst_in even
            # in the faithful case.
            faithful = None
            if FAITHFUL_WIRE_TABLE:
                full = layout.wire_by_uid.get(raw_dst)
                if full is not None:
                    faithful = list(full)
            if faithful is not None:
                # Verbatim decoded geometry (already source..sink); just drop
                # exactly-collinear vertices, never re-anchor to a terminal.
                # LabVIEW draws no diagonal wires: a no-bend faithful wire whose
                # terminal centers our geometry left slightly misaligned must
                # still render straight (issue #68). termHotPoint fixes the big
                # offsets at the source; this enforces the invariant on any
                # residual so ZERO wires are diagonal.
                branch = _compress(straighten_faithful(faithful))
            else:
                mid = router.route(
                    src_out,
                    dst_in,
                    all_points,
                    src_route_owner,
                    dst_route_owner,
                )
                # Auto-route fallback: splice the router's bends between the
                # terminal centers (drop stub-collinear kinks LabVIEW wouldn't
                # draw).
                branch = _compress([src_center, *mid, dst_center])
            branches.append(branch)
            sinks.append(raw_dst)
            # Same obstacle/owner/confinement this branch was routed against,
            # keyed for the lane pass. net_index = len(nets) (this net is
            # appended after the group loop, so it will occupy that slot).
            branch_ctx[(len(nets), len(branches) - 1)] = BranchCtx(
                obstacles=tuple(obstacles),
                owners=tuple(o for o in (src_owner, dst_owner) if o is not None),
                confine=confine,
                src_border=src_border,
                dst_border=dst_border,
                # LabVIEW's own decoded geometry -> bypass the auto-route lane
                # pass entirely (see BranchCtx.faithful / apply_lane_pass).
                faithful=faithful is not None,
            )

            # Coercion dot ONLY on a numeric-representation change (I32->DBL),
            # never a structural one (array->element at an auto-index tunnel).
            # It sits on the destination terminal's BORDER where the wire enters
            # — not the terminal's center, which for a big border glyph (a
            # For-Loop's N, i, tunnels) would land in the middle and obscure it.
            dst_num = numeric_repr(dest_term.lv_type if dest_term else None)
            if src_num is not None and dst_num is not None and src_num != dst_num:
                # The terminal's own box (its heap termBounds) is kept in
                # node_bounds keyed by terminal uid — covers a For-Loop's N, a
                # tunnel, a subVI input, etc.; seat the dot on the entry edge.
                dst_bounds = layout.node_bounds.get(raw_dst)
                coercion_dots.append(_entry_edge_point(dst_center, dst_bounds, dst_in))

        if not branches:
            continue

        carrier = _wire_carrier_type(
            source_term.lv_type if source_term else None,
            dest_types,
        )
        style = wire_style(carrier)
        # Junction dots are populated below by the lane-assignment pass,
        # from the REBUILT geometry (a real shared trunk run), not guessed
        # here at the source stub.
        nets.append(
            RenderWireNet(
                source=group[0],
                style=style,
                branches=branches,
                sinks=sinks,
                coercion_dots=coercion_dots,
                frame_path=path,
                container_uid=_innermost_common_container(
                    group[0], graph, by_id, vi_name, fp_containment
                ),
            )
        )

    # Post-routing interval-coloring lane-assignment pass (see lane_pass.py):
    # nudges only the segments that genuinely conflict with a DIFFERENT
    # net's segment on the same track into separate lanes; same-net branches
    # keep sharing a lane (and get a junction dot where they diverge).
    # Routing itself (above) is unchanged -- this only repositions the
    # already-routed polylines.
    return apply_lane_pass(nets, branch_ctx)


_NUMERIC_RANK = {
    "NumInt8": 0,
    "NumUInt8": 1,
    "NumInt16": 2,
    "NumUInt16": 3,
    "NumInt32": 4,
    "NumUInt32": 5,
    "NumInt64": 6,
    "NumUInt64": 7,
    "NumFloat32": 8,
    "NumFloat64": 9,
    "NumFloatExt": 10,
    "NumComplex64": 11,
    "NumComplex128": 12,
    "NumComplexExt": 13,
}


def _arith_coercion_dots(render_nodes: list[RenderNode]) -> list[RenderCoercionDot]:
    """Coerced-input dots on arithmetic primitives, tagged with each dot's
    owning node's frame path (see ``RenderCoercionDot``).

    An arith primitive unifies its numeric inputs to the widest representation;
    LabVIEW marks each narrower input with a red coercion dot. Scoped to the
    numeric-unifying glyph families — ``ArithGlyph`` (Add/Subtract/Multiply/
    Divide/... and the six comparisons) and ``CompoundArithGlyph`` (Compound
    Arithmetic, which unifies its N inputs the same way) — where all numeric
    inputs genuinely coerce to one type. Deliberately NOT applied to boxed
    primitives whose inputs differ structurally rather than by coercion (e.g.
    Index Array's I32 index meeting a DBL array, or Scale By Power of 2's
    integer exponent), which would mis-flag a real narrower-but-required input.
    """
    dots: list[RenderCoercionDot] = []
    for rn in render_nodes:
        if not isinstance(rn.glyph, (ArithGlyph, CompoundArithGlyph)):
            continue
        ins = [t for t in rn.terminals if t.terminal.direction == "input"]
        ranks = [_NUMERIC_RANK.get(numeric_repr(t.terminal.lv_type) or "") for t in ins]
        present = [r for r in ranks if r is not None]
        if len(present) < 2 or len(set(present)) < 2:
            continue  # need >=2 numeric inputs of DIFFERING width
        top = max(present)
        for t, r in zip(ins, ranks):
            if r is not None and r < top:
                # The coercion dot sits on the primitive's BORDER where the wire
                # crosses in — the terminal's edge on its wire-entry side (same
                # _exit_side normal the router uses), not a hardcoded side.
                role = _wire_role(t.terminal, "input")
                point = _wire_edge_point(t.center, t.bounds, role)
                dots.append(RenderCoercionDot(point=point, frame_path=rn.frame_path))
    return dots


def _drawn_bounds(
    nodes: list[RenderNode],
    structures: list[RenderStructure],
    fp_terminals: list[RenderFPTerminal],
    wire_nets: list[RenderWireNet],
    decorations: list[RenderDecoration] = (),  # type: ignore[assignment]
    pad: float = 30.0,
) -> Rect | None:
    """Padded bbox over everything actually DRAWN — rendered node/structure/
    border-terminal/FP rects plus every routed wire point. The SVG viewBox.
    Excludes unrendered layout rects (see ``layout.scene_bounds``), so the view
    crops to real content. Returns None when nothing is drawn."""
    xs: list[float] = []
    ys: list[float] = []
    for rn in nodes:
        xs += [rn.bounds[0], rn.bounds[2]]
        ys += [rn.bounds[1], rn.bounds[3]]
    for rs in structures:
        for b in (rs.bounds, *(bt.bounds for bt in rs.border_terminals)):
            xs += [b[0], b[2]]
            ys += [b[1], b[3]]
    for fp in fp_terminals:
        xs += [fp.bounds[0], fp.bounds[2]]
        ys += [fp.bounds[1], fp.bounds[3]]
        # The name label sits OUTSIDE the terminal box (left of an input, right
        # of an output, …) at its saved position — include it so the tight
        # viewBox doesn't clip it.
        if fp.label_bounds is not None and fp.label_visible:
            xs += [fp.label_bounds[0], fp.label_bounds[2]]
            ys += [fp.label_bounds[1], fp.label_bounds[3]]
    for net in wire_nets:
        for branch in net.branches:
            for x, y in branch:
                xs.append(x)
                ys.append(y)
    for deco in decorations:
        xs += [deco.bounds[0], deco.bounds[2]]
        ys += [deco.bounds[1], deco.bounds[3]]
    if not xs:
        return None
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def _subvi_rel_path(
    node: VINode,
    graph: InMemoryVIGraph,
    rendered_vi_path: Path,
) -> str | None:
    """The RELATIVE (POSIX) path from the rendered (top-level) VI's own
    directory to a SubVI node's on-disk source — the click-navigation
    identity payload (task #76's ``data-lv-vi-rel``).

    Reuses ``resolve_subvi_source``'s resolution chain (the SAME lookup
    ``ExtractedIconResolver`` uses for icons) but only emits a path that
    stays PROJECT-local: a SubVI resolvable only through the user's own
    vi.lib/user.lib install (``project_local=False``) is a system location on
    THIS machine, not something a rendered/shared SVG should point at. A
    relpath that can't be computed (e.g. a different drive on Windows) is
    likewise non-portable. Both cases — and any other resolution error —
    return ``None`` rather than emit a wrong or misleading link; an inert
    node is fine, a wrong link is not.

    Both ends are resolved first, so a project opened through a symlinked
    folder links between the same real folders the SubVI lookup returns.
    """
    try:
        resolved = resolve_subvi_source(node, graph)
        if resolved is None or not resolved.project_local:
            return None
        rel = os.path.relpath(
            Path(resolved.path).resolve(), rendered_vi_path.parent.resolve()
        )
    except (OSError, ValueError):
        return None
    return Path(rel).as_posix()


def build_scene(graph: InMemoryVIGraph, vi_name: str) -> Scene | None:
    """Build a ``Scene`` for one VI by joining graph semantics to heap
    geometry. Returns None (fail-closed) if required geometry is missing —
    callers should fall back to a non-geometric rendering (e.g. Mermaid)."""
    src_path = graph.get_vi_source_path(vi_name)
    if src_path is None:
        logger.warning("render: no source path for VI %r", vi_name)
        return None

    # Prefer geometry decoded during the graph's own parse (load_vi layout=True)
    # — one read. Fall back to a standalone heap read only when the graph wasn't
    # loaded with geometry (keeps every caller working, byte-identically).
    layout = graph.get_layout(vi_name)
    if layout is None:
        layout = build_layout(src_path, graph.cache_roots)
    # Shrink oversized string-constant boxes to their wrapped-text height
    # (top-left anchored) BEFORE anything consumes geometry, so the drawn box,
    # the router obstacle, and the wire attach point all use the trimmed rect.
    trim_bounds, trim_centers = _trim_string_const_geom(graph, vi_name, layout)
    if trim_bounds:
        layout = replace(
            layout,
            node_bounds={**layout.node_bounds, **trim_bounds},
            terminal_centers={**layout.terminal_centers, **trim_centers},
        )
    all_nodes = graph.iter_nodes(vi_name)
    by_id: dict[str, AnyGraphNode] = {n.id: n for n in all_nodes}
    # A Formula Node's variables attach at the BOX BORDER (inputs left, outputs
    # right — matching draw._draw_formula_node's justified tunnel columns), not
    # at their interior heap center. Move the router/attach point there so each
    # wire visibly lands on its tunnel instead of routing INTO the box, where
    # the opaque box fill (painted over wires) would hide it.
    fbox_centers = _formula_border_centers(by_id, vi_name, layout)
    if fbox_centers:
        layout = replace(
            layout,
            terminal_centers={**layout.terminal_centers, **fbox_centers},
        )
    default_frame, frame_values, frame_labels, error_frame_no_error = _frame_info(
        all_nodes,
        vi_name,
        graph,
    )
    # Every terminal that RECEIVES a wire — an output tunnel's per-frame inner
    # terminal absent from this set is unwired in that frame ("Use Default If
    # Unwired"). include_internal so structure outer<->inner edges count.
    wired_dest = frozenset(
        w.dest.terminal_id for w in graph.get_wires(vi_name, include_internal=True)
    )
    glyph_ctx = GlyphContext(
        graph=graph,
        vi_name=vi_name,
        cluster_field_geom=layout.cluster_field_geom,
        array_element_cluster=layout.array_element_cluster,
        array_viewport=layout.array_viewport,
        array_scrollbar=layout.array_scrollbar,
        array_native_size=layout.array_native_size,
        array_index_hidden=layout.array_index_hidden,
        refnum_expanded=frozenset(layout.refnum_expanded),
        refnum_payload=layout.refnum_payload,
        timed_owners=timed_owners(all_nodes),
    )

    render_nodes: list[RenderNode] = []
    structures: list[RenderStructure] = []
    missing: list[str] = []

    for node in all_nodes:
        if _is_boundary_mux(node, graph):
            continue  # internal 1-in/1-out mux — not a visible diagram object
        raw_uid = _strip_prefix(node.id, vi_name)
        bounds = layout.node_bounds.get(raw_uid)
        fp_path = _frame_path(node, by_id, vi_name)
        if bounds is None:
            # Base/default-frame content stays fatal (fail-closed); a
            # non-default (currently-hidden) case/stacked-sequence frame's
            # missing geometry is best-effort — skip it rather than
            # declining the whole VI.
            if _is_default_visible(fp_path, default_frame):
                missing.append(node.id)
            else:
                logger.debug(
                    "hidden-frame element %s missing geometry; skipping",
                    node.id,
                )
            continue
        if isinstance(node, StructureNode):
            structures.append(
                RenderStructure(
                    node=node,
                    bounds=bounds,
                    border_terminals=_structure_borders(
                        node,
                        layout,
                        vi_name,
                        wired_dest,
                    ),
                    frame_path=fp_path,
                    raw_uid=raw_uid,
                    dividers=layout.sequence_dividers.get(raw_uid, []),
                )
            )
        else:
            glyph = resolve_glyph(node, glyph_ctx)
            terminals = _render_terminals(node, layout, vi_name, bounds)
            label_visible = raw_uid not in layout.hidden_labels
            # A constant's owned label (free text) draws at its own heap rect —
            # present only when BOTH the graph carries the text and the layout
            # carries its geometry (task #77).
            owned_label = None
            label_text = getattr(node, "label", None)
            label_rect = layout.label_bounds.get(raw_uid)
            if label_text and label_rect is not None:
                owned_label = RenderLabel(text=label_text, bounds=label_rect)
            subvi_rel = (
                _subvi_rel_path(node, graph, src_path)
                if isinstance(node, VINode)
                else None
            )
            owner = glyph_ctx.timed_owners.get(node.id)
            render_nodes.append(
                RenderNode(
                    node=node,
                    bounds=bounds,
                    glyph=glyph,
                    dom_id=_strip_prefix(node.id, vi_name),
                    terminals=terminals,
                    label_visible=label_visible,
                    frame_path=fp_path,
                    owned_label=owned_label,
                    subvi_rel=subvi_rel,
                    doc_url=node_doc_url(
                        graph,
                        node,
                        graph.catalog_path(node) if isinstance(node, VINode) else None,
                    ),
                    header_label=_header_label(node, owner, graph),
                    configuration=_configuration(node, owner, wired_dest),
                )
            )

    fp_terminals: list[RenderFPTerminal] = []
    fp_frame: dict[str, FramePath] = {}
    fp_containment: dict[str, list[str]] = {}
    vi_node = graph.get_graph_node(vi_name)
    if vi_node is not None:
        # Frame membership for FP terminals: PREFER the structural
        # attribution stamped by graph/construction.py (the terminal's own
        # ``parent``/``frame`` — set when the heap places its glyph inside a
        # case/event/disable/stacked-sequence frame via an sRN, e.g. an Event
        # Structure's registered event-source control). That's exact, from
        # the heap itself — unlike the WIRE-based fallback below (used only
        # when a terminal wasn't stamped, e.g. it's genuinely VI-global): an
        # indicator/control placed INSIDE a frame often wires to a node in
        # that same frame, so inherit that node's (deepest) frame path too,
        # so it hides with the frame instead of rendering in every frame.
        #
        # ``fp_containment`` is a SEPARATE inference from the same wire walk,
        # for a different question: not "which SELECTABLE frame is this
        # visible in" (fp_frame, which only walks INTERACTIVE structures --
        # case/event/disable/stacked-sequence), but "which structure BOXES
        # does this occlude/get-occluded-by" (every ancestor, interactive or
        # not — a loop or a plain flat sequence included). Used only by
        # ``_endpoint_containers``'s paint-order/routing containment, never
        # for frame visibility.
        fp_ids = {t.id for t in vi_node.terminals if isinstance(t, FPTerminal)}
        for w in graph.get_wires(vi_name, include_internal=True):
            for end, other in ((w.source, w.dest), (w.dest, w.source)):
                if end.terminal_id not in fp_ids:
                    continue
                node = by_id.get(other.node_id)
                if node is None:
                    continue
                cand = _frame_path(node, by_id, vi_name)
                if len(cand) > len(fp_frame.get(end.terminal_id, ())):
                    fp_frame[end.terminal_id] = cand
                containment_cand = _containment_of(other, graph, by_id, vi_name)
                if len(containment_cand) > len(
                    fp_containment.get(end.terminal_id, [])
                ):
                    fp_containment[end.terminal_id] = containment_cand

        for t in vi_node.terminals:
            if not isinstance(t, FPTerminal):
                continue
            raw_uid = _strip_prefix(t.id, vi_name)
            bounds = layout.node_bounds.get(raw_uid)
            if bounds is None:
                missing.append(t.id)
                continue
            center = layout.terminal_centers.get(
                raw_uid,
                (
                    (bounds[0] + bounds[2]) / 2,
                    (bounds[1] + bounds[3]) / 2,
                ),
            )
            label_visible = raw_uid not in layout.hidden_labels
            struct_path = _fp_terminal_frame_path(t, by_id, vi_name)
            frame_path = (
                struct_path if struct_path is not None else fp_frame.get(t.id, ())
            )
            fp_terminals.append(
                RenderFPTerminal(
                    terminal=t,
                    bounds=bounds,
                    center=center,
                    label_visible=label_visible,
                    frame_path=frame_path,
                    label_bounds=layout.label_bounds.get(raw_uid),
                )
            )

    if missing:
        logger.warning(
            "render_vi(%s): missing geometry for %d id(s), declining to render: %s",
            vi_name,
            len(missing),
            missing,
        )
        return None

    scene_bounds = layout.scene_bounds()

    wire_nets = _build_wire_nets(
        graph,
        vi_name,
        layout,
        render_nodes,
        structures,
        scene_bounds,
        by_id,
        fp_containment,
    )
    coercion_dots = _arith_coercion_dots(render_nodes)

    # Draw structures OUTERMOST-FIRST (by containment depth). A For Loop border
    # paints its interior with the canvas color (the cascade-card look), so if a
    # containing loop were drawn AFTER a structure inside it (UID order can do
    # that), it would paint OVER that structure — box, selector, contents and
    # all. Sorting by ancestor depth keeps every container behind its contents.
    # Stable sort preserves the deterministic UID order within a depth.
    def _depth(node: AnyGraphNode) -> int:
        d, cur = 0, node.parent
        while cur:
            parent = by_id.get(cur)
            if parent is None:
                break
            d += 1
            cur = parent.parent
        return d

    structures.sort(key=lambda s: _depth(s.node))

    # Tight viewBox: the bbox of everything actually DRAWN (rendered elements +
    # routed wires), padded. ``layout.scene_bounds()`` is computed from raw
    # layout rects that include UNRENDERED stray elements, which inflate the
    # canvas with empty margin. This crops the SVG view to the real content.
    # Computed HERE, after routing, so the router still confined wires to the
    # loose ``scene_bounds`` — routes are byte-identical; only the view crops in.
    # Block-diagram decorations (cosm shapes): resolve each to its clean-room
    # glyph. Geometry/paint-rank come from layout (node_bounds/z_order by uid).
    # Built BEFORE view_bounds so a frame/arrow at the diagram edge is inside the
    # viewBox (decorations aren't graph nodes, so they're not otherwise counted).
    decorations = [
        RenderDecoration(
            dom_id=d.uid,
            bounds=layout.node_bounds[d.uid],
            # An embedded picture (a positive ImageResID whose PNG was carved
            # into layout.images) is drawn directly from its own bytes — it's
            # arbitrary per-VI artwork, not one of the fixed Decorations-palette
            # shapes ``decoration_glyph`` maps.
            glyph=(
                PictureGlyph(layout.images[d.uid])
                if d.uid in layout.images
                else decoration_glyph(d.image_res_id, points=d.points)
            ),
            container_uid=d.container_uid,
        )
        for d in layout.decorations
        if d.uid in layout.node_bounds
        # A `class="attachment"` leader with no decoded PICC points has no
        # drawable geometry (its own <bounds> is a hit-test rect, not a line
        # extent — see labview-binary-format.md) — drop it rather than draw a
        # FallbackGlyph placeholder box no reference image ever shows.
        and not (d.is_attachment and not d.points)
    ]

    view_bounds = (
        _drawn_bounds(
            render_nodes,
            structures,
            fp_terminals,
            wire_nets,
            decorations,
        )
        or scene_bounds
    )

    return Scene(
        bounds=view_bounds,
        icon_png=layout.icon_png,
        fp_terminals=fp_terminals,
        nodes=render_nodes,
        structures=structures,
        wire_nets=wire_nets,
        coercion_dots=coercion_dots,
        default_frame=default_frame,
        frame_values=frame_values,
        frame_labels=frame_labels,
        error_frame_no_error=error_frame_no_error,
        z_order=layout.z_order,
        wire_z=layout.wire_z,
        decorations=decorations,
    )
