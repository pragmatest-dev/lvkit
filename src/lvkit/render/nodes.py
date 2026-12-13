"""Node glyph resolver chain — the scalable node system (P2).

``resolve_glyph(node, ctx)`` tries an ORDERED list of resolvers; the first
one to return a non-``None`` ``Glyph`` wins. This is the whole extensibility
story: adding a new node's visual means ONE of —

1. Shipping the SubVI's own ``_ICON.png`` next to its ``.vi`` file — free,
   no code, no data change (``ExtractedIconResolver``).
2. Adding an ``icon`` field to a ``primitives.json`` / vilib JSON entry — a
   declaration, no code (``JsonGlyphResolver``).
3. Registering a new case in ``GeneratedGlyphResolver`` for a code-drawn
   built-in (arithmetic triangle, bracket, ...).
4. Doing nothing — ``FallbackBoxResolver`` always succeeds with a labeled
   box, so resolution can never fail.

Resolvers are a plain ordered list of instances (not a plugin framework —
there is nothing here that benefits from dynamic registration; the list in
this module IS the registration point).
"""

from __future__ import annotations

import ast
import functools
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol, TypeVar

from lvkit.lv_type_codes import is_boolean_type_name

from .._data import data_dir as _bundled_data_dir
from ..extractor import extract_vi_xml
from ..graph.core import InMemoryVIGraph
from ..graph.models import (
    AnyGraphNode,
    ConstantNode,
    EventStructureNode,
    FormulaNode,
    GlobalVariableNode,
    LabelNode,
    LocalVariableNode,
    PrimitiveNode,
    StaticVIReferenceNode,
    VINode,
)
from ..graph.op_walk import (
    _flatten_fields,
    _nmux_field_sources,
    _resolve_nmux_field_name,
    correlate_property_terminals,
)
from ..graph.timed_structure import TimedOwner, timing_field_of
from ..models import (
    ClusterField,
    LVType,
    Terminal,
    XDataNodeRole,
    bundle_unbundle_name,
    leading_element,
    unique_names,
)
from ..num_format import format_numeric_const as _format_numeric_const
from ..parser.constants import NMUX_BY_NAME_NODE_CLASSES, NODE_CLASS_EXPRESSION
from ..parser.error_ring import ERROR_RING_PATH, ErrorRing
from ..parser.layout import ClusterGeom, Rect, RefnumPayload
from ..parser.node_types import get_display_name
from ..parser.nodes.unhandled import is_unhandled_class
from ..primitive_resolver import NodeIcon
from .backend import Backend
from .glyph import (
    ArithGlyph,
    ArrayBuildGlyph,
    ArrayConstantGlyph,
    ArrayReverseGlyph,
    ArraySearchGlyph,
    ArraySizeGlyph,
    ArraySortGlyph,
    ArraySplitGlyph,
    BooleanConstantGlyph,
    BooleanGateGlyph,
    BundleByNameGlyph,
    BundleGlyph,
    CenteredSvgGlyph,
    ClassGlyph,
    ClusterConstantGlyph,
    CompoundArithGlyph,
    ConstantGlyph,
    ControlRefConstGlyph,
    ConvertGlyph,
    DimmedGlyph,
    ErrorClusterGlyph,
    ErrorRingGlyph,
    EventDataGlyph,
    EventRegNodeGlyph,
    ExtFuncGlyph,
    FeedbackNodeGlyph,
    FormulaNodeGlyph,
    GlobalVariableGlyph,
    Glyph,
    IconImageGlyph,
    InitCell,
    InlineSvgGlyph,
    InPlaceElementGlyph,
    InvokeNodeGlyph,
    LabelGlyph,
    LocalVariableGlyph,
    PathGlyph,
    PropertyNodeGlyph,
    RefnumGlyph,
    TypeTerminalGlyph,
    UnbundleGlyph,
    VariantGlyph,
    WrappedBoxGlyph,
    XNodeGlyph,
)
from .icons import resolve_icon_png
from .style import (
    Theme,
    lv_type_label,
    numeric_repr,
    type_family,
    type_repr,
    wire_style,
)

logger = logging.getLogger(__name__)

# Numeric-constant radix/precision formatting lives in ``lvkit.num_format`` now,
# shared with the graph/netlist text output so render and describe render the
# same way; imported above as ``_format_numeric_const``.


def _format_const(value: object) -> str:
    """LabVIEW-style scalar constant text: a whole-valued float (or a numeric
    string like '0.0') shows with no trailing '.0'; non-whole and non-numeric
    values stringify as-is. Only call this for NUMERIC-typed constants."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, str):
        try:
            f = float(value)
        except ValueError:
            return value
        return str(int(f)) if f.is_integer() else value
    return str(value)


_LV_TIMESTAMP_EPOCH = datetime(1904, 1, 1, tzinfo=UTC)
# Whole seconds, optionally with a decimal fraction -- parser.vi's default-
# data decoder emits the fraction as decimal MICROSECONDS (e.g.
# "Timestamp(1234567890.500000)"), threading LabVIEW's 128-bit timestamp's
# real i64-seconds + u64-fraction through rather than always truncating to
# ".000" (task #66 follow-up).
_TIMESTAMP_RAW_RE = re.compile(r"Timestamp\((-?\d+(?:\.\d+)?)\)")


def _format_timestamp_lines(raw: object) -> str:
    """A Timestamp constant's TWO-LINE display (task #66): a 12-hour
    time-with-milliseconds line over a date line, e.g. ``"12:00:00.000 AM"``
    / ``"1/1/1904"`` for the unset/epoch default — verified against the
    maintainer's reference image #73 (two real Timestamp constants, one at
    the LabVIEW epoch, one at the Unix epoch, both in exactly this format).
    Joined with a literal ``\\n`` for ``ConstantGlyph``'s ``multiline`` mode,
    which hard-splits on it BEFORE any word-wrapping — unlike letting the
    wrap machinery infer the break from spaces (verified unreliable: at a
    narrow box width it breaks mid-word instead of between time and date).

    ``raw`` is the parser's decoded seconds-since-epoch (with an optional
    decimal fraction of a second — see ``_TIMESTAMP_RAW_RE``) for a
    genuinely SET field (``parser.vi``'s default-data decoder emits the
    string ``"Timestamp(<secs>)"``/``"Timestamp(<secs>.<frac>)"``, or a
    caller may already hand back a bare int/float) -- ``None`` (or any
    other unrecognized shape) is the unset field, which is the LabVIEW
    epoch itself (0 seconds), never a guess. A real (non-epoch) timestamp's
    fractional second shows as real milliseconds, not always ``.000``."""
    secs: float = 0.0
    if isinstance(raw, (int, float)):
        secs = float(raw)
    elif isinstance(raw, str):
        m = _TIMESTAMP_RAW_RE.fullmatch(raw.strip())
        if m:
            secs = float(m.group(1))
    dt = _LV_TIMESTAMP_EPOCH + timedelta(seconds=secs)
    ms = dt.microsecond // 1000
    time_line = f"{dt.strftime('%I:%M:%S')}.{ms:03d} {dt.strftime('%p')}"
    date_line = f"{dt.month}/{dt.day}/{dt.year}"
    return f"{time_line}\n{date_line}"


def _timestamp_const_glyph(raw: object, color: str) -> ConstantGlyph:
    """The Timestamp leaf glyph (task #66/#84 dedup, ``fam == "timestamp"``
    in ``_leaf_const_glyph``): LabVIEW shows a Timestamp as a two-line
    time-over-date box (verified against the heap's own recorded display
    format, ``%<%.3X\\n%x>T`` — locale time, then locale date — identical
    across two independent corpus instances, and against NI's public "Time
    Stamp Constant" docs plus the maintainer's own reference image #73: two
    real Timestamp constants, each "<time> AM/PM" over "<date>"). This is
    NOT "the same default codegen emits" (``type_defaults.
    _get_primitive_default`` only special-cases "AbsTime"/"Time128", never
    "MeasureData", so codegen's real default for this flavor is ``None``) —
    the render shows a Timestamp on its own terms, independent of codegen."""
    return ConstantGlyph(_format_timestamp_lines(raw), color, multiline=True)


def string_const_display(raw: object) -> str:
    """DISPLAY text for a string constant. The parser stores the value as a
    Python string literal wrapped in single quotes with ``\\`` and ``'``
    escaped (parser/vi.py — ``f"'{escaped}'"``); codegen needs those quotes,
    but the diagram must show the bare text. Strip the surrounding quotes and
    unescape ``\\'`` -> ``'`` and ``\\\\`` -> ``\\`` (a single left-to-right
    scan, so escapes never re-corrupt each other). Real newlines in the value
    are untouched. Non-quoted values (defensive) pass through unchanged."""
    s = str(raw) if raw is not None else ""
    if len(s) < 2 or s[0] != "'" or s[-1] != "'":
        return s
    body = s[1:-1]
    out: list[str] = []
    i = 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body) and body[i + 1] in ("'", "\\"):
            out.append(body[i + 1])
            i += 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


_BOOL_TRUE_TOKENS = frozenset({"true", "t", "1", "yes", "on"})


def _bool_value(raw: object) -> bool:
    """Truthiness of a boolean constant's stored value — the parser may hand
    back a real ``bool``, or a string/number token ('True'/'T'/'1'/...)."""
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in _BOOL_TRUE_TOKENS


# Arithmetic-primitive name/operation -> triangle symbol (moved here from
# the old draw.py dispatch dict — this IS "add a code-drawn built-in").
#
# The four array-REDUCTION primitives (And/Or/Add/Multiply Array Elements)
# are drawn with the SAME borderless ``ArithGlyph`` triangle as scalar
# arithmetic — LabVIEW's own function-reference images show them as a plain
# triangle with a symbol, not a gate shape (goal #99) — and ``Select``
# (the ternary s?t:f primitive, prim_id 1516) likewise: a right-pointing
# triangle with a small "?" (its "s?" selector), not the case-structure-like
# ``node_type=="select"`` used internally for In-Place-Element decompose/
# recompose (unrelated construct — see ``graph/builders/structures.py``).
# Keyed by primResID (``tests/test_render_glyph_tables.py`` checks each ID's
# catalog name); a function the catalog lists under several IDs has them all.
_ARITH_SYMBOL = {
    1050: "+",  # Add
    3915: "+",  # Add
    1051: "−",  # Subtract
    3916: "−",  # Subtract
    1052: "×",  # Multiply
    3917: "×",  # Multiply
    1053: "÷",  # Divide
    3918: "÷",  # Divide
    1057: "+1",  # Increment
    1058: "-1",  # Decrement
    1911: "∧",  # And Array Elements
    1910: "∨",  # Or Array Elements
    1903: "+",  # Add Array Elements
    1904: "×",  # Multiply Array Elements
    1516: "?",  # Select
}

# Comparison primitives — LabVIEW draws each as the same borderless triangle
# as an arithmetic op, only the interior symbol differs (see NI docs slugs
# equal/not-equal/greater/less/greater-or-equal/less-or-equal). Keyed by
# primResID, like _ARITH_SYMBOL.
_COMPARE_SYMBOL = {
    1102: "=",  # Equal?
    1105: "≠",  # Not Equal?
    1110: ">",  # Greater?
    1111: "<",  # Less?
    1103: "≥",  # Greater Or Equal?
    1104: "≤",  # Less Or Equal?
    # Comparison-to-0 variants (LabVIEW draws the same triangle with a "0").
    1113: "=0",  # Equal To 0?
    1116: "≠0",  # Not Equal To 0?
    1117: ">0",  # Greater Than 0?
    1118: "<0",  # Less Than 0?
    1114: "≥0",  # Greater Or Equal To 0?
    1115: "≤0",  # Less Or Equal To 0?
}

# Boolean logic-GATE primitives (goal #99) -> (BooleanGateGlyph kind, interior
# symbol, negated-output-bubble, negated-input-bubble). Keyed by the resolved
# primResID, same convention as ``_COMPARE_SYMBOL``. Only gates present in the
# catalog fire: And (1061), Or (1062), Not (1064). Exclusive Or / Not And /
# Not Or / Not Exclusive Or / Implies have no confirmed primResID yet, so they
# still fall through to the labeled-box fallback until a future
# primitive-resolution pass adds them.
_BOOLEAN_GATE = {
    1061: ("and", "∧", False, False),  # And
    1062: ("or", "∨", False, False),  # Or
    1064: ("not", "¬", False, True),  # Not
}

# ARRAY family (goal #14 follow-up) -> a fixed, stateless glyph instance,
# keyed by primResID (same convention as
# ``_COMPARE_SYMBOL``/``_BOOLEAN_GATE``). Build Array (``aBuild``) is NOT
# here — it grows with its input count, so it's constructed per-node in
# ``resolve()`` instead of shared as one instance.
_ARRAY_GLYPH: dict[int, Glyph] = {
    1809: ArraySizeGlyph(),  # Array Size
    1900: ArrayReverseGlyph(),  # Reverse 1D Array
    1901: ArraySearchGlyph(),  # Search 1D Array
    1120: ArraySortGlyph(),  # Sort 1D Array
    1908: ArraySplitGlyph(),  # Split 1D Array
}

# ARRAY-family glyphs (the dict above + Build Array's ``ArrayBuildGlyph``) are
# gated OFF: the compositional array-assembly drawings read poorly and Build
# Array did not expand its element rows to the wired input count (4 wires
# landing on a 3-row glyph). With this False they fall back to the labeled box
# (primitive name + its real terminals). Flip to True to restore the glyphs
# once expand-to-wired-count is fixed.
_ARRAY_GLYPHS_ENABLED = False

# CONVERTER family (goal #14 follow-up): target-type abbreviation shown by
# ``ConvertGlyph``, keyed by primResID.
_CONVERTER_ABBR = {
    1142: "I32",  # To Long Integer
    1141: "I16",  # To Word Integer
    1140: "I8",  # To Byte Integer
    1143: "U8",  # To Unsigned Byte Integer
    1144: "U16",  # To Unsigned Word Integer
    1147: "DBL",  # To Double Precision Float
    1167: "0,1",  # Boolean To (0,1)
}


# Padding inside an Expression Node box (a Formula Node uses the glyph default).
_EXPRESSION_PAD = 3.0

_T = TypeVar("_T")


def _by_prim_id(table: Mapping[int, _T], node: PrimitiveNode) -> _T | None:
    """The entry of a primResID-keyed ``table`` for a plain ``class="prim"`` node.
    A primResID is shared with other node classes (1809 is also Index Array), so
    only that class is looked up."""
    if node.node_type != "prim" or node.prim_id is None:
        return None
    return table.get(node.prim_id)


# Cluster assemble/disassemble node classes. LabVIEW parses the palette Bundle
# and Unbundle functions (and their case/loop-boundary variants) as these
# "Node Multiplexer" classes; bundling vs unbundling is read from the FIELD
# (nmux_role=="list") terminals' direction — inputs = Bundle, outputs =
# Unbundle. The AGGREGATE (nmux_role=="agg") terminal(s) are never counted.
#
# ``eventDataNode`` (an Event Structure's Event Data Node / Event Filter Node
# — same heap class for both) is structurally identical to nMux (dcoAgg +
# named dcoList/<i> fields via nmxDCO terminal DCOs, see
# parser/node_types.py::_EventDataNodeHandler) so it shares the same
# named-rows glyph instead of the old generic-fallback giant box.
#
# ``decomposeClusterNode`` (the In Place Element Structure's cluster border
# node, parser/node_types.py::DecomposeClusterHandler) is ALSO structurally
# identical — same dcoAgg/dcoList shape, same ``<poser>``-linked decompose/
# recompose halves accessing fields BY NAME (confirmed: real corpus field
# indices are non-sequential, e.g. {7, 1, 9, 3} — positional access would be
# 0..N-1). It shares nMux's Bundle/Unbundle BY NAME treatment, not the
# compact positional mux/demux one. The internal "decompose" heap jargon must
# never reach a user-facing label — see ``mux_display_name`` below.
_CLUSTER_MUX_TYPES = frozenset(
    {"nMux", "mux", "demux", "eventDataNode", "decomposeClusterNode"},
)

# node_type -> (bundle name, unbundle name), for when direction can't be
# determined from a ``list``-role terminal (defensive fallback only).
_MUX_TYPE_DEFAULT_NAMES = {
    "nMux": "Bundle/Unbundle By Name",
    "mux": "Bundle",
    "demux": "Unbundle",
    "decomposeClusterNode": "Bundle/Unbundle By Name",
}

# node_types whose fields are accessed BY NAME (nMux's own "Node Multiplexer"
# class, and the IPES cluster border node) rather than positionally (mux/
# demux) — see ``_CLUSTER_MUX_TYPES`` docstring above. Shared with
# ``graph.op_walk.stamp_nmux_lane_names`` (the netlist/diff/describe seam)
# via ``parser.constants.NMUX_BY_NAME_NODE_CLASSES`` so render and the
# graph-layer resolver can never disagree on which node classes get
# field-name (not positional-index) treatment.
_BY_NAME_MUX_TYPES = NMUX_BY_NAME_NODE_CLASSES

_DEFAULT_ICON_SIZE = (24, 24)


def mux_display_name(node: AnyGraphNode) -> str:
    """Human name for an ``nMux``/``mux``/``demux``/``decomposeClusterNode``
    node — never the internal "Node Multiplexer"/"Multiplexer"/
    "Demultiplexer"/"Decompose Cluster" XML-class jargon. Direction is read
    from the FIELD (``nmux_role=="list"``) terminals, the same rule the glyph
    resolver uses: fields are inputs -> Bundle, fields are outputs ->
    Unbundle. Falls back to a type-based default if the node has no field
    terminals (defensive; shouldn't happen for a real mux)."""
    node_type = node.node_type
    # An Event Data/Filter Node isn't a real Bundle/Unbundle — it's always
    # "Event Data" regardless of field direction (the Filter Node's fields
    # can be writable, unlike a genuine Unbundle's read-only outputs).
    if node_type == "eventDataNode":
        return "Event Data"
    name = bundle_unbundle_name(
        node.terminals,
        by_name=node_type in _BY_NAME_MUX_TYPES,
    )
    if name is not None:
        return name
    if node_type is None:
        return "Bundle/Unbundle By Name"
    return _MUX_TYPE_DEFAULT_NAMES.get(node_type, "Bundle/Unbundle By Name")


# NI docs pages for the cluster-mux family. nMux/mux/demux carry no primResID
# (the node-type primitive flavor) AND are direction-polymorphic — one node_type
# resolves to Bundle vs Unbundle by field direction — so a single node_type->url
# entry can't express them. Their doc link keys off the resolved DISPLAY name.
_MUX_DOC_BASE = "https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/"
_MUX_DOC_URL = {
    "Bundle By Name": _MUX_DOC_BASE + "bundle-by-name.html",
    "Unbundle By Name": _MUX_DOC_BASE + "unbundle-by-name.html",
    "Bundle": _MUX_DOC_BASE + "bundle.html",
    "Unbundle": _MUX_DOC_BASE + "unbundle.html",
}


def mux_doc_url(node: AnyGraphNode) -> str | None:
    """NI docs URL for a cluster-mux node, keyed by its resolved display name
    (Bundle vs Unbundle is direction-dependent — the raw node name can't tell
    them apart). None for the ambiguous fallback name (direction undetermined)."""
    return _MUX_DOC_URL.get(mux_display_name(node))


def node_doc_url(
    graph: InMemoryVIGraph, node: AnyGraphNode, catalog_path: str | None = None
) -> str | None:
    """Public NI docs URL for a resolvable node — a primitive (primitives.json)
    or a vi.lib VI (vilib catalog, found by ``catalog_path``), both carrying
    ``doc_url`` since #87. Shown as the last line of the hover ``<title>`` (task
    #67). None when the node has no catalog page (unresolved prim, user subVI,
    structure, constant)."""
    if isinstance(node, PrimitiveNode):
        # Cluster-mux: node-type flavor, but direction-polymorphic — link by the
        # resolved DISPLAY name (Bundle vs Unbundle), not the raw ambiguous name.
        if node.node_type in _CLUSTER_MUX_TYPES:
            return mux_doc_url(node)
        resolver = graph.primitive_catalog
        # primResID flavor first (prim_id / name), then the node-type flavor
        # (Build Array, Index Array, Compound Arithmetic, ... resolve_by_node_type).
        resolved = resolver.resolve(prim_id=node.prim_id, name=node.name)
        if resolved is not None and resolved.doc_url:
            return resolved.doc_url
        if node.node_type:
            nt = resolver.resolve_by_node_type(node.node_type)
            if nt is not None and nt.doc_url:
                return nt.doc_url
        return None
    if isinstance(node, VINode):
        entry = graph.vilib_catalog.resolve_recorded(catalog_path)
        return entry.doc_url if entry else None
    return None


@dataclass(frozen=True)
class GlyphContext:
    """Context available to node glyph resolvers.

    Deliberately small: resolvers work off the graph node itself plus the
    owning graph/VI (to look up a SubVI's own source path). They never see
    the ``Scene``/``RenderNode`` — a glyph's shape doesn't depend on where it
    sits on the diagram.

    ``cluster_field_geom``/``array_element_cluster`` are the one exception: a
    cluster's own INTERNAL shape (each field's real value/label rect) comes
    from the heap, keyed by the owning constant's raw uid (``node.id`` with
    the ``"{vi}::"`` qualifier stripped) — not its position, so it fits the
    same "shape, not placement" contract as ``node.lv_type``/``node.value``.
    ``array_element_cluster`` is the same geometry for an array constant's
    cluster-typed ELEMENT (one shared shape — every visible row draws it).
    ``refnum_expanded`` is the raw uids of TOP-LEVEL data-typed refnum
    constants whose type-display is EXPANDED (see
    ``layout._refnum_type_display_expanded``) — a cluster FIELD carries the
    same signal on its own ``ClusterFieldGeom.refnum_expanded`` instead.
    ``refnum_payload`` is the same idea for an EXPANDED refnum's registered
    CLUSTER payload's real placement + geometry (``layout.RefnumPayload`` —
    a cluster FIELD carries it on its own ``ClusterFieldGeom.
    refnum_payload``).
    """

    graph: InMemoryVIGraph
    vi_name: str
    cluster_field_geom: Mapping[str, ClusterGeom] = field(default_factory=dict)
    array_element_cluster: Mapping[str, ClusterGeom] = field(default_factory=dict)
    # An array constant's raw uid -> its own real elements-viewport /
    # vertical-scrollbar-track rects + native size (``layout.Layout``'s
    # fields of the same name) -- populated for every array constant, scalar
    # or cluster element alike, unlike ``array_element_cluster`` above.
    array_viewport: Mapping[str, Rect] = field(default_factory=dict)
    array_scrollbar: Mapping[str, Rect] = field(default_factory=dict)
    array_native_size: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    array_index_hidden: Mapping[str, bool] = field(default_factory=dict)
    refnum_expanded: frozenset[str] = frozenset()
    refnum_payload: Mapping[str, RefnumPayload] = field(default_factory=dict)
    # The structure and role of each Timed Loop / Timed Sequence data node of the
    # diagram, by node id (``timed_owners``, built once per diagram).
    timed_owners: Mapping[str, TimedOwner] = field(default_factory=dict)


class NodeGlyphResolver(Protocol):
    """One link in the resolver chain. Return ``None`` to fall through."""

    def resolve(self, node: AnyGraphNode, ctx: GlyphContext) -> Glyph | None: ...


@functools.lru_cache(maxsize=256)
def _vectorized_icon(path_str: str, mtime: float) -> CenteredSvgGlyph | None:
    """Vectorize a SubVI's ``_ICON.png`` into an SVG glyph, cached by path +
    mtime so repeated renders don't re-vectorize an unchanged icon (and an
    edited icon re-vectorizes since ``mtime`` is part of the cache key)."""
    from .icons import png_to_svg  # noqa: PLC0415 - optional dependency, guarded

    try:
        data = Path(path_str).read_bytes()
    except OSError:
        return None
    result = png_to_svg(data)
    if result is None:
        return None
    fragment, size = result
    return CenteredSvgGlyph(fragment, size)


@dataclass(frozen=True)
class SubVISource:
    """A SubVI VINode's resolved on-disk ``.vi`` source, plus whether it was
    found in a PROJECT-local location (the file the caller's record names, or
    its recorded path relative to the caller) as opposed to the user's own
    LOCAL vi.lib/user.lib install (``resolve_library_vi_path``).

    The distinction matters to any consumer that emits a portable reference
    to the path — e.g. render/scene.py's click-navigation
    ``data-lv-vi-rel`` attribute (task #76): a vi.lib path is a system
    location on THIS machine, never something a rendered/shared SVG should
    point at.
    """

    path: Path
    project_local: bool


def _resolve_caller_relative_vi(node: VINode) -> Path | None:
    """Resolve a SubVI's ``qualified_path`` RELATIVE TO THE CALLER, per LabVIEW's
    LinkSavePathRef convention: each leading empty token (a leading ``/``) is one
    ``..`` from the caller file, then the remaining tokens are appended. The
    caller file is the ``vi_key`` prefix of this node's id (``vi_key::uid``).

    This is what correctly places a call to a VI in the caller's OWN library/
    class, which LabVIEW stores as a bare local ref (``/Do.vi`` -> the caller's
    sibling) rather than a fully-qualified one — a root-relative or bare-name
    lookup collides it with a same-named VI in another library (#29). A
    ``<vilib>``/``<userlib>`` token is skipped here (resolved separately).
    Returns the on-disk ``.vi`` if it exists, else ``None`` (fall through)."""
    qp = node.qualified_path
    if not qp:
        return None
    tokens = qp.replace("\\", "/").split("/")
    if not tokens or tokens[0] in ("<vilib>", "<userlib>"):
        return None
    node_id = node.id
    if "::" not in node_id:
        return None
    caller_file = Path(node_id.split("::", 1)[0])
    if not caller_file.exists():
        return None
    empties = 0
    for tok in tokens:
        if tok == "":
            empties += 1
        else:
            break
    base = caller_file
    for _ in range(empties):
        base = base.parent
    rest = [tok for tok in tokens[empties:] if tok]
    if not rest:
        return None
    candidate = base.joinpath(*rest)
    return candidate if candidate.is_file() else None


def resolve_subvi_source(
    node: VINode,
    graph: InMemoryVIGraph,
) -> SubVISource | None:
    """Resolve a SubVI VINode's own on-disk ``.vi`` file — the ONE lookup
    chain shared by both SubVI icon resolution (``ExtractedIconResolver``)
    and click-navigation (render/scene.py's ``data-lv-vi-rel``), so both
    features ask the identical question rather than each inventing its own.

    Tries, in order, only the path the caller records for the call:

    - ``node.interface_key``: the file the loader resolved the call to, when
      it is on disk.
    - ``node.qualified_path`` relative to the caller
      (``_resolve_caller_relative_vi``) — PROJECT-local.
    - ``graph.resolve_library_vi_path(node.qualified_path)``: the user's
      LOCAL vi.lib/user.lib install — NOT project-local (a system path).

    Returns ``None`` (fall through) rather than loading/parsing the subVI's
    own graph — that would be exactly the "force-load subVIs expensively"
    this lookup must avoid; it is a path lookup only.
    """
    name = node.name
    if not name:
        return None

    # The file the caller records for the call, when it is on disk.
    recorded = node.interface_key
    if recorded is not None and Path(recorded).is_file():
        return SubVISource(
            Path(recorded), project_local=not graph.is_library_file(Path(recorded))
        )

    # Caller-RELATIVE path resolution first: a SubVI's qualified_path is a
    # LabVIEW LinkSavePathRef token string whose leading empties (leading '/'s)
    # are '..' hops from the CALLER file, then the rest append. A same-library/
    # class call is stored as a bare LOCAL ref ("/Do.vi" -> the caller's own
    # sibling); resolving it by bare name would collide it with a same-named VI
    # in another library (#29). Resolving from the caller places it correctly.
    src = _resolve_caller_relative_vi(node)
    if src is not None:
        return SubVISource(src, project_local=True)

    # A user's LOCAL vi.lib/user.lib (their own licensed install): resolve
    # the <vilib>/<userlib> token to a real on-disk .vi. Rendering it
    # locally is not distribution; lvkit never ships this art, and a hosted
    # service has no roots set so this stays None. Fail-soft to name-box.
    src_path = graph.resolve_library_vi_path(node.qualified_path)
    if src_path is not None:
        return SubVISource(src_path, project_local=False)
    return None


class ExtractedIconResolver:
    """Best-effort real SubVI ``_ICON.png`` for VINode subVI calls.

    The caller's heap XML only carries the CALLER's own icon (parsed into
    ``layout.icon_png`` but NOT currently drawn anywhere) — a subVI's icon
    requires the subVI's own file. Source-path resolution is shared with
    click-navigation via ``resolve_subvi_source`` (see its docstring for the
    lookup chain).

    If nothing resolves, this returns ``None`` (fall through) rather than
    loading/parsing the subVI's own graph — that would be exactly the
    "force-load subVIs expensively" this resolver must avoid. Extracting
    the (cached) heap XML of an already-located file is still a subprocess
    call on a cache miss, so every failure mode here is wrapped and
    fail-soft: an icon is a decoration, never a reason to fail rendering.
    """

    def resolve(self, node: AnyGraphNode, ctx: GlyphContext) -> Glyph | None:
        if not isinstance(node, VINode):
            return None
        resolved = resolve_subvi_source(node, ctx.graph)
        if resolved is None:
            return None
        src_path = resolved.path

        try:
            bd_xml, _, _ = extract_vi_xml(
                src_path, roots=ctx.graph.cache_roots
            )
        except Exception:
            logger.debug(
                "subVI icon extraction failed for %r (%s)",
                node.name,
                src_path,
                exc_info=True,
            )
            return None

        icon_path = resolve_icon_png(bd_xml.parent, bd_xml.stem.replace("_BDHb", ""))
        if icon_path is None:
            return None
        glyph = _vectorized_icon(str(icon_path), icon_path.stat().st_mtime)
        if glyph is not None:
            return glyph
        return IconImageGlyph(icon_path)


class JsonGlyphResolver:
    """The optional, declarative ``icon`` field on a primitive/vilib entry.

    Mirrors the exact lookup order ``graph/construction.py`` already uses
    to resolve these nodes semantically (prim_id/name, then node_type for
    primitives; poly-variant then plain name for VI calls) — so "does this
    node have a declared icon" asks the same question codegen already
    answers, just adding one optional field to the result.
    """

    def resolve(self, node: AnyGraphNode, ctx: GlyphContext) -> Glyph | None:
        icon: NodeIcon | None = None
        if isinstance(node, PrimitiveNode):
            icon = self._primitive_icon(ctx.graph, node)
        elif isinstance(node, VINode):
            icon = self._vi_icon(ctx.graph, node, ctx.graph.catalog_path(node))
        if icon is None:
            return None
        return self._glyph_from_icon(icon)

    @staticmethod
    def _primitive_icon(graph: InMemoryVIGraph, node: PrimitiveNode) -> NodeIcon | None:
        resolver = graph.primitive_catalog
        resolved = resolver.resolve(prim_id=node.prim_id, name=node.name)
        if resolved is not None and resolved.icon is not None:
            return resolved.icon
        if node.node_type:
            nt_resolved = resolver.resolve_by_node_type(node.node_type)
            if nt_resolved is not None:
                return nt_resolved.icon
        return None

    @staticmethod
    def _vi_icon(
        graph: InMemoryVIGraph, node: VINode, catalog_path: str | None
    ) -> NodeIcon | None:
        resolver = graph.vilib_catalog
        entry = resolver.resolve_call(
            catalog_path, node.poly_variant_name, vi_name=node.name
        )
        return entry.icon if entry is not None else None

    @staticmethod
    def _glyph_from_icon(icon: NodeIcon) -> Glyph | None:
        if icon.svg is not None:
            return InlineSvgGlyph(icon.svg, icon.size or _DEFAULT_ICON_SIZE)
        if icon.file is not None:
            path = _bundled_data_dir() / "glyphs" / icon.file
            try:
                fragment = path.read_text(encoding="utf-8")
            except OSError:
                logger.debug("glyph asset not found: %s", path)
                return None
            return InlineSvgGlyph(fragment, icon.size or _DEFAULT_ICON_SIZE)
        return None


def _resolve_bundle_by_name_labels(
    field_terms: list[Terminal],
    *field_sources: list[ClusterField],
) -> tuple[str, ...]:
    """Resolve each By-Name field terminal's label via the fall-through
    chain (``_resolve_nmux_field_name`` over ``field_sources``, then the
    terminal's own ``name``, then the bracketed index) and ATTACH a REAL
    resolved name onto the terminal's ``display_name`` — the ONE place both
    the (width-truncated) glyph row and the (untruncated) hover
    connector-panel read from (``render/draw.py``'s ``_terminal_label`` /
    ``_pane_label``, via ``graph.op_walk._terminal_display_name``, which is
    ``display_name or name``). Only a genuinely resolved field name is
    attached — the ``t.name``/bracketed-index fallbacks are glyph-row-only:
    the panel already has its own ``terminal N`` default for that case, and
    a bracketed index isn't a field name worth pinning onto the terminal.

    ``_resolve_nmux_field_name`` (the actual field-index -> name math) now
    lives in ``graph.op_walk`` — the SAME implementation
    ``op_walk.stamp_nmux_lane_names`` uses for the netlist/diff/describe
    seam (run once at VI load), so a terminal already stamped by that pass
    is a no-op read here (``if t.display_name`` short-circuits below),
    and one still being rendered from a bare, ungraphed node (e.g. built
    directly in a test) resolves exactly the same way. Single source of
    truth either way: called once, from ``_bundle_by_name_glyph`` (which
    runs during scene construction, before the connector panel is drawn),
    so both surfaces always agree.
    """
    names: list[str] = []
    for t in field_terms:
        fi = t.nmux_field_index
        name = t.display_name or _resolve_nmux_field_name(fi, *field_sources)
        if name:
            t.display_name = name
            names.append(name)
        elif t.name:
            names.append(t.name)
        elif fi is not None:
            names.append(f"[{fi}]")
        else:
            names.append("[?]")
    return tuple(names)


def _bundle_by_name_glyph(
    node: PrimitiveNode,
    graph: InMemoryVIGraph,
) -> BundleByNameGlyph | None:
    """A Bundle/Unbundle-By-Name glyph for an ``nMux`` (or ``decomposeClusterNode``
    IPES cluster border) node, with each accessed field's NAME resolved from
    the wired cluster's type. The ``agg`` terminal is
    the cluster; each ``list`` terminal carries an ``nmux_field_index`` into that
    field list. ``bundling`` is True when the cluster is the OUTPUT (fields in →
    cluster out). Field names are resolved through a fall-through chain (each
    row independently): (1) for a class-typed aggregate, THIS VI's own inline
    private-data typedef copy (cheap, available even under a MINIMAL load whose
    class file is absent — see ``_own_class_private_data_fields``); (2)
    ``graph.get_type_fields()`` — dep_graph class fields (authoritative once
    the owning class loads) or a non-class typedef/anonymous cluster's inline
    fields; (3) the field terminal's own resolved name; (4) the accessed
    index in brackets. Returns None if there are no field terminals at all
    (caller falls back to the compact glyph).
    """
    agg = next((t for t in node.terminals if t.nmux_role == "agg"), None)
    own_fields, dep_fields = _nmux_field_sources(node.vi_path, agg, graph)
    field_terms = sorted(
        (t for t in node.terminals if t.nmux_role == "list"),
        key=lambda t: t.index,
    )
    if not field_terms:
        return None
    # A Bundle/Unbundle By Name is ALWAYS drawn with its per-field rows. When the
    # cluster type's field NAMES resolve, use them; otherwise fall back to the
    # accessed field INDEX in brackets — ``[0]``, ``[1]`` — so an index is never
    # mistaken for a field literally named "0" (the user's convention). This is
    # the render reality when a typedef's VCTP fails to serialize (its names are
    # unrecoverable from the XML), yet the node must still show what it accesses.
    # ``_resolve_bundle_by_name_labels`` also ATTACHES each resolved name onto
    # its terminal's ``display_name`` so the hover connector-panel (which has
    # room to show the name untruncated) shows the SAME resolved name as this
    # glyph row, not a generic "terminal N".
    names = _resolve_bundle_by_name_labels(field_terms, own_fields, dep_fields)
    # Direction comes from the FIELD terminals, not the aggregate — there can
    # be TWO aggregate terminals (an input source cluster and an output
    # assembled cluster) sharing one DCO, so ``agg.direction`` is ambiguous.
    bundling = field_terms[0].direction == "input"
    return BundleByNameGlyph(names=names, bundling=bundling)


def _event_data_glyph(
    node: PrimitiveNode,
    graph: InMemoryVIGraph,
) -> EventDataGlyph | None:
    """The Event Data Node / Event Filter Node glyph (see ``EventDataGlyph``).
    Same ``dcoAgg``/``dcoList`` field shape as ``_bundle_by_name_glyph`` (the
    parser reuses ``NMuxHandler`` wholesale — see parser/node_types.py's
    ``_EventDataNodeHandler``), so field NAMES resolve the same way, but each
    row also keeps its field's own resolved LVType (preferring the field
    TERMINAL's own type — every DCO gets one from VCTP independent of the
    cluster-field lookup — and falling back to the cluster field's type only
    when the terminal's is unresolved) for the type-colored name text.

    ``is_filter`` is read from the owning ``EventStructureNode.
    filter_node_uids`` (set during graph construction from the eventStruct's
    ``filterNodeList`` — see parser/nodes/event.py) — the ONLY way to tell an
    Event Filter Node apart from an Event Data Node, since both share this
    same heap class. Returns None if there are no field terminals at all
    (caller falls back to the generic box)."""
    agg = next((t for t in node.terminals if t.nmux_role == "agg"), None)
    # NAMES resolve through the SAME shared resolver Bundle-By-Name uses (incl.
    # the own-class private-data fallback), pinning display_name so the glyph
    # row and the hover connector-panel agree. The flattened ``fields`` list is
    # kept ONLY for the per-row type-color FALLBACK (the terminal's own VCTP
    # type is preferred, so this rarely fires).
    own_fields, dep_fields = _nmux_field_sources(node.vi_path, agg, graph)
    fields = [
        f
        for _path, f in _flatten_fields(
            graph.get_type_fields(agg.lv_type) or []
            if agg is not None and agg.lv_type is not None
            else []
        )
    ]
    field_terms = sorted(
        (t for t in node.terminals if t.nmux_role == "list"),
        key=lambda t: t.index,
    )
    if not field_terms:
        return None
    rows: list[tuple[str, LVType | None]] = []
    for t in field_terms:
        fi = t.nmux_field_index
        name = t.display_name or _resolve_nmux_field_name(fi, own_fields, dep_fields)
        if name:
            t.display_name = name
        elif t.name:
            name = t.name
        elif fi is not None:
            name = f"[{fi}]"
        else:
            name = "[?]"
        field = fields[fi] if fi is not None and 0 <= fi < len(fields) else None
        lv_type = (
            t.lv_type
            if t.lv_type is not None
            else (field.type if field is not None else None)
        )
        rows.append((name, lv_type))

    is_filter = False
    parent = graph.get_graph_node(node.parent) if node.parent else None
    if isinstance(parent, EventStructureNode):
        is_filter = node.id in parent.filter_node_uids
    return EventDataGlyph(rows=tuple(rows), is_filter=is_filter)


def _implicit_binding(node: PrimitiveNode) -> tuple[bool, str, str | None]:
    """IMPLICIT vs EXPLICIT binding for a Property/Invoke node (task #51/#55,
    reference images #69/#72) -> ``(is_implicit, target_name, bar_color)``.
    Shared by ``_property_node_glyph``/``_invoke_node_glyph`` -- both node
    kinds carry the SAME heap discriminator: ``node.bound_control_uid`` is
    set ONLY when the node carries its own direct ``<ddo>`` child
    (permanently bound to a specific front-panel control), never inferred
    from the label text. Direct attribute access (no ``getattr`` default) --
    ``node`` is already a ``PrimitiveNode``, whose ``bound_control_uid``/
    ``bound_control_type`` fields always exist (default ``""``/``None`` for
    a node kind that doesn't use them). ``bar_color`` is self-consistent
    with ``is_implicit``: never set for an explicit node, and (real color
    or None, never guessed) for an implicit one depending on whether
    ``bound_control_type`` resolved."""
    is_implicit = bool(node.bound_control_uid)
    target_name = (node.label or "").strip() if is_implicit else ""
    bound_type = node.bound_control_type
    bar_color = (
        wire_style(bound_type).color if is_implicit and bound_type is not None else None
    )
    return is_implicit, target_name, bar_color


def _property_node_glyph(node: PrimitiveNode) -> PropertyNodeGlyph | None:
    """A Property Node glyph: one row per accessed property, labelled with the
    property NAME and marked read/write. Names come from ``node.properties``
    (one entry per heap ``propItem`` row; a nested row reads ``Label.Text``),
    correlated to each property's VALUE terminal by
    ``op_walk.correlate_property_terminals`` -- the ONE correlation the
    load-time display-name stamp (``op_walk.stamp_property_value_names``) and
    the netlist projection also share. The per-row read/write flag is the
    direction of that correlated terminal.
    Returns None when the node carries no property names, so the caller falls
    back to the plain "Property Node" box rather than an empty drawer."""
    props = node.properties
    if not props:
        return None
    value_ids = node.property_value_terminal_ids
    rows: list[tuple[str, bool]] = []
    for i, (p, term) in enumerate(
        correlate_property_terminals(props, node.terminals, value_ids)
    ):
        resolved = (getattr(p, "name", None) or "").strip()
        name = resolved or f"[{i}]"
        # Value flows OUT of a read (output terminal); IN to a write. Default to
        # read when the value terminal can't be matched (read is the common case
        # and only flips a small marker, never the name).
        is_read = term.direction == "output" if term is not None else True
        # Pin the resolved property name onto its VALUE terminal's display_name
        # -- redundant with the load-time stamp (every VI is stamped once at
        # load) but harmless, same as stamp_nmux_lane_names' own "render
        # redundantly but harmlessly" consumer. This is the ONE place the
        # hover connector-panel reads (same pattern as Bundle-By-Name, see
        # _resolve_bundle_by_name_labels) -- so the panel shows e.g. "data
        # access:channel classification", not "terminal N". Only a REAL name
        # is attached (never the "[i]" fallback).
        if resolved and term is not None and term.display_name is None:
            term.display_name = resolved
        rows.append((name, is_read))
    class_name = (node.object_name or "").strip()
    is_implicit, target_name, bar_color = _implicit_binding(node)
    return PropertyNodeGlyph(
        rows=tuple(rows),
        class_name=class_name,
        is_implicit=is_implicit,
        target_name=target_name,
        bar_color=bar_color,
    )


def _event_reg_node_glyph(node: PrimitiveNode) -> EventRegNodeGlyph | None:
    """A Register-For-Events node glyph (task #56): a property-node-style
    box with one growable "event N" row per registered event source
    (``node.event_row_terminal_ids``, from the heap's ``<dcoList>`` -- the
    SAME structural convention ``_property_node_glyph``'s
    ``property_value_terminal_ids`` already uses). The header shows this
    node's own heap-recorded name (``object_name``, from ``<nodeName>`` --
    NEVER a hard-coded "Register For Events"/"Unregister For Events" guess).
    Returns None when the node carries no growable rows, so the caller
    falls back to the plain labeled box rather than an empty drawer."""
    row_ids = node.event_row_terminal_ids
    if not row_ids:
        return None
    by_id = {t.id: t for t in node.terminals}
    for i, tid in enumerate(row_ids):
        term = by_id.get(tid)
        if term is not None and term.display_name is None:
            term.display_name = f"event {i + 1}"
    class_name = (node.object_name or "").strip()
    return EventRegNodeGlyph(row_count=len(row_ids), class_name=class_name)


@dataclass(frozen=True)
class _NoGlyph:
    """Draws nothing. The Feedback Node's write side (``slaveFBInputNode``)
    has real heap bounds but no visual of its own -- see its dispatch site
    in ``OriginalGlyphResolver.resolve``."""

    def draw(self, backend: Backend, bounds: Rect, theme: Theme) -> None:
        return None


_NO_GLYPH = _NoGlyph()


def _feedback_node_glyph(node: PrimitiveNode, ctx: GlyphContext) -> FeedbackNodeGlyph:
    """A Feedback Node's read/master side (``hiddenFBNode`` -- see
    ``parser.node_types.FeedbackNode``'s docstring for the master/slave
    split). Color follows the retained value's own wire type (its OUTPUT
    terminal's ``lv_type``, the only terminal every instance has).

    ``init_cell`` is a TRI-state, not a bool: the master's SECOND terminal
    (the initializer) may not exist at all (e.g. FPGA_v1.vi's "T"-latched
    Feedback Node -- a single bare-arrow cell, no second row), or exist
    unwired (-> "default", the common case; NI docs: defaults to the type's
    own default value), or exist wired (-> "wired"). Collapsing "doesn't
    exist" and "exists but unwired" into one bool was the prior bug -- both
    produced the same two-cell render, so the no-initializer case grew a
    phantom default-marker cell it should never have had.

    ``arrow_left`` follows the master's own ``leftFeedback`` dco
    ``<termBMPs>`` code (``get_feedback_output_bmps`` -- see
    ``parser.node_types.FeedbackNode.output_bmps``), verified against two
    real instances in FPGA_v1.vi cross-checked against reference screenshots:
    209 -> left, 211 -> right. An unverified/missing code defaults to left
    (the more common corpus direction), same honest-placeholder spirit as
    before, now scoped to only the genuinely-undecoded codes."""
    out_term = next((t for t in node.terminals if t.direction == "output"), None)
    in_term = next((t for t in node.terminals if t.direction == "input"), None)
    init_cell: InitCell = None
    if in_term is not None:
        init_cell = "wired" if ctx.graph.incoming_edges(in_term.id) else "default"
    lv_type = out_term.lv_type if out_term else None
    color = wire_style(lv_type).color if lv_type is not None else None
    bmps = ctx.graph.get_feedback_output_bmps(node.id)
    arrow_left = bmps != 211
    return FeedbackNodeGlyph(color=color, arrow_left=arrow_left, init_cell=init_cell)


def _is_xnode_passthrough(term: Terminal) -> bool:
    """The reference (Refnum-typed) and error (``is_error_cluster``) pair
    every XNode carries -- identified by TYPE, never by terminal name text,
    same principle as ``_row_terminal_present``'s Void check below. These
    thread the box edges from their own real heap geometry (like any
    Property/Invoke node's permDCOList pair) and never get a drawer row."""
    if term.is_error_cluster:
        return True
    lt = term.lv_type
    return lt is not None and lt.underlying_type == "Refnum"


def _error_ring_glyph(node: PrimitiveNode, ring: ErrorRing) -> ErrorRingGlyph:
    """An Error Ring (``glyphs/nodes/error_ring.py``): its stored label, its
    error / warning and call-chain choices, and its body: left of and above its
    error out terminal's edges (a ring with format inputs is taller than the
    ring; the inputs sit below it)."""
    error_out = next(
        (
            box
            for term, box in zip(node.terminals, node.xnode_terminal_boxes)
            if term.direction == "output" and box[2] > 0
        ),
        None,
    )
    return ErrorRingGlyph(
        label=ring.label,
        is_warning=ring.is_warning,
        call_chain=ring.include_call_chain,
        body_right=error_out[0] if error_out else 1.0,
        body_bottom=error_out[3] if error_out else 1.0,
    )


def _xnode_glyph(node: PrimitiveNode) -> XNodeGlyph:
    """An FPGA Interface XNode glyph (#107): header = the node's own bound
    resource/module identifier (``xnode_resource_name``, e.g. "Mod4",
    decoded from ``<StateData>`` -- see ``XNodeNode.resource_name``'s
    docstring); BLANK when there is none (verified against a reference
    screenshot: an "FPGA I/O Node" reading raw channels, e.g. "Mod1/AI0"/
    "Mod1/AI2", draws an empty header band, never its generic class name).
    When the node performs a method (``method_name``, decoded from
    ``<StateData>``), an extra row for it; then one row per remaining
    terminal, excluding the reference/error pass-through pair (see
    ``_is_xnode_passthrough``). Terminal order follows the heap's own
    termList order (``node.terminals`` is already index-sorted) -- never
    re-sorted by name.

    A row's label is its own ``<englishName>``-decoded name
    (``extract_xtunnel_name`` at parse time) when present; some XNode
    classes never set that at all ("FPGA I/O Node"), so an empty one takes
    the name its item record binds to it (``xnode_terminal_names``, by
    terminal index -- see XNodeNode's own docstring). Still "" (never a
    placeholder guess) when no record binds it.

    Each row also carries its own real ``(y1, y2)`` vertical span
    (``xnode_terminal_y_fracs``, by terminal index -- the SAME termList
    order, so the two line up positionally) rather than an equal division of
    the box: real LabVIEW row heights are not uniform, and equal-dividing
    visibly misaligns a row against its own real wire (verified: FIFO
    Write's Element/Timeout/Timed Out? rows are 15/15/14 units with a 35-unit
    header gap, not an even quarter each).

    Each row's text draws in its own terminal's wire-color (``wire_style`` --
    the same convention every other glyph's type coloring uses), not a flat
    neutral: verified against a reference screenshot ("Antenna Status" in
    Enum's blue, "UTC Offset Valid" in Boolean's green)."""
    class_name = (node.object_name or "").strip() or "xNode"
    resource_name = (node.xnode_resource_name or "").strip()
    method = (node.method_name or "").strip()
    y_fracs = node.xnode_terminal_y_fracs
    rows = []
    row_colors: list[str] = []
    for i, t in enumerate(node.terminals):
        if _is_xnode_passthrough(t):
            continue
        bound = node.xnode_terminal_names
        label = t.display_name or t.name or (bound[i] if i < len(bound) else "")
        y_frac = y_fracs[i] if i < len(y_fracs) else (0.0, 0.0)
        rows.append((label, t.direction == "input", t.direction == "output", y_frac))
        row_colors.append(wire_style(t.lv_type).color)
    return XNodeGlyph(
        class_name=class_name,
        resource_name=resource_name,
        method=method,
        rows=tuple(rows),
        row_colors=tuple(row_colors),
    )


_DATA_NODE_TITLES = {
    XDataNodeRole.INPUT: "Input Node",
    XDataNodeRole.LEFT_DATA: "Left Data Node",
    XDataNodeRole.RIGHT_DATA: "Right Data Node",
    XDataNodeRole.OUTPUT: "Output Node",
}


def _data_node_glyph(node: PrimitiveNode, ctx: GlyphContext) -> XNodeGlyph:
    """A Timed Loop or Timed Sequence data node: an XNode whose header is its role
    (the owning structure's tags name it) and whose rows are the fields it shows,
    each labelled by the ``Timing`` field its terminal ``<id>`` names. The hidden
    Timing terminal draws no row. Row spans are the heap's own, as for any XNode."""
    owner = ctx.timed_owners.get(node.id)
    title = _DATA_NODE_TITLES[owner.role] if owner else ""
    y_fracs = node.xnode_terminal_y_fracs
    rows = []
    row_colors: list[str] = []
    for i, t in enumerate(node.terminals):
        if t.hidden:
            continue
        field = timing_field_of(t)
        label = t.display_name or t.name or (field.label if field else "")
        y_frac = y_fracs[i] if i < len(y_fracs) else (0.0, 0.0)
        rows.append((label, t.direction == "input", t.direction == "output", y_frac))
        row_colors.append(wire_style(t.lv_type).color)
    return XNodeGlyph(
        class_name=title,
        resource_name=title,
        stroke_attr="timed_node_stroke",
        header_attr="timed_band",
        leading_arrow=False,
        rows=tuple(rows),
        row_colors=tuple(row_colors),
    )


def _row_terminal_present(term: Terminal | None) -> bool:
    """Whether a dcoList row-side terminal is a real, wireable connection
    point. LabVIEW's invoke-node heap always allocates a left+right DCO slot
    per row (method select-slot/return-value, param-in/param-out), but an
    unused slot resolves to a ``Void`` type -- confirmed by cross-checking the
    VCTP-resolved types against actual wire connectivity on two real invoke
    nodes (OpenG ``Ctrl Val.Get All`` and ``Print.VI To HTML``): every
    genuinely-wired side resolved to a non-Void type, every never-wired side
    resolved to Void, with 100% agreement across both samples. A row side
    with no real type never gets an arrow, regardless of the dco's own
    direction bit (which merely marks left-vs-right position, not presence)."""
    return (
        term is not None
        and term.lv_type is not None
        and term.lv_type.underlying_type != "Void"
    )


def _invoke_node_glyph(node: PrimitiveNode) -> InvokeNodeGlyph:
    """An Invoke Node glyph: the invoked method as the first drawer row, then one
    row per parameter below it, built directly from the parser's ``dcoList``
    row structure (``invoke_row_terminal_ids`` -- 2 terminal ids per row: row 0
    = method [select-slot, return-value], rows 1..N = params [input, output]).
    This is LabVIEW's real row count (NOT one row per raw terminal): a method
    with N params always has 1 + N drawer rows, however many of the 2N+2
    termList terminals actually carry data. The reference (Refnum) and
    error-cluster rows live in ``permDCOList`` and are never in this list, so
    no filtering is needed here (unlike the property-node glyph).

    Each row's arrows follow the shared rule: an INPUT terminal draws ``▸`` at
    the LEFT edge, an OUTPUT terminal at the RIGHT edge, both if a pass-through
    param has both. The method row's left side is always a Void select-slot
    (LabVIEW draws no terminal there -- just the method name); its right side
    only draws the return-value arrow when the method actually returns
    something (also Void otherwise). Param NAMES aren't in the VI file (they
    belong to the method's VI-server signature), so rows are labeled by index
    (``[i]``).

    IMPLICIT vs EXPLICIT (task #51/#55 extension, reference image #72):
    like a property node, an invoke node permanently bound to a specific
    front-panel control draws a target-name header + type-color bar and no
    reference terminals; see ``parser.node_types.InvokeNode``'s class
    docstring for the heap discriminator."""
    row_ids = node.invoke_row_terminal_ids
    by_id = {t.id: t for t in node.terminals}

    def term_at(idx: int) -> Terminal | None:
        return by_id.get(row_ids[idx]) if 0 <= idx < len(row_ids) else None

    return_present = _row_terminal_present(term_at(1))

    n_rows = len(row_ids) // 2  # 1 method row + N param rows
    n_params = max(0, n_rows - 1)
    rows: list[tuple[str, bool, bool]] = []
    for i in range(n_params):
        left = term_at(2 + 2 * i)
        right = term_at(2 + 2 * i + 1)
        rows.append(
            (
                f"[{i}]",
                _row_terminal_present(left),
                _row_terminal_present(right),
            )
        )

    is_implicit, target_name, bar_color = _implicit_binding(node)

    return InvokeNodeGlyph(
        method=(node.method_name or "").strip(),
        return_present=return_present,
        rows=tuple(rows),
        class_name=(node.object_name or "").strip(),
        is_implicit=is_implicit,
        target_name=target_name,
        bar_color=bar_color,
    )


class OriginalGlyphResolver:
    """Clean-room ORIGINAL glyphs for primitives whose SHAPE we draw ourselves
    (roadmap #14). Each matched primitive gets a glyph that reproduces the real
    LabVIEW outline + footprint (looked up from NI's function-reference images)
    with OUR OWN interior symbol — never NI's pixel artwork. Placed FIRST in the
    resolver list; every primitive NOT listed here returns ``None`` and falls
    through to the remaining resolvers (a subVI's own icon, a declared inline
    SVG, procedural shapes, or the labeled-box fallback). The NI-derived
    PDF-icon path was removed for licensing, so an un-migrated primitive now
    renders as a labeled box rather than pixel-matched NI art.

    Migrated so far:

    - Bundle / Unbundle (``nMux``/``mux``/``demux`` "Node Multiplexer" classes,
      disambiguated by FIELD (``nmux_role=="list"``) terminal direction) —
      ``BundleGlyph`` / ``UnbundleGlyph``.
    - The six comparison functions (Equal?, Not Equal?, Greater?, Less?,
      Greater Or Equal?, Less Or Equal?) — the arithmetic ``ArithGlyph``
      triangle with the comparison symbol.
    - The boolean logic gates (And, Or, Not) — ``BooleanGateGlyph``'s
      D-shape/shield/triangle+bubble outlines (goal #99).
    - The ARRAY family (Array Size, Reverse/Search/Sort/Split 1D Array) —
      the "little element boxes" motif, keyed by primResID via ``_ARRAY_GLYPH``.
    - Build Array (``aBuild``) — ``ArrayBuildGlyph``, a drawer that grows
      with its input count (same skeleton as Bundle/Compound Arithmetic).
    - The CONVERTER family (To Long/Word/Byte/Unsigned Integer, Boolean To
      (0,1)) — a small entering arrow into a bold type abbreviation,
      ``ConvertGlyph``, keyed by primResID via ``_CONVERTER_ABBR``.
    """

    def resolve(self, node: AnyGraphNode, ctx: GlyphContext) -> Glyph | None:
        if not isinstance(node, PrimitiveNode):
            return None
        if node.node_type in _CLUSTER_MUX_TYPES:
            return self._cluster_glyph(node, ctx.graph)
        if node.node_type == "decomposeMatchNode":
            # The IPES's generic whole-value pass-through border node (the
            # "error through" case — a variant match, no field split: the
            # corpus shows exactly 2 terminals, no dcoAgg/dcoList at all,
            # unlike decomposeClusterNode's real field-bundling shape). Both
            # the input-side and output-side border node draw IDENTICALLY —
            # a small square with a rightward arrow — never the "Decompose
            # Match" internal jargon.
            return InPlaceElementGlyph()
        if node.node_type == "propNode":
            return _property_node_glyph(node)
        if node.node_type == "invokeNode":
            return _invoke_node_glyph(node)
        if node.node_type == "extFunc":
            return ExtFuncGlyph.from_node(node)
        if node.node_type == "eventRegNode":
            return _event_reg_node_glyph(node)
        if node.node_type == "xNode":
            if node.xnode_library_path == ERROR_RING_PATH and node.error_ring:
                return _error_ring_glyph(node, node.error_ring)
            return _xnode_glyph(node)
        if node.node_type == "xDataNode":
            return _data_node_glyph(node, ctx)
        if node.node_type == "hiddenFBNode":
            return _feedback_node_glyph(node, ctx)
        if node.node_type == "slaveFBInputNode":
            # The Feedback Node's write side (parser.node_types.FeedbackNode):
            # its own <bounds> are IDENTICAL to its master's (hiddenFBNode) --
            # verified on both pairs in FPGA_v1.vi -- so it would otherwise
            # get its own FallbackBoxResolver box stacked exactly on top of
            # the master's real icon. It draws nothing of its own; the write
            # wire still routes correctly, because it targets this node's
            # own (shared) bounds, which the master's glyph already covers.
            return _NO_GLYPH
        symbol = _by_prim_id(_COMPARE_SYMBOL, node)
        if symbol is not None:
            return ArithGlyph(symbol)
        gate = _by_prim_id(_BOOLEAN_GATE, node)
        if gate is not None:
            kind, gate_symbol, negated, input_bubble = gate
            return BooleanGateGlyph(
                gate_symbol,
                kind=kind,
                negated=negated,
                input_bubble=input_bubble,
            )
        if _ARRAY_GLYPHS_ENABLED:
            array_glyph = _by_prim_id(_ARRAY_GLYPH, node)
            if array_glyph is not None:
                return array_glyph
        abbr = _by_prim_id(_CONVERTER_ABBR, node)
        if abbr is not None:
            return ConvertGlyph(abbr)
        if _ARRAY_GLYPHS_ENABLED and node.node_type == "aBuild":
            num_inputs = sum(1 for t in node.terminals if t.direction == "input")
            return ArrayBuildGlyph(num_inputs=max(1, num_inputs))
        return None

    @staticmethod
    def _cluster_glyph(node: PrimitiveNode, graph: InMemoryVIGraph) -> Glyph | None:
        # An Event Structure's Event Data Node / Event Filter Node (heap class
        # ``eventDataNode``) is its OWN bespoke glyph — a white named-rows box
        # with a side accent band (see ``EventDataGlyph``) — never the tan
        # Bundle/Unbundle-By-Name look below (it isn't a real cluster
        # assemble/disassemble, just a structurally-identical DCO shape).
        if node.node_type == "eventDataNode":
            return _event_data_glyph(node, graph)
        # nMux and the IPES cluster border node (decomposeClusterNode) are
        # both Bundle/Unbundle BY NAME — a box with the accessed field NAMES,
        # resolved from the wired cluster's type (mux/demux are the compact,
        # positional Bundle/Unbundle handled by field count below).
        if node.node_type in _BY_NAME_MUX_TYPES:
            named = _bundle_by_name_glyph(node, graph)
            if named is not None:
                return named
        # FIELD terminals (nmux_role=="list") are the real payload count — the
        # AGGREGATE terminal(s) (nmux_role=="agg", up to two: an input source
        # cluster and an output assembled cluster sharing one DCO) are NOT
        # fields and must never be counted. Direction comes from the fields,
        # not the aggregate, for the same reason. N=1 is not special-cased.
        field_terms = [t for t in node.terminals if t.nmux_role == "list"]
        num_fields = len(field_terms)
        if num_fields == 0:
            # No field terminals at all — an invisible SR/tunnel muxer, not an
            # assemble/disassemble. Leave it to the existing rendering.
            return None
        bundling = field_terms[0].direction == "input"
        if bundling:
            return BundleGlyph(num_fields=num_fields)
        return UnbundleGlyph(num_fields=num_fields)


# cpdArith operation -> Boolean-context translation. Same mapping codegen
# applies in ``codegen/nodes/compound.py::generate_compound_arith`` — a
# Boolean compound-arith's "add" is a logical OR and "multiply" is a
# logical AND, not the raw arithmetic operator.
_CPD_ARITH_BOOLEAN_OP = {"add": "or", "multiply": "and"}


def _cpd_arith_boolean(node: PrimitiveNode) -> bool:
    """Whether ``node`` (a cpdArith primitive) operates on Booleans — true if
    its output OR any input terminal carries a Boolean type. Mirrors
    ``codegen/nodes/compound.py::_is_boolean``/its use in
    ``generate_compound_arith``, so the glyph and the generated code agree."""
    return any(
        t.lv_type is not None and is_boolean_type_name(t.lv_type.underlying_type)
        for t in node.terminals
    )


def _cpd_arith_operation(node: PrimitiveNode) -> str:
    """The operator symbol key to feed ``CompoundArithGlyph`` for a cpdArith
    node: ``node.operation`` translated to its Boolean-context equivalent
    (add->or, multiply->and) when the node's terminals are Boolean."""
    operation = node.operation or "add"
    if _cpd_arith_boolean(node):
        return _CPD_ARITH_BOOLEAN_OP.get(operation, operation)
    return operation


def _enum_const_name(lv_type: LVType | None, raw: object) -> str:
    """An enum/ring constant's item NAME for its stored value, or the raw value
    as text when the members aren't known (or the value is out of range). The
    type already tells us it's an enum — show the string, not the ordinal."""
    text = str(raw) if raw is not None else ""
    values = getattr(lv_type, "values", None)
    if not values or raw is None:
        return text
    try:
        idx = int(str(raw))
    except (ValueError, TypeError):
        return text
    return next((name for name, ev in values.items() if ev.value == idx), text)


def _leaf_const_glyph(
    lv_type: LVType | None,
    raw: object,
    display_format: str | None = None,
    refnum_expanded: bool = False,
    refnum_payload: RefnumPayload | None = None,
) -> Glyph:
    """One non-cluster constant's glyph, from its type + raw value. Shared by
    top-level constants and by each field of a composed cluster constant.

    ``display_format`` is the constant's own DCO-provided printf-style
    numeric display-format string (top-level constants only for now — a
    cluster constant's individual FIELDS carry their own format too, but
    extracting those isn't implemented, so field callers pass None and get
    the default decimal display; see ``ParsedConstant.display_format``).

    ``refnum_expanded`` is the heap's own recorded expanded/compact
    display state for a data-typed refnum (``layout.ClusterFieldGeom.
    refnum_expanded`` / ``Layout.refnum_expanded`` — never inferred here from
    size). ``refnum_payload`` is that refnum's registered CLUSTER payload's
    real placement + geometry (``layout.ClusterFieldGeom.refnum_payload`` /
    ``Layout.refnum_payload``) — consulted only when ``refnum_expanded``."""
    fam = type_family(lv_type)
    if fam == "variant":
        return VariantGlyph()
    if fam == "bool":
        return BooleanConstantGlyph(_bool_value(raw))
    color = wire_style(lv_type).color
    if fam == "enum":
        # We know the type is an enum: show the item-name string, keeping the
        # enum/numeric wire color the box already uses (wire_int). An unset
        # cluster field (raw None) is the first item (ordinal 0), not "None".
        name = _enum_const_name(lv_type, 0 if raw is None else raw)
        return ConstantGlyph(name, color)
    if numeric_repr(lv_type) is not None:
        # An unset numeric cluster field shows its default 0, never "None".
        value_raw = 0 if raw is None else raw
        value = _format_numeric_const(
            lv_type, value_raw, display_format
        ) or _format_const(value_raw)
    elif fam == "string":
        # Show the bare text (quotes/escapes are a codegen artifact); an unset
        # field is genuinely empty (an empty string control), drawn below.
        value = string_const_display(raw) if raw is not None else ""
    elif fam == "path":
        # A path control is visually identifiable even when unset — a
        # folder mark, never a featureless colored rectangle.
        return PathGlyph(string_const_display(raw) if raw is not None else "", color)
    elif fam == "timestamp":
        # A Timestamp constant (heap ddo class "absTime", graph
        # underlying_type "MeasureData" with measure_flavor "TimeStamp" —
        # verified against GTR's "StartTestTime" field; ``fam`` is
        # ``type_family``'s own single source of truth for this, the SAME
        # bucket ``wire_style`` already keyed ``color`` off two lines up)
        # used to draw a bare "0.0" (a float) for an unset field — reads as
        # a number, not a Timestamp control. See ``_timestamp_const_glyph``.
        return _timestamp_const_glyph(raw, color)
    elif lv_type is not None and lv_type.underlying_type == "Refnum":
        # A CLASS/LVObject refnum (``classname`` set) is a class instance,
        # never a "refnum" in LabVIEW's own visual sense (no dog-ear, no
        # kind symbol) — LabVIEW draws a class as a CUBE (issue #45's
        # class-field bug: this used to be bare "LabVIEW Object"/class-name
        # TEXT). Keyed on ``classname``, NOT the "refnum" family — a class
        # refnum has fam=="unknown" (type_family reserves "refnum" for
        # GENERIC refs, whose wire is reference-green; a class carries its
        # OWN pen — see style.wire_style).
        if lv_type.classname:
            return ClassGlyph(lv_type_label(lv_type), color)
        # EVERY generic refnum (queue / notifier / user event / menu / VI-
        # Server / control ref / …) reads as a refnum — LabVIEW's own visual
        # grammar for "this is a reference": a dog-ear frame + a kind symbol
        # (from ``ref_type``) + a TERMINAL showing the registered payload's
        # TYPE. A refnum's payload is a TYPE, never editable data — the
        # payload only ever appears as real VALUES elsewhere (e.g. an Event
        # Structure's own data node), so the terminal NEVER draws value
        # glyphs (F/0/testPass) directly as a field's own value.
        terminal: Glyph | None = None
        terminal_rect: tuple[float, float, float, float] | None = None
        if lv_type.element_type is not None:
            payload_fam = type_family(lv_type.element_type)
            if (
                refnum_expanded
                and refnum_payload is not None
                and lv_type.element_type.fields
                and payload_fam in ("cluster", "error_cluster")
            ):
                # EXPANDED (the heap's OWN recorded display state — see
                # ClusterFieldGeom.refnum_expanded): the payload cluster's
                # own REAL per-field elements (recursed through the SAME
                # composer a genuine nested cluster field uses), at their
                # real heap placement within this refnum's box
                # (ClusterFieldGeom.refnum_payload) — dimmed (a TYPE
                # display, not real data), never flattened "name: TYPE" text.
                terminal = DimmedGlyph(
                    _cluster_value_glyph(
                        lv_type.element_type,
                        None,
                        payload_fam == "error_cluster",
                        refnum_payload.geom,
                    )
                )
                terminal_rect = refnum_payload.offset
            else:
                # COMPACT: a small type-mnemonic badge for the registered
                # payload (verified against reference renders of a User
                # Event and a Queue control). A cluster payload has no
                # single-token mnemonic (see ``type_repr``), so its badge is
                # an empty box in the payload's own wire color.
                terminal = TypeTerminalGlyph(
                    type_repr(lv_type.element_type),
                    wire_style(lv_type.element_type).color,
                )
        return RefnumGlyph(
            lv_type.ref_type, color, terminal=terminal, terminal_rect=terminal_rect
        )
    else:
        value = str(raw) if raw is not None else ""
    # An empty/unset string is just EMPTY — an empty string control, not a
    # watermark. (Its type is identified elsewhere: the string wire color and
    # the context-help field/type listing, never fake "abc" text in the box.)
    # String constants word-wrap to fill their (already content-sized) box.
    return ConstantGlyph(value or "", color, multiline=fam == "string")


def _cluster_field_values(value: object) -> dict[str, object]:
    """A cluster constant's field values as a dict. The graph stores the value
    as its Python ``repr`` string (e.g. ``"{'status': True, 'code': 17}"``); parse
    it back the same way ``graph.describe`` does (``ast.literal_eval``)."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        # The repr can carry non-literal tokens like ``Variant()`` for a variant
        # field, which ast.literal_eval rejects — dropping the WHOLE dict and
        # blanking every field. Neutralize those to None (a variant field draws
        # from its TYPE anyway) so the other fields still parse.
        for candidate in (value, re.sub(r"\b[A-Z]\w*\(\)", "None", value)):
            try:
                parsed = ast.literal_eval(candidate)
            except (ValueError, SyntaxError):
                continue
            if isinstance(parsed, dict):
                return parsed
    return {}


def _cluster_value_glyph(
    lv_type: LVType,
    value: object,
    is_error: bool,
    cluster_geom: ClusterGeom | None = None,
    collapsed: bool = False,
) -> Glyph:
    """Compose ONE cluster-typed value's glyph from its fields' own glyphs —
    shared by a top-level cluster CONSTANT (``_cluster_const_glyph``) and an
    array's cluster-typed ELEMENT (``_element_glyph``), so both draw a
    NESTED cluster field the same way: a field whose OWN type IS a cluster
    (``fam in ("cluster", "error_cluster")``) recurses into this SAME
    function (never flattened to raw text), carrying that field's own
    ``ClusterFieldGeom.nested`` as ITS ``cluster_geom`` — a true box-in-box,
    drawn recursively by ``ClusterConstantGlyph`` (each level fits its own
    geometry into whatever rect its PARENT gives it).

    A field whose type is something ELSE (a ``refnum``) that happens to
    carry a registered payload TYPE — e.g. a User Event refnum's event-data
    cluster — is NOT recursed HERE: a refnum's payload is a TYPE, not a
    value, so it's never drawn as an editable nested cluster (F/0/testPass
    value glyphs) regardless of whether the heap draws that refnum compact
    (a dog-ear + kind symbol + type-mnemonic badge) or EXPANDED (the
    payload's own REAL per-field elements, dimmed, at their real heap
    placement — LabVIEW records BOTH as genuine per-field states, see
    ``ClusterFieldGeom.refnum_expanded``/``refnum_payload``; neither is a
    value cluster). That's ``_leaf_const_glyph``'s job (see its ``Refnum``
    branch) — which, for an EXPANDED refnum, calls back into THIS function
    to compose the payload's own elements, so the two functions form one
    mutually-recursive element renderer keyed purely on type, not a
    per-field special case.

    ``cluster_geom`` is this cluster's real heap geometry (``None`` when the
    heap-geometry pass couldn't decode one) — the glyph falls back to its own
    small-box/uniform-row draw. ``collapsed`` only ever applies to a real
    top-level ConstantNode ("View As Icon"); a nested field or array element
    has no such flag and always draws expanded."""
    fields = lv_type.fields or []
    values = _cluster_field_values(value)
    geom_by_name = {g.name: g for g in cluster_geom.fields} if cluster_geom else {}
    composed = []
    keys = unique_names(f.name for f in fields)
    for f, key in zip(fields, keys):
        field_value = values.get(key)
        field_fam = type_family(f.type)
        if field_fam in ("cluster", "error_cluster") and f.type and f.type.fields:
            field_geom = geom_by_name.get(f.name)
            composed.append((
                f.name,
                _cluster_value_glyph(
                    f.type,
                    field_value,
                    field_fam == "error_cluster",
                    field_geom.nested if field_geom else None,
                ),
            ))
        elif field_fam == "array":
            # An array-typed FIELD used to fall through to the generic leaf
            # glyph (no array case there) and draw a blank box — real
            # indexed element cells + a real default element now, same as a
            # top-level array constant. No per-field element geometry is
            # extracted for a NESTED array field, so this draws at the
            # synthetic fixed row height (ArrayConstantGlyph's documented
            # fallback), and its index-control click targets aren't
            # uniquely scoped (no owning node uid available at this level) —
            # a visual completeness fix, not new interactivity.
            composed.append((
                f.name, _array_value_glyph(f.type, field_value, "")
            ))
        else:
            field_geom = geom_by_name.get(f.name)
            composed.append((
                f.name,
                _leaf_const_glyph(
                    f.type,
                    field_value,
                    refnum_expanded=field_geom.refnum_expanded if field_geom else False,
                    refnum_payload=field_geom.refnum_payload if field_geom else None,
                ),
            ))
    summary = "\n".join(
        f"{f.name}: {_field_summary_value(f.type, values.get(key))}"
        for f, key in zip(fields, keys)
    )
    return ClusterConstantGlyph(
        tuple(composed),
        is_error=is_error,
        collapsed=collapsed,
        value_summary=summary,
        border_color=wire_style(lv_type).color,
        cluster_geom=cluster_geom,
    )


def _cluster_const_glyph(
    node: ConstantNode,
    is_error: bool,
    cluster_geom: ClusterGeom | None = None,
) -> Glyph | None:
    """Compose a cluster constant from its fields' own leaf glyphs. None when
    the cluster type carries no field info (nothing to compose from).
    ``cluster_geom`` is the constant's real heap geometry, when the heap
    carried a decodable ``paneHierarchy`` — None for anything else, and the
    glyph falls back to its own small-box/uniform-row draw."""
    lv_type = node.lv_type
    if lv_type is None or not lv_type.fields:
        return None
    return _cluster_value_glyph(
        lv_type, node.value, is_error, cluster_geom, node.collapsed
    )


def _array_const_values(value: object) -> list[object]:
    """An array constant's values as a Python list, one per entry of the first
    dimension. The graph stores the value as its ``repr`` string (``"[0, 0, 1,
    ...]"`` / ``"['a', 'b']"``); parse it back with ``ast.literal_eval`` the same
    way the cluster path does. The glyph draws one cell per entry, so a
    multi-dimensional array's entry (a row, as a nested list) is drawn as its
    first element."""
    if isinstance(value, (list, tuple)):
        return [leading_element(v) for v in value]
    if isinstance(value, str) and value:
        try:
            parsed = ast.literal_eval(value)
        except (ValueError, SyntaxError):
            return []
        if isinstance(parsed, (list, tuple)):
            return [leading_element(v) for v in parsed]
    return []


def _element_glyph(
    element_type: LVType | None,
    value: object,
    cluster_geom: ClusterGeom | None = None,
) -> Glyph:
    """One array element's glyph, from the element TYPE + its value. A cluster
    element composes its fields — recursing into any NESTED cluster field the
    same way a top-level cluster constant does (``_cluster_value_glyph``), so
    an array of clusters draws each cluster (and its own nested clusters) as
    real box-in-box geometry, not flattened text; anything else is a leaf
    constant glyph. ``cluster_geom`` is the element's real heap geometry
    (shared by every element — arrays are homogeneous), when known."""
    fam = type_family(element_type)
    if fam in ("cluster", "error_cluster") and element_type and element_type.fields:
        return _cluster_value_glyph(
            element_type, value, fam == "error_cluster", cluster_geom
        )
    return _leaf_const_glyph(element_type, value)


def _array_value_glyph(
    lv_type: LVType | None,
    raw: object,
    struct_uid: str,
    cluster_geom: ClusterGeom | None = None,
    viewport_local: Rect | None = None,
    scrollbar_local: Rect | None = None,
    native_size: tuple[float, float] | None = None,
    show_index: bool = True,
) -> Glyph:
    """Compose an array-typed VALUE's glyph: one element glyph per value
    (from the element type), drawn by :class:`ArrayConstantGlyph` as an
    indexed, scrollable column of cells — never the raw ``[…]`` list repr
    and never a blank box. Shared by a top-level array CONSTANT
    (``_array_const_glyph``) and a cluster FIELD whose own type is an array
    (``_cluster_value_glyph`` — an array field used to fall through to the
    generic leaf glyph, which has no array case, and drew an empty box).
    ``cluster_geom`` is the element's real heap geometry when it's a cluster
    (None otherwise, or when unavailable — e.g. a nested array field, whose
    element geometry the layout pass doesn't extract); the array glyph then
    draws every visible row at that fixed REAL size instead of a synthetic
    fixed row height.

    ``default_element`` is ALWAYS built from the element TYPE at its type
    default (``value=None``) — even when the array has ZERO elements —
    exactly the same "unset" convention ``_leaf_const_glyph``/
    ``_cluster_value_glyph`` already use for an unset scalar or cluster
    field. LabVIEW shows a DISABLED default-valued element for every unset
    row (an empty array shows one at index 0), never a blank rect."""
    element_type = lv_type.element_type if lv_type is not None else None
    values = _array_const_values(raw)
    elements = tuple(_element_glyph(element_type, v, cluster_geom) for v in values)
    default_element = _element_glyph(element_type, None, cluster_geom)
    return ArrayConstantGlyph(
        elements=elements,
        element_color=wire_style(lv_type).color,
        struct_uid=struct_uid,
        dimensions=(lv_type.dimensions if lv_type is not None else 1) or 1,
        cell_w=cluster_geom.width if cluster_geom is not None else None,
        cell_h=cluster_geom.height if cluster_geom is not None else None,
        default_element=default_element,
        viewport_local=viewport_local,
        scrollbar_local=scrollbar_local,
        native_size=native_size,
        show_index=show_index,
    )


def _array_const_glyph(
    node: ConstantNode,
    cluster_geom: ClusterGeom | None = None,
    viewport_local: Rect | None = None,
    scrollbar_local: Rect | None = None,
    native_size: tuple[float, float] | None = None,
    show_index: bool = True,
) -> Glyph:
    """A top-level array CONSTANT's glyph — see ``_array_value_glyph``."""
    raw = node.raw_value if node.value is None else node.value
    return _array_value_glyph(
        node.lv_type,
        raw,
        node.id,
        cluster_geom,
        viewport_local,
        scrollbar_local,
        native_size,
        show_index,
    )


def _element_count(value: object) -> int:
    """How many elements an array value holds: every entry of a
    multi-dimensional array's nested lists."""
    if isinstance(value, (list, tuple)):
        return sum(_element_count(v) for v in value)
    return 1


def _field_summary_value(lv_type: LVType | None, raw: object) -> str:
    """A cluster field's value as short text for the hover tooltip — mirrors
    what ``_leaf_const_glyph`` draws (type defaults for an unset field)."""
    fam = type_family(lv_type)
    if fam == "bool":
        return "True" if _bool_value(raw) else "False"
    if fam == "variant":
        return "Variant"
    if fam == "enum":
        return _enum_const_name(lv_type, 0 if raw is None else raw)
    if numeric_repr(lv_type) is not None:
        return _format_const(0 if raw is None else raw)
    if fam == "string":
        return string_const_display(raw) if raw is not None else ""
    if fam in ("cluster", "error_cluster") and lv_type and lv_type.fields:
        # Recurse so a nested cluster reads as LABELED sub-fields
        # ``{Idle State: False}`` in the hover, not a raw Python dict
        # ``{'Idle State': False}``.
        vals = _cluster_field_values(raw)
        inner = ", ".join(
            f"{f.name}: {_field_summary_value(f.type, vals.get(key))}"
            for f, key in zip(
                lv_type.fields, unique_names(f.name for f in lv_type.fields)
            )
        )
        return "{" + inner + "}"
    if fam == "array" and isinstance(raw, (list, tuple)):
        count = _element_count(raw)
        return f"[{count} element{'s' if count != 1 else ''}]"
    return str(raw) if raw is not None else ""


class GeneratedGlyphResolver:
    """Code-drawn built-ins — migrated from the old ``draw.py`` dispatch
    dict. This is where "adding a visual" still means writing a branch,
    reserved for shapes that are cheap to describe procedurally and don't
    warrant a hand-authored SVG asset (arithmetic triangles, brackets)."""

    def resolve(self, node: AnyGraphNode, ctx: GlyphContext) -> Glyph | None:
        if isinstance(node, LabelNode):
            return LabelGlyph(text=node.text, bg_color=node.bg_color)
        if isinstance(node, PrimitiveNode):
            return self._primitive_glyph(node, ctx)
        if isinstance(node, VINode):
            # No custom icon: draw the VI name wrapped inside the box (up to 4
            # lines), LabVIEW's default no-icon subVI look — see WrappedBoxGlyph.
            return WrappedBoxGlyph(node.name or "")
        if isinstance(node, ConstantNode):
            if isinstance(node, StaticVIReferenceNode):
                # A Static VI Reference shows the VI's name in a plain constant box.
                return _leaf_const_glyph(None, node.value)
            fam = type_family(node.lv_type)
            if fam in ("cluster", "error_cluster"):
                raw_uid = node.id.removeprefix(f"{ctx.vi_name}::")
                composed = _cluster_const_glyph(
                    node,
                    is_error=fam == "error_cluster",
                    cluster_geom=ctx.cluster_field_geom.get(raw_uid),
                )
                if composed is not None:
                    return composed
                # No field info to compose from: an error cluster keeps its
                # schematic; any other cluster draws the generic cluster ICON
                # (never the raw dict/list value repr).
                if fam == "error_cluster":
                    return ErrorClusterGlyph()
                return ClusterConstantGlyph(
                    fields=(), border_color=wire_style(node.lv_type).color
                )
            if fam == "array":
                raw_uid = node.id.removeprefix(f"{ctx.vi_name}::")
                return _array_const_glyph(
                    node,
                    ctx.array_element_cluster.get(raw_uid),
                    ctx.array_viewport.get(raw_uid),
                    ctx.array_scrollbar.get(raw_uid),
                    ctx.array_native_size.get(raw_uid),
                    not ctx.array_index_hidden.get(raw_uid, True),
                )
            # Prefer the codepage-decoded display form (readable CJK/localized
            # text) over the byte-faithful latin-1 codegen value; display_value
            # is set only for string constants.
            raw = node.raw_value if node.value is None else node.value
            if node.display_value is not None:
                raw = node.display_value
            raw_uid = node.id.removeprefix(f"{ctx.vi_name}::")
            return _leaf_const_glyph(
                node.lv_type,
                raw,
                node.display_format,
                refnum_expanded=raw_uid in ctx.refnum_expanded,
                refnum_payload=ctx.refnum_payload.get(raw_uid),
            )
        if isinstance(node, FormulaNode):
            if node.node_type == NODE_CLASS_EXPRESSION:
                # An Expression Node is a one-line box, too short for the
                # Formula Node's padding.
                return FormulaNodeGlyph(node.script or "", pad=_EXPRESSION_PAD)
            return FormulaNodeGlyph(node.script or "")
        if isinstance(node, GlobalVariableNode):
            # A Global Variable: the control's NAME in the local-variable box,
            # marked by a globe, bordered in the control's DATA-TYPE color.
            lv_type = next(
                (t.lv_type for t in node.terminals if t.lv_type is not None), None
            )
            return GlobalVariableGlyph(
                node.control_name,
                is_write=node.is_write,
                border_color=wire_style(lv_type).color if lv_type is not None else None,
            )
        if isinstance(node, LocalVariableNode):
            # LabVIEW's Local Variable glyph: the referenced control's NAME in a
            # box marked by a ▶ badge (so it's not mistaken for a constant box),
            # bold-bordered in the referenced control's DATA-TYPE wire color
            # (boolean green, string pink, ...) — LabVIEW type-colors a local
            # variable's border. The type comes off its own terminal.
            lv_type = next(
                (t.lv_type for t in node.terminals if t.lv_type is not None), None
            )
            border = wire_style(lv_type).color if lv_type is not None else None
            # A control-reference constant is modeled as a LocalVariableNode for
            # codegen (it resolves to the referenced FP variable), but it is NOT
            # a local variable: it emits a control REFERENCE (a refnum). LabVIEW
            # type-colors the constant's box by the CONTROL it references (its
            # own OUTPUT wire is the refnum reference wire) — so border/text take
            # the referenced control's data-type color, resolved from the FP
            # terminal the reference points at.
            if node.node_type == "ctlRefConst":
                ref_term = (
                    ctx.graph.get_terminal(node.control_terminal_id)
                    if node.control_terminal_id
                    else None
                )
                ref_type = ref_term.lv_type if ref_term is not None else None
                type_color = (
                    wire_style(ref_type).color if ref_type is not None else border
                )
                return ControlRefConstGlyph(
                    name=node.control_name or node.name or "Control Reference",
                    type_text=type_repr(ref_type),
                    type_color=type_color,
                )
            return LocalVariableGlyph(
                node.control_name or node.name or "Local Variable",
                is_write=node.is_write,
                border_color=border,
            )
        return None

    @staticmethod
    def _primitive_glyph(node: PrimitiveNode, ctx: GlyphContext) -> Glyph:
        if node.node_type == "cpdArith":
            num_inputs = sum(1 for t in node.terminals if t.direction == "input")
            return CompoundArithGlyph(
                _cpd_arith_operation(node),
                num_inputs=max(1, num_inputs),
            )
        sym = _by_prim_id(_ARITH_SYMBOL, node)
        if sym:
            return ArithGlyph(sym)
        # Unresolved primitive: show a compact "#<prim_id>" rather than the
        # verbose "unknown_primitive_N" placeholder (the hover still lists the
        # terminals we do know). Display-only — node.name is left for codegen.
        if node.prim_id is not None and (
            node.name == f"unknown_primitive_{node.prim_id}"
        ):
            return WrappedBoxGlyph(
                f"#{node.prim_id}",
                "prim_fill",
                "prim_stroke",
                1.0,
                text_attr="prim_text",
            )
        # No icon yet: wrap the primitive's name inside the box (up to 4 lines,
        # adaptive font) — same treatment as an icon-less subVI.
        catalog = ctx.graph.primitive_catalog
        label = node.name or "?"
        if node.node_type and is_unhandled_class(node.node_type, catalog):
            # A class lvkit does not convert is named as the run's catalog names
            # it, the stored class when it has no name.
            label = get_display_name(node.node_type, catalog)
        return WrappedBoxGlyph(
            label,
            "prim_fill",
            "prim_stroke",
            1.0,
            text_attr="prim_text",
        )


class FallbackBoxResolver:
    """The labeled box. ALWAYS returns a ``Glyph`` — resolution can't fail."""

    def resolve(self, node: AnyGraphNode, ctx: GlyphContext) -> Glyph:
        label = (
            node.name
            or (get_display_name(node.node_type) if node.node_type else None)
            or "?"
        )
        return WrappedBoxGlyph(
            label,
            "prim_fill",
            "prim_stroke",
            1.0,
            text_attr="prim_text",
        )


# The registration point: an ordered list, tried in order, first hit wins.
# Add a resolver here to extend the mechanism; add an icon/asset/JSON entry
# to extend WITHOUT touching this list at all.
_RESOLVERS: list[NodeGlyphResolver] = [
    # Clean-room ORIGINAL glyphs win over every NI-derived asset (roadmap #14):
    # it returns None for any primitive it hasn't migrated, so un-migrated prims
    # still fall through to the icon resolvers below and never regress.
    OriginalGlyphResolver(),
    ExtractedIconResolver(),
    JsonGlyphResolver(),
    GeneratedGlyphResolver(),
    FallbackBoxResolver(),
]


def resolve_glyph(node: AnyGraphNode, ctx: GlyphContext) -> Glyph:
    """Resolve ``node``'s visual via the ordered resolver chain.

    Always returns a ``Glyph`` — the last resolver (``FallbackBoxResolver``)
    never returns ``None``.
    """
    for resolver in _RESOLVERS:
        glyph = resolver.resolve(node, ctx)
        if glyph is not None:
            return glyph
    raise AssertionError("FallbackBoxResolver must always return a Glyph")
