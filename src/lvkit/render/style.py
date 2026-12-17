"""Rendering theme: colors and wire styling.

All colors live on one ``Theme`` object so dark-mode/doc theming is a single
swap, not a cross-cutting edit. ``wire_style()`` is the one place that maps a
wire's LabVIEW type to a color/width — it branches on the SOURCE terminal's
``LVType`` (a wire carries no type of its own; see ``graph/models.py::Wire``).
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass
from itertools import groupby

from lvkit.lv_type_codes import (
    COMPLEX_TYPE_NAMES,
    INTEGER_TYPE_NAMES,
    REAL_FLOAT_TYPE_NAMES,
    is_boolean_type_name,
    is_string_type_name,
)

from ..models import (
    _NUMERIC_TYPE_DESCRIPTOR,
    LVType,
    LVTypeKind,
    WireLineStyle,
    WireStyle,
    _is_error_cluster,
)
from ..refnum_kinds import refnum_head
from ..timestamp_value import TIMESTAMP_FLAVOR

# LabVIEW help/description strings carry rich-text tags (<B>..</B>, <BR>, ...).
_HELP_TAG_RE = re.compile(r"<[^>]+>")


def clean_help_text(text: str | None) -> str | None:
    """Plain-text a LabVIEW help/description string for display: strip its
    rich-text tags (``<B>..</B>``, ``<BR>``, ...) and collapse whitespace/
    newlines. Returns None for empty-or-whitespace-only text so a panel draws
    no blank description line. Shared by every surface that shows a VI/node
    description (the block-diagram hover panel AND the connector-pane aside),
    so the same text reads identically whichever panel presents it."""
    if not text:
        return None
    return " ".join(_HELP_TAG_RE.sub(" ", text).split()) or None


@dataclass(frozen=True)
class Theme:
    """The renderer's full color palette."""

    canvas: str = "#ffffff"
    struct_border: str = "#1e1e1e"  # loop/structure border (near-black, per GT)
    while_border: str = "#808080"  # While loop's thick grey border (per GT)
    prim_fill: str = "#fff6d8"
    prim_stroke: str = "#b07d10"
    prim_text: str = "#1a1a1a"  # label text on prim_fill (Arith/Bundle/…)
    # An FPGA Interface XNode's own distinct chrome (#107 follow-up) — LabVIEW
    # draws these in magenta/purple on a WHITE body, never the tan prim_fill
    # (verified against a reference screenshot: FPGA_v1.vi's "Antenna Status"/
    # "Raw data to RT" nodes, header fill #efb8ff, border/divider #9f008e, row
    # background white).
    xnode_fill: str = "#ffffff"  # row background (never prim_fill's tan)
    xnode_header_fill: str = "#efb8ff"  # header band fill
    xnode_stroke: str = "#9f008e"  # border + row dividers
    # A Timed Loop's light-blue band outside its grey border and its data nodes'
    # blue chrome (colours measured from NI's public Timed Loop page image,
    # loc_eps_timedloopframesnodes.gif).
    timed_band: str = "#bfdff6"
    timed_node_stroke: str = "#39438c"
    # An Error Ring (colours measured from NI's public Error Ring page image,
    # loc_ErrorRing.gif): the border, the dropdown arrow, and lvkit's own
    # error / warning / call-chain toggle marks.
    error_ring_stroke: str = "#b4ab00"
    error_ring_arrow: str = "#a57b39"
    error_ring_error: str = "#e00000"
    error_ring_warning: str = "#e8b400"
    error_ring_mark: str = "#ffffff"  # the mark drawn on a toggle
    error_ring_chain: str = "#5d6677"
    # A Call Library Function Node (colours measured from LabVIEW's own node
    # pixels): the top band is orange when the node runs in the UI thread. The
    # any-thread yellow is LabVIEW's pale-yellow primitive fill, measured on a
    # primitive -- no any-thread Call Library Function Node was available to
    # measure.
    ext_func_ui_fill: str = "#ffad00"
    ext_func_any_fill: str = "#ffffcc"
    ext_func_line: str = "#000000"  # border, row lines, divider, mark
    ext_func_cell: str = "#ffffff"  # a cell with a terminal
    ext_func_empty_cell: str = "#cecece"  # a cell without one
    term_fill: str = "#fff3e2"
    const_fill: str = "#ffffff"  # numeric/string constant box background
    const_text: str = "#1a1a1a"  # label text on const_fill
    loop_term: str = "#1f3fbf"  # N / i border terminal
    loop_term_fill: str = "#ffffcc"  # pale-yellow fill of the N/i box (per GT)
    loop_term_text: str = "#1f3fbf"  # "N"/"i" glyph text — integer blue (I32)
    cond_stop: str = "#c62828"  # while-loop cond terminal: Stop-if-True
    cond_continue: str = "#2e7d32"  # while-loop cond terminal: Continue-if-True
    subvi_fill: str = "#eef0e6"
    subvi_stroke: str = "#7a7d63"
    subvi_text: str = "#1a1a1a"  # wrapped subVI name text on subvi_fill
    # White, per the real reference image -- stands out against ANY structure
    # body color (never tinted to match it, even when bg_color is set).
    case_bar_fill: str = "#ffffff"
    case_bar_text: str = "#4a4636"
    # A flat sequence's own film-strip grey -- the inter-frame divider band
    # and the rail band's own fill, per the real reference image (a
    # light-grey band, thin black outline for the divider; the SAME grey
    # with a row of punched holes -- filled with ``canvas`` -- for the
    # top/bottom rails).
    film_rail_fill: str = "#c8c8c8"
    case_no_error_border: str = "#2e9e3f"  # green — error-cluster "No Error" frame
    case_error_border: str = "#d32f2f"  # red — error-cluster "Error" frame
    # Event Structure border — a distinct warm amber/gold (LabVIEW's own
    # diagonal-hatch border uses a similar tan hue): a WIDE filled BAND (not
    # a thin dashed line) between the structure's outer heap bounds and its
    # inset inner content, mirroring LabVIEW's own hatched border margin
    # (see glyphs/structures/event.py::EventGlyph). ``event_border`` is the thin
    # edge-line color (outer + inner rule); ``event_band`` is the band's
    # light-yellow fill.
    event_border: str = "#b8860b"
    event_band: str = "#fdf6cf"
    # Translucent wash painted over a DISABLED subdiagram of a Diagram/
    # Conditional Disable structure (every frame except the enabled one), so
    # its greyed-out contents read as inactive — matches LabVIEW. Applied at
    # ~0.5 group opacity (see draw_scene); this is the solid grey it washes to.
    disabled_mask: str = "#9a9a9a"
    selector_stroke: str = "#5a8f3a"
    selector_text: str = "#3f6b28"
    sr_stroke: str = "#555555"
    tunnel_border: str = "#4a4a3a"  # dark-olive border of tunnel/index boxes
    coercion_dot: str = "#e01f1f"  # red coercion-dot fill (per LabVIEW)
    fp_panel: str = "#e2e2e2"  # grey inner panel of an FP control/indicator
    fp_value_fill: str = "#ffffff"  # recessed numeric value cell
    fp_value_text: str = "#333333"
    fp_index_fill: str = "#c8c8c8"  # array index-display cell
    localvar_fill: str = "#ffffff"  # local-variable box background
    localvar_stroke: str = "#4a4a3a"  # local-variable box border
    localvar_text: str = "#1a1a1a"  # wrapped local-var name text on localvar_fill
    text: str = "#1a1a1a"  # default/canvas label text (node names, FP names, …)
    # Secondary/muted text on the connector-help panel (panel bg = ``canvas``) —
    # paired with the panel's type-annotation text specifically (smaller,
    # lighter than the terminal name beside it).
    pane_type_text: str = "#777777"

    # Wire colors by LabVIEW type family.
    wire_float: str = "#e8821e"  # orange — DBL/float (also the P0 default)
    wire_int: str = "#1f3fbf"  # blue — integers, enums, rings
    wire_bool: str = "#4a9c3e"  # green — boolean
    wire_string: str = "#e05fa0"  # pink — string
    wire_path: str = "#1f8a8a"  # teal — path
    wire_cluster: str = "#8a5a2b"  # brown — all-numeric (fixed-size) clusters
    # pink — a mixed/"common" cluster (any string/array/refnum/... field). Same
    # NI pink family as the string wire; a mixed cluster reads pink in LabVIEW.
    wire_cluster_mixed: str = "#e05fa0"
    # dark teal — refnums (VI refs, driver/DAQ/VISA sessions, queues, notifiers,
    # controls). LabVIEW's generic "Refnum Wire" user-color default is
    # 0x00007F7F (per the LabVIEW Wiki Color reference) — a dark teal, NOT green.
    # Sits near ``wire_path`` (also teal) as it does in LabVIEW itself.
    wire_refnum: str = "#007f7f"
    # A refnum control's TYPE-TERMINAL chrome (the small badge showing the
    # registered payload's mnemonic, e.g. "abc"/"OBJ") — a DASHED
    # magenta/pink border, verified directly against the maintainer's
    # reference images (57/58/59): both a string payload ("abc") and a
    # class payload ("OBJ") draw the SAME dashed pink box, so this is fixed
    # chrome, not colored by the payload's own wire color.
    refnum_terminal_border: str = "#e05fa0"
    wire_error: str = "#a88d1e"  # mustard/dark-yellow — error clusters (LV 8.2+)
    wire_variant: str = "#840984"  # purple — Variant (NI rgb(132,9,132))
    # dark red-brown — Timestamp (MeasureData/TimeStamp). Heap-recorded: the
    # ``absTime`` control's own ``cosm`` border ``fgColor`` is ``00893000``,
    # identical across two independent corpus instances (GTR's
    # "StartTestTime" and TestResult's "startTest.vi"); confirmed by the
    # maintainer's reference images #73/#75, whose timestamp constant boxes
    # and wire/terminal both draw in this same dark red-brown.
    wire_timestamp: str = "#893000"
    # Unresolved / unknown-type wires — a DISTINCT dark grey, NOT the float
    # orange. A wire with no resolved type is a type-propagation BUG; colouring
    # it like a DBL float hid every such gap. Dark grey makes them stand out so
    # the real type-propagation scope is visible instead of masquerading as float.
    wire_default: str = "#555555"
    # Half-width (per side) of the canvas-colored casing drawn under each wire.
    # A background "moat" that separates a wire from its neighbours and, because
    # casing is painted per-NET (all casings then all colors, net by net), the
    # NEXT net's casing punches a gap in the PRIOR net's color at an orthogonal
    # crossing — so a crossing reads as one wire passing OVER the other, not a
    # solid `+`. Same-net branches share a solid trunk (their casings never
    # punch each other, since a net draws all its own casing before its color).
    wire_casing: float = 1.1


DEFAULT_THEME = Theme()


def css_var_theme(base: Theme = DEFAULT_THEME) -> Theme:
    """A ``Theme`` where every HEX-COLOR field (a ``str`` starting with
    ``"#"``) is rewritten to ``var(--lv-<dashed-name>, <hex>)`` — e.g.
    ``prim_fill`` -> ``"var(--lv-prim-fill, #fff6d8)"``. Non-color fields
    (``wire_casing``, a float) pass through unchanged.

    This is SAMPLER-ONLY: ``DEFAULT_THEME`` itself stays raw hex (every
    existing render/test keeps its exact output), and only a page that also
    defines the matching ``--lv-*`` custom properties gets live recoloring.
    A standalone SVG with no such page CSS still renders correct LIGHT mode,
    since the hex value is the ``var()`` fallback.
    """
    overrides: dict[str, str] = {}
    for f in dataclasses.fields(base):
        value = getattr(base, f.name)
        if isinstance(value, str) and value.startswith("#"):
            var_name = "--lv-" + f.name.replace("_", "-")
            overrides[f.name] = f"var({var_name}, {value})"
    return dataclasses.replace(base, **overrides)


# Unified diagram line width (wires + structure borders), matched to the
# ground truth's ~1px scalar wire / structure-border weight.
_LINE_W = 1.2
# Extra stroke width per array dimension — an array wire is drawn markedly
# bolder than its scalar element (1D ~2.8px vs 1.2px), thicker still for 2D+.
_ARRAY_W_PER_DIM = 1.6

# Fill pattern for an UNRESOLVED class wire's default grey CHAIN. Any non-empty,
# UNIFORM 8-row pattern selects the chain preset (uniform -> chain, mixed rows ->
# diagonal; see render/composite.py); the exact bytes don't affect the drawn
# hollow-link chain, only chain-vs-diagonal selection.
_CLASS_CHAIN_PATTERN: tuple[int, ...] = (0xC3,) * 8
# Total/core widths for the default class chain — matched to what REAL class
# pens decode to across the corpus (edge ``Width`` 3.0, core 1.0; see
# structure._parse_wire_style / _pen_width), so an UNRESOLVED class wire is the
# same size as a resolved one, not the thin scalar ``_LINE_W``.
_CLASS_WIRE_W = 3.0
_CLASS_WIRE_CORE_W = 1.0

# LabVIEW data-type terminal text, exactly as the reference manual draws it
# (e.g. an orange `[DBL]` box for a DBL array — verified against the PDF).
# The numeric/Boolean/Path tokens are shared with ``LVType.type_descriptor()``'s
# faithful text label (see ``models._NUMERIC_TYPE_DESCRIPTOR``); String/Variant
# stay glyph-abbreviated here ("abc"/"Var") since this table drives compact
# terminal-icon text, not prose.
_TYPE_REPR = {
    **_NUMERIC_TYPE_DESCRIPTOR,
    "String": "abc",
    "Variant": "Var",
    "LVVariant": "Var",
}


_NUMERIC_TYPES = INTEGER_TYPE_NAMES | REAL_FLOAT_TYPE_NAMES | COMPLEX_TYPE_NAMES

# An enum/ring is stored as an unsigned integer (the UnitUInt8/16/32 codes
# 0x15/0x16/0x17) and coerces to/from numerics AS that integer — so it takes a
# coercion dot against a differently-represented numeric exactly like a plain
# uint would. Map the underlying unit token to the equivalent numeric token so
# ``numeric_repr`` compares an enum by its width.
_ENUM_UNIT_TO_NUMERIC = {
    "UnitUInt8": "NumUInt8",
    "UnitUInt16": "NumUInt16",
    "UnitUInt32": "NumUInt32",
}


def numeric_repr(lv_type: LVType | None) -> str | None:
    """The numeric representation of a type (recursing into array elements),
    or None if it isn't numeric. A LabVIEW coercion dot appears ONLY when two
    wired terminals differ in numeric representation (I32 vs DBL) — NOT for
    structural differences like array↔element at an auto-indexing tunnel.

    An enum/ring counts as its underlying unsigned integer (``UnitUInt16`` ->
    ``NumUInt16``): LabVIEW treats an enum as a special number, so wiring one to
    a differently-sized numeric (e.g. a U16 enum into an I32 ``Initialize Array``
    dimension-size input) coerces and draws a dot, just like a plain uint would
    (issue #33)."""
    if lv_type is None:
        return None
    if lv_type.kind == LVTypeKind.ARRAY:
        return numeric_repr(lv_type.element_type)
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        underlying = lv_type.underlying_type or ""
        # A ring built from the type map keeps that integer's own token
        # (``NumUInt16``), not a ``Unit*`` code -- it IS that numeric.
        if lv_type.kind == LVTypeKind.RING and underlying in _NUMERIC_TYPES:
            return underlying
        return _ENUM_UNIT_TO_NUMERIC.get(underlying)
    if (
        lv_type.kind == LVTypeKind.PRIMITIVE
        and lv_type.underlying_type in _NUMERIC_TYPES
    ):
        return lv_type.underlying_type
    return None


def type_repr(lv_type: LVType | None) -> str:
    """The LabVIEW data-type terminal text for an LVType.

    Array → the element repr wrapped in one bracket pair per dimension
    (`[DBL]`, `[[I32]]`); scalars → `DBL`/`I32`/`TF`/`abc`/…; cluster/None → "".
    """
    if lv_type is None:
        return ""
    if lv_type.kind == LVTypeKind.ARRAY:
        dims = lv_type.dimensions or 1
        inner = type_repr(lv_type.element_type) or "?"
        return "[" * dims + inner + "]" * dims
    if lv_type.kind == LVTypeKind.RING and lv_type.underlying_type in _NUMERIC_TYPES:
        # A ring built from the type map keeps its integer's token (``U16``),
        # the one it showed before its items were known.
        return _TYPE_REPR.get(lv_type.underlying_type or "", "")
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return "Enum"
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        return ""  # clusters have no single-token repr
    if lv_type.kind == LVTypeKind.PRIMITIVE:
        # A class/DVR object refnum draws "Class"; a plain refnum (queue, event,
        # control ref, …) draws "Ref". (The full class name is the LARGE-form
        # label — see ``lv_type_label`` in this module.)
        if lv_type.underlying_type == "Refnum":
            return "Class" if lv_type.classname else "Ref"
        if (
            lv_type.underlying_type == "MeasureData"
            and lv_type.measure_flavor == TIMESTAMP_FLAVOR
        ):
            # A Timestamp (task #66) — a clean-room-chosen 2-char mnemonic
            # (no NI-doc source found for a canonical short form), styled
            # like the other short tokens here (DBL/I32/TF/abc/…). Keyed on
            # measure_flavor, NOT a blanket "MeasureData" entry in
            # _TYPE_REPR, since that underlying_type also covers Waveform/
            # Digital Data, which must NOT show "TS".
            return "TS"
        return _TYPE_REPR.get(lv_type.underlying_type or "", "")
    return ""


def numeric_sample(lv_type: LVType | None) -> str | None:
    """LabVIEW's type-representative glyph shown inside a front-panel numeric/
    string terminal in icon view (e.g. a DBL numeric shows "1.23", an integer
    "123"). This is a deterministic TYPE->glyph mapping (LabVIEW chrome), not
    per-VI data — analogous to type_repr mapping DBL->"DBL". Returns None for
    types with no text glyph (e.g. Boolean, which LabVIEW draws as a button)."""
    if lv_type is None:
        return None
    if lv_type.kind == LVTypeKind.ARRAY:
        return numeric_sample(lv_type.element_type)
    ut = lv_type.underlying_type or ""
    if "Float" in ut or "Ext" in ut or "Complex" in ut:
        return "1+2i" if "Complex" in ut else "1.23"
    if "Int" in ut:
        return "123"
    if is_string_type_name(ut):
        return "abc"
    return None


# Coarse type-family buckets, shared by wire coloring AND front-panel
# terminal glyph selection (draw.py) so both stay driven by one table.
_FAMILY_COLOR = {
    "float": "wire_float",
    "int": "wire_int",
    "enum": "wire_int",
    "bool": "wire_bool",
    "string": "wire_string",
    "path": "wire_path",
    "cluster": "wire_cluster",
    "error_cluster": "wire_error",
    "variant": "wire_variant",
    "refnum": "wire_refnum",
    "timestamp": "wire_timestamp",
}


def _cluster_all_numeric(lv_type: LVType) -> bool:
    """True when every field of a cluster is numeric/boolean (or a nested cluster
    that is itself all-numeric) — a fixed-size "numeric cluster" (brown). False
    when any field is a string/array/refnum/variant/etc. (variable-size, pink).
    Fields unknown (None — resolved lazily elsewhere) -> True, keeping the prior
    brown default rather than guessing pink."""
    fields = lv_type.fields
    if not fields:
        return True
    return all(
        type_family(f.type) in ("int", "float", "bool", "enum", "cluster")
        for f in fields
    )


def type_family(lv_type: LVType | None) -> str:
    """Coarse family bucket for an LVType: "float", "int", "bool",
    "string", "path", "enum", "cluster", "error_cluster", "variant",
    "refnum", "timestamp", "array", or "unknown". The single source of truth
    for wire color and front-panel terminal glyph choice.
    """
    if lv_type is None:
        return "unknown"
    if lv_type.kind == LVTypeKind.ARRAY:
        return "array"
    if lv_type.kind in (LVTypeKind.ENUM, LVTypeKind.RING):
        return "enum"
    if lv_type.kind in (LVTypeKind.CLUSTER, LVTypeKind.TYPEDEF_REF):
        # One "cluster" family (so every cluster glyph/constant path keeps
        # working); brown-vs-pink is decided in ``wire_style`` from field
        # homogeneity, not by a separate family.
        return "error_cluster" if _is_error_cluster(lv_type) else "cluster"
    if lv_type.kind == LVTypeKind.PRIMITIVE:
        ut = lv_type.underlying_type or ""
        if ut in REAL_FLOAT_TYPE_NAMES or ut in COMPLEX_TYPE_NAMES:
            return "float"
        if ut in INTEGER_TYPE_NAMES:
            return "int"
        if is_boolean_type_name(ut):
            return "bool"
        if ut == "MeasureData" and lv_type.measure_flavor == TIMESTAMP_FLAVOR:
            # A Timestamp (heap ddo class "absTime") — its own distinct dark
            # red-brown wire/terminal/constant color (task #66), not the
            # generic grey "unknown" a bare MeasureData used to fall to.
            return "timestamp"
        if is_string_type_name(ut):
            # "SubString" is a string subtype (e.g. Search/Split String's
            # outputs) — a string for color/glyph purposes, as the rest of the
            # codebase already treats it (graph.construction._TYPE_CATEGORIES,
            # type_defaults). Without this it fell through to grey "unknown".
            return "string"
        if ut == "Path":
            return "path"
        if ut in ("Variant", "LVVariant"):
            return "variant"
        if ut == "Tag":
            # LabVIEW I/O-name types (DAQmx physical channel / task name, VISA
            # resource name, …) — reference-family wires, LV's dark green.
            return "refnum"
        if ut == "Refnum" and not lv_type.classname:
            # GENERIC refnum only — VI reference, DAQmx/VISA driver session,
            # queue, notifier, control refnum, etc. — draws LabVIEW's reference
            # wire. An LVOOP class instance is ALSO carried as a Refnum but with a
            # ``classname``: it is NOT a refnum wire. ``wire_style`` handles it
            # (its own/inherited pen, else the default GREY CHAIN for an
            # unresolved class), returning before the family is consulted.
            return "refnum"
    return "unknown"


def lv_type_label(lv_type: LVType | None) -> str:
    """A LabVIEW-faithful type name for tooltips + constant/terminal labels:
    ``Cluster``/``Error`` for clusters, ``[<elem>]`` (one bracket pair per
    dimension) for arrays, ``<Kind> Refnum`` for references, ``Enum``/``Variant``,
    and the LV scalar token (``DBL``/``I32``/``Boolean``/``String``/``Path``)
    otherwise. NOT the Python type — a cluster reads "Cluster", never
    ``dict[str, Any]``. Shared by draw.py (terminal type annotations) and
    nodes.py (a class/refnum CONSTANT's box label), so both name a class refnum
    the same way — by its class name, never a generic "Refnum"."""
    if lv_type is None:
        return "?"
    fam = type_family(lv_type)
    if fam == "error_cluster":
        return "Error"
    if fam == "cluster":
        return "Cluster"
    if fam == "array":
        dims = lv_type.dimensions or 1
        return "[" * dims + lv_type_label(lv_type.element_type) + "]" * dims
    if fam == "enum":
        return "Enum"
    if fam == "variant":
        return "Variant"
    ut = lv_type.underlying_type or ""
    if ut == "Refnum":
        # A class/DVR object refnum reads as the CLASS, never a generic "Refnum":
        # its short class name (lib qualifier stripped, ``.lvclass`` kept). Only a
        # non-class typed refnum (queue, event, control ref, …) keeps "<kind> refnum".
        if lv_type.classname:
            return lv_type.class_file or lv_type.classname
        return refnum_head(lv_type.ref_type, lv_type.server_class)
    if is_boolean_type_name(ut) or is_string_type_name(ut) or ut == "Path":
        return ut
    return type_repr(lv_type) or ut or "?"


# LabVIEW Context Help's VERBOSE per-scalar description — e.g. "long [32-bit
# integer (-2147483648 to 2147483647)]", "boolean (TRUE or FALSE)" — a THIRD
# vocabulary distinct from ``type_repr``'s compact terminal mnemonic ("I32"/
# "TF") and ``LVType.type_descriptor()``'s faithful short label ("Boolean").
# "long"/"word"/"byte"/"quad" are LabVIEW's own classic numeric-representation
# names (NI's public docs); the bit-width + range in brackets/parens is plain
# two's-complement/IEEE-754 math, not reverse-engineered. Boolean/I32/String
# verified character-for-character against a real LabVIEW Context Help
# screenshot (issue: cluster hover, error-cluster example); the remaining
# integer widths/float precisions are the SAME pattern extrapolated
# mathematically (clean-room deduction), not independently screenshot-verified.
_CONTEXT_HELP_SCALAR_TEXT: dict[str, str] = {
    "NumInt8": "byte [8-bit integer (-128 to 127)]",
    "NumInt16": "word [16-bit integer (-32768 to 32767)]",
    "NumInt32": "long [32-bit integer (-2147483648 to 2147483647)]",
    "NumInt64": (
        "quad [64-bit integer "
        "(-9223372036854775808 to 9223372036854775807)]"
    ),
    "NumUInt8": "unsigned byte [8-bit integer (0 to 255)]",
    "NumUInt16": "unsigned word [16-bit integer (0 to 65535)]",
    "NumUInt32": "unsigned long [32-bit integer (0 to 4294967295)]",
    "NumUInt64": (
        "unsigned quad [64-bit integer (0 to 18446744073709551615)]"
    ),
    "NumFloat32": "single [32-bit real (single-precision) floating point]",
    "NumFloat64": "double [64-bit real (double-precision) floating point]",
    "NumFloatExt": (
        "extended [extended-precision real floating point]"
    ),
    "Boolean": "boolean (TRUE or FALSE)",
    "String": "string",
    "Path": "path",
    "Variant": "variant",
    "LVVariant": "variant",
}


def context_help_type_text(lv_type: LVType | None) -> str:
    """The Context-Help-style VERBOSE type text shown in parens/brackets
    after a field's name (e.g. ``status (boolean (TRUE or FALSE))``) — see
    ``_CONTEXT_HELP_SCALAR_TEXT`` for the scalar vocabulary and its
    verification status. Non-scalar kinds get a short, honest description
    (never a guessed elaborate structure): an enum/ring reads its own family
    word, a refnum its ``ref_type``, an array "array of <element>" —
    recursing into the element the same way — since no reference screenshot
    covers those; a cluster is handled by the caller (see
    ``draw._cluster_type_rows``), which recurses structurally instead of
    calling this."""
    if lv_type is None:
        return "?"
    ut = lv_type.underlying_type or ""
    if ut in _CONTEXT_HELP_SCALAR_TEXT:
        return _CONTEXT_HELP_SCALAR_TEXT[ut]
    fam = type_family(lv_type)
    if fam == "enum":
        return "enum" if lv_type.kind == LVTypeKind.ENUM else "ring"
    if fam == "refnum":
        return refnum_head(lv_type.ref_type, lv_type.server_class)
    if fam == "array":
        dims = lv_type.dimensions or 1
        inner = context_help_type_text(lv_type.element_type)
        return "array of " + "array of " * (dims - 1) + inner
    return ut or "?"


def wire_carrier_type(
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


def wire_style(
    lv_type: LVType | None,
    theme: Theme = DEFAULT_THEME,
) -> WireStyle:
    """Color/width/style for a wire, from the SOURCE terminal's LVType — the ONE
    lookup every wire/tunnel/terminal drawing site calls.

    First it ASKS THE TYPE: a type that carries its OWN ``wire_style`` (a LabVIEW
    class, whose style is decoded from its ``.lvclass``) draws in that. Otherwise
    the per-family default: DBL orange, ints blue, bool green, string pink, path
    teal, cluster brown, error cluster dark; an array is thicker (by
    ``dimensions``, color inherited from the element type — so an array OF a class
    keeps the class color).
    """
    if lv_type is None:
        return WireStyle(theme.wire_default, _LINE_W)

    if lv_type.wire_style is not None:
        return lv_type.wire_style

    if lv_type.kind == LVTypeKind.ARRAY:
        # An array draws in its element's style, thicker per dimension — so an
        # array OF a class keeps the class color AND its two-band border.
        inner = wire_style(lv_type.element_type, theme)
        extra = _ARRAY_W_PER_DIM * (lv_type.dimensions or 1)
        return dataclasses.replace(
            inner,
            width=inner.width + extra,
            core_width=(
                inner.core_width + extra if inner.core_width is not None else None
            ),
        )

    # An LVOOP class refnum with no pen anywhere in its ancestry — an UNRESOLVED
    # class (its ``.lvclass`` or a parent is unfound, often a ``<vilib>`` class
    # with no configured root) — is NOT a refnum wire. LabVIEW draws every class
    # with the CHAIN pattern, so draw a GREY CHAIN: grey = unresolved, chain =
    # still visibly a class (an array OF such a class inherits it, thicker, via
    # the array branch above).
    if lv_type.underlying_type == "Refnum" and lv_type.classname:
        return WireStyle(
            theme.wire_default,
            _CLASS_WIRE_W,
            core_width=_CLASS_WIRE_CORE_W,
            fill_pattern=_CLASS_CHAIN_PATTERN,
        )

    family = type_family(lv_type)
    if family == "cluster" and not _cluster_all_numeric(lv_type):
        # A cluster with any non-numeric field is a variable-size "common"
        # cluster -> pink (else the all-numeric brown).
        return WireStyle(theme.wire_cluster_mixed, _LINE_W)
    color = getattr(theme, _FAMILY_COLOR.get(family, ""), theme.wire_default)
    return WireStyle(color, _LINE_W)


# A wire's line style -> SVG ``stroke-dasharray`` (in stroke-width units), or None
# for a solid stroke. Read at every wire-drawing site off the one WireStyle.
_LINE_STYLE_DASH: dict[WireLineStyle, str | None] = {
    WireLineStyle.SOLID: None,
    WireLineStyle.DASH: "6,4",
    WireLineStyle.DOT: "1,3",
    WireLineStyle.DASH_DOT: "6,3,1,3",
    WireLineStyle.DASH_DOT_DOT: "6,3,1,3,1,3",
}


def wire_dasharray(style: WireStyle) -> str | None:
    """The SVG ``stroke-dasharray`` for a wire style's line style (None = solid).
    The one place a line style becomes a dash pattern."""
    return _LINE_STYLE_DASH.get(style.line_style)


def core_dasharray(style: WireStyle) -> str | None:
    """The dash the wire's CENTER band draws with: the class fill pattern read as
    a 1-px dash along the wire (the "chain" — solid edge shows through the gaps),
    else the line-style dash, else solid. The one place a fill pattern becomes a
    dash. A row byte's set bits are the on-runs; the periodic run-lengths (rotated
    to start on an on-run) are the dash array."""
    pattern = style.fill_pattern
    if pattern:
        row = pattern[len(pattern) // 2]  # the band rides the pattern's center row
        if row not in (0x00, 0xFF):
            bits = [(row >> (7 - i)) & 1 for i in range(8)]  # MSB = leftmost pixel
            start = next(
                (i for i in range(8) if bits[i] and not bits[(i - 1) % 8]), 0
            )
            seq = [bits[(start + k) % 8] for k in range(8)]
            runs = [len(list(g)) for _, g in groupby(seq)]
            return ",".join(str(r) for r in runs)
    return wire_dasharray(style)


# --------------------------------------------------------------------- #
# Coercion detection: normalized type key, ignoring provenance-only
# fields (description/values/fields/typedef_*) that legitimately differ
# per-side via graph type enrichment (see graph/core.py::_enrich_type).
# --------------------------------------------------------------------- #

CoercionKey = tuple[str, str | None, int | None, "CoercionKey | None"]


def coercion_key(lv_type: LVType | None) -> CoercionKey | None:
    """Normalized type identity for coercion-dot detection.

    ``None`` means "no type info" — callers must treat that as "no dot"
    on either side, not as a mismatch.
    """
    if lv_type is None:
        return None
    return (
        lv_type.kind,
        lv_type.underlying_type,
        lv_type.dimensions,
        coercion_key(lv_type.element_type),
    )
