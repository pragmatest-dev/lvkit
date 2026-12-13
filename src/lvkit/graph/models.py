"""Graph node and codegen context models.

These types are produced by the graph layer and consumed by codegen.
Parser never imports from this module.

Dependency: lvkit.models (shared primitives + flow types)
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal

from pydantic import BaseModel

from ..dotnet_types import DotNetAssembly
from ..models import (
    CaseFrame,
    ClusterField,
    DisableStructureKind,
    EventFrame,
    LoopKind,
    LVType,
    PropertyDef,
    ScalarValue,
    SequenceFrame,
    SequenceKind,
    SharedVariableKind,
    Terminal,
    TimedParts,
    UnwritableValue,
    VIKind,
)
from ..parser.error_ring import ErrorRing
from ..parser.extfunc_prototype import ExtFuncCall
from ..parser.models import ParsedFrontPanel
from ..parser.node_types import get_display_name
from .express_vi import ExpressConfiguration

# ============================================================
# Graph node types (Pydantic) — stored on nx.MultiDiGraph
# ============================================================


class GraphNode(BaseModel):
    """Base for all graph nodes.

    Every node has terminals — that's what edges connect to.
    Subclasses add kind-specific fields via discriminated union.

    Containment: nodes inside structures have `parent` set to the
    structure's UID and `frame` set to the frame's key
    (``graph.operations.frame_key``: its position for a case, disable or
    event frame, its index for a sequence frame).
    Top-level nodes have parent=None.
    """

    model_config = {"arbitrary_types_allowed": True}

    id: str
    vi_path: str  # owning VI's PATH (dep-graph key/identity), not a name
    name: str | None = None
    label: str | None = None  # LabVIEW label (partID 16), see extract_label
    # Whether that label is shown (bit 0x8 of its objFlags, ``label_is_hidden``).
    label_visible: bool = True
    caption: str | None = None  # LabVIEW caption (partID 82), see extract_caption
    node_type: str | None = None
    terminals: list[Terminal] = []
    description: str | None = None
    parent: str | None = None  # containing structure UID
    frame: str | int | None = None  # the containing frame's frame_key
    # First-class FORWARD containment: the qualified UIDs of the nodes this
    # node contains (its direct children), in deterministic ``_node_order_key``
    # order. ``parent`` is the authoritative back-link; this is the forward
    # adjacency, populated once at construction so consumers read children in
    # O(1) instead of scanning the whole VI's node set (see
    # ``GraphManager._get_children_of``). Structures list their inner nodes; the
    # root VINode lists the top-level (parent-less) diagram nodes. Pure
    # containment — the render layer applies zPlaneList PAINT order separately
    # (a draw concern that never enters the graph). Empty for leaf nodes.
    children: list[str] = []

    @property
    def display_name(self) -> str:
        """IDENTITY-first human label: a subVI's class-qualified name
        (``owning_libraries:name``, so two classes' same-named methods
        disambiguate), else the bare ``name``, else ``caption``/``label``,
        else the node-type word. Only :class:`VINode` carries
        ``owning_libraries``; every other node falls straight through.

        The graph-native netlist builder's ``_display_name_gn``
        (``netlist_build.py``) INTENTIONALLY does NOT use this for a SubVI
        CALL instance's name -- there the instance name is the caller-side
        call-site label (LabVIEW's own diagram name), while the callee's
        class-qualified identity already lives in its own separate field
        (``NetlistInstance.qualified_name``); using this property there
        would duplicate that qualification into the instance name too and
        change every class-method-call netlist golden. See
        ``_display_name_gn``'s docstring for the verified diff."""
        libs = getattr(self, "owning_libraries", None) or []
        if libs and self.name:
            return ":".join([*libs, self.name])
        if self.name:
            return self.name
        if self.caption:
            return self.caption
        if self.label:
            return self.label
        return get_display_name(self.node_type) if self.node_type else "node"


class VINode(GraphNode):
    """A VI. Terminals = FP controls/indicators (connector pane).

    Used for both VI definitions (top-level) and SubVI calls
    (placed on another VI's diagram). The graph structure tells
    you which — SubVI calls have a parent VI, top-level VIs don't.
    """

    kind: Literal["vi"] = "vi"
    qualified_name: str | None = None
    # The connector-pane PATTERN number (FPHb ``<conPane><conId>``) — the key
    # into ``connector_pane_geometry`` for the cell grid. None when the
    # VI has no connector pane parsed. LabVIEW stores only this id, not the grid.
    # On a SubVI-CALL node it is the pattern of the callee's pane as the CALLING VI
    # recorded it (its ``<connectorTM>`` Function type), None when it names none.
    connector_pattern_id: int | None = None
    # The VI's ownership chain from its own ``<LIBN>`` (owning .lvlib/.lvclass,
    # outermost first). On a SubVI-CALL node it's the CALLEE's chain (copied when
    # the callee resolves). With the file name it is the VI's qualified name.
    owning_libraries: list[str] = []
    poly_variant_name: str | None = None
    # On a polymorphic call node, the item numbers (0-based positions in the
    # instance selector's item list) the selector shows disabled.
    poly_selector_disabled: tuple[int, ...] = ()
    # Fully qualified on-disk path components joined with /, e.g.
    # "<vilib>/Utility/error.llb/Error Cluster From Error Code.vi".
    # Set on SubVI call nodes when the parser captured a path ref.
    qualified_path: str | None = None
    # On a SubVI call node, the identity of the VI it calls: that file's resolved
    # path, or the path the caller recorded for it when the file is absent. For
    # a polymorphic call it is the polymorphic VI (None when the caller records
    # none). None also when the caller records no path for the call (a call by
    # reference, a ``<vilib>`` call with no configured root). Never a name.
    callee_key: str | None = None
    # On a polymorphic call node, the identity of the variant the call resolves
    # to (same form as ``callee_key``); None on every other node.
    variant_key: str | None = None
    # True on a call of an embedded instance (a malleable VI's private copy,
    # specialised to the types wired to this call). Such a call's terminals take
    # the wired types; an ordinary call's terminals keep the types the called VI
    # declares.
    is_embedded_instance: bool = False
    # True on a call that runs the instance saved in its caller's file (a malleable
    # VI or Express VI the vi.lib catalog writes no code for): ``callee_key`` is
    # that instance, a VI with no file of its own.
    runs_saved_instance: bool = False
    # On a call that runs its saved instance of a ``.vim``, the ``.vim`` file in the
    # form of ``callee_key``: the call is shown and indexed as a call of that
    # file. None on every other node, and when the ``.vim`` file is not found.
    instance_of_key: str | None = None
    # On a call of a malleable VI whose saved instance could not be read, why: the
    # call is a gap. None on every other node.
    instance_unreadable: str | None = None
    # On a Call By Reference node, the node's saved ``CBRSaveStyle`` byte: how
    # the node calls the VI its reference holds. None on every other node.
    call_save_style: int | None = None
    # On a call of an embedded instance (an Express VI: its dialog's settings are
    # the saved defaults of the instance's controls), what each of the instance's
    # input controls holds when the call leaves it unwired, by connector-pane
    # slot: the saved default as text, None when the control saves none (it
    # holds its type's default). None on every other node.
    instance_defaults: dict[int, str | None] | None = None
    # On a call of an Express VI (an embedded instance made from a file that is not
    # a ``.vim``), the values its saved copy's controls hold: the same saved values
    # as ``instance_defaults``, by control name and with their types. None on every
    # other node.
    express_vi: ExpressConfiguration | None = None
    # This VI's OWN front-panel layout: every control's real bounds, nested
    # cluster/array structure, and (via ParsedFPControl.cluster_geom) real
    # per-field placement -- the full panel as the user sees it, not just the
    # subset wired to the connector pane (``terminals`` above). Set on a
    # top-level VI node (None on a SubVI-call node, which has no front panel
    # of its own to render). A faithful front-panel renderer is the reader;
    # nothing else on this node needs it. Mirrors the identical
    # `front_panel=front_panel` attachment on a `.ctl` typedef's dep-graph
    # node (``graph/loading.py::load_typedef``) -- both graph citizens carry
    # their own front panel the same way.
    front_panel: ParsedFrontPanel | None = None

    @property
    def interface_key(self) -> str | None:
        """On a SubVI call node, the file whose connector pane the call's
        terminals are: the variant a polymorphic call resolves to, else the
        callee."""
        return self.variant_key or self.callee_key

    @property
    def callee_file_key(self) -> str | None:
        """On a SubVI call node, the file the call is a call of: ``callee_key``,
        except that a call running its saved instance is a call of the VI it is a
        copy of (None when that file is not found)."""
        if self.runs_saved_instance:
            return self.instance_of_key
        return self.callee_key

    @property
    def named_key(self) -> str | None:
        """On a SubVI call node, the file the call is shown, named and catalogued
        as a call of: the variant a polymorphic call resolves to, else
        ``callee_file_key``."""
        return self.variant_key or self.callee_file_key


class PrimitiveNode(GraphNode):
    """A LabVIEW primitive (Add, Index Array, String Length, etc.)."""

    kind: Literal["primitive"] = "primitive"
    prim_id: int | None = None
    prim_index: int | None = None
    # The node's own ``objFlags``; a primitive reads the modes it records here.
    obj_flags: int = 0
    operation: str | None = None  # cpdArith: "or", "and", "add"
    object_name: str | None = None  # property/invoke
    object_method_id: str | None = None
    properties: list[PropertyDef] = []
    method_name: str | None = None
    method_code: int | None = None
    # Invoke node only: qualified terminal ids from the parser's dcoList, in
    # row order (2 per row -- row 0 = method [select-slot, return-value],
    # rows 1..N = params [input, output]). Ids match ``terminals[i].id``.
    # See render/nodes.py:_invoke_node_glyph for how rows are built from this.
    invoke_row_terminal_ids: list[str] = []
    # Register-For-Events node only (task #56): qualified terminal ids from
    # the parser's dcoList, one per registered event source, in heap order
    # -- each is a GROWABLE row's own INPUT terminal (the event source
    # refnum to register on). Same dcoList convention as
    # ``property_value_terminal_ids``/``invoke_row_terminal_ids``. See
    # render/nodes.py:_event_reg_node_glyph.
    event_row_terminal_ids: list[str] = []
    # Register-For-Events node only: each row's ``eventRegItem`` ``code`` as the
    # file stores it, aligned with ``event_row_terminal_ids`` (None: no code).
    event_row_codes: tuple[int | None, ...] = ()
    # XNode only (#107): the name each terminal's item record in <StateData>
    # binds to it, in termList order, "" where none does (parser.node_types.
    # XNodeNode.state_terminal_names) -- the name source for a terminal that
    # never sets its own <englishName> ("FPGA I/O Node"). See
    # render/nodes.py:_xnode_glyph.
    xnode_terminal_names: list[str] = []
    # XNode only (#107): the bound resource/module identifier (e.g. "Mod4"),
    # decoded from <StateData> (parser.node_types.XNodeNode.resource_name)
    # -- LabVIEW's own real header text for "FPGA I/O Property Node". ""
    # draws a BLANK header band (an "FPGA I/O Node" reading raw channels),
    # never the generic class name. See render/nodes.py:_xnode_glyph.
    xnode_resource_name: str = ""
    # XNode only (#107): each real terminal's own (y1, y2) vertical span, as
    # a fraction of the node's own height, in termList order (parser.
    # node_types.XNodeNode.terminal_y_fracs) -- real row heights are NOT
    # uniform, so the drawer glyph positions each row at its own real
    # fraction instead of equal-dividing. See render/nodes.py:_xnode_glyph.
    xnode_terminal_y_fracs: list[tuple[float, float]] = []
    # XNode only: each terminal's own termBounds box as fractions of the
    # node's bounds (parser.node_types.XNodeNode.terminal_boxes).
    xnode_terminal_boxes: list[tuple[float, float, float, float]] = []
    # XNode only: the recorded path of its library file, from its XNXI link
    # record (parser/xnode_links.py); "" when no record names the node.
    xnode_library_path: str = ""
    # XNode that stores its state as a typed value (a Timed Loop's data node): the
    # state's stored bytes as hex and the type they are stored by.
    xnode_state_data: str | None = None
    xnode_state_type: LVType | None = None
    # Convert Unit node (class uCast) only: the unit string drawn on it.
    unit: str | None = None
    # Error Ring XNode only: its configuration (parser/error_ring.py); None
    # when its StateData does not decode.
    error_ring: ErrorRing | None = None
    # Call Library Function Node only: its drawn rows top to bottom, each
    # ``(top, bottom, has_input, has_output, fixed)`` with the span as a fraction
    # of the node's height (parser.extfunc.ExtFuncRow); ``fixed`` marks the path
    # and error rows.
    ext_func_rows: list[tuple[float, float, bool, bool, bool]] = []
    # Call Library Function Node only: the call it makes, with its terminal ids
    # qualified like ``terminals[i].id``.
    ext_func: ExtFuncCall | None = None
    # Property node only: qualified terminal ids from the parser's dcoList,
    # ``properties[i]`` correlates to the terminal whose id is
    # ``property_value_terminal_ids[i]`` -- LabVIEW's real dcoList/permDCOList
    # structural split (the object reference in/out and error in/out ALWAYS
    # live in permDCOList, never dcoList, regardless of their own TYPE). This
    # is exact even when a property's value is itself Refnum-typed (e.g. a
    # "Library:Project" property returns a Project reference) -- a type-based
    # Refnum/error-cluster filter can't tell that apart from the object
    # reference terminal, but this structural id list always can. See
    # ``op_walk.correlate_property_terminals``.
    property_value_terminal_ids: list[str] = []
    # Property/Invoke node only: the BOUND front-panel control's own ddo uid
    # (RAW, unqualified -- not this node's own qualified id) when this node
    # is IMPLICIT (permanently tied to a specific control, e.g. GTR's
    # "Abort" boolean property node or its "Test Hierarchy Tree" invoke
    # node) -- "" for an EXPLICIT one (identity from a wired reference). See
    # ``parser.node_types.PropertyNode``/``InvokeNode``'s class docstrings
    # for the full heap discriminator (a direct ``<ddo>`` child + a
    # ``<label>`` naming the control, both absent when explicit).
    bound_control_uid: str = ""
    # The uid of the front-panel control (fPDCO) that holds the bound object.
    bound_control_dco_uid: str = ""
    # The bound control's reconstructed LVType (``parser.fp_heap_type.
    # reconstruct_control_lvtype``, resolved at PARSE time against the
    # front-panel heap -- see ``parser.vi._resolve_bound_control_types``).
    # None for an explicit node, or an implicit one whose control class isn't
    # modeled by that reconstructor.
    bound_control_type: LVType | None = None


class StructureNode(GraphNode):
    """Base for structure nodes (case, loop, sequence).

    Terminals = tunnel outer/inner terminals. Each tunnel creates two
    Terminal objects (outer + inner) connected by an internal edge.

    Inner operations are separate graph nodes with parent=this UID.
    """

    kind: Literal["structure"] = "structure"
    # This structure's own saved background fill (LabVIEW's "Background
    # Color"), on the COMMON base so every structure kind renders it the
    # same way with no per-kind special-casing. A loop has ONE diagram, so
    # this is that diagram's own color directly (ParsedLoopStructure.
    # bg_color). A multi-frame structure (case/disable/stacked-sequence/
    # event) has no single diagram of its own -- each FRAME is its own
    # ``<diag>`` (``Frame.bg_color``) -- so the build handler stamps this
    # with its FIRST frame's color as the one representative value (the
    # body draws ONCE, before any frame's content; real-corpus evidence
    # shows a structure's own color is uniform across its frames in
    # practice, never genuinely per-frame-varying). A flat sequence ALSO
    # exposes true per-compartment colors separately (every frame shows at
    # once, side by side) -- see RenderStructure/composite.py's
    # ``frame_colors`` plumbing for that -- this field is its own
    # single-color fallback/representative, same as every other kind.
    bg_color: str | None = None


class CaseStructureNode(StructureNode):
    """A case/select structure with selector-driven frames."""

    model_config = {"arbitrary_types_allowed": True}

    selector_terminal: str | None = None
    frames: list[CaseFrame] = []
    # Frame LabVIEW last displayed (the faithful initial view), recovered from
    # the dataspace selector table. None when not correlated → renderer falls
    # back to the default frame, then frame 0.
    displayed_frame: int | None = None
    # "Case Insensitive Match" enabled (string selectors) → renderer draws the
    # "A=a" badge. Default string matching is case-sensitive.
    case_insensitive: bool = False


class LoopNode(StructureNode):
    """A While Loop, For Loop or Timed Loop."""

    loop_type: LoopKind = LoopKind.WHILE
    stop_condition_terminal: str | None = None
    # The iteration terminal ``i``, whether or not anything reads it.
    iteration_terminal: str | None = None
    # While loop conditional-terminal polarity. True = Continue-if-True,
    # False = Stop-if-True (default). See ParsedLoopStructure for the
    # data evidence backing this polarity mapping.
    stop_condition_inverted: bool = False
    # For-loop parallelism + static worker count -- see
    # ParsedLoopStructure.parallel / .parallel_static_workers.
    parallel: bool = False
    parallel_static_workers: int | None = None
    # Timed Loop only: its four data nodes (qualified node ids), as the file
    # names them on the loop; None for a While or For Loop.
    timing: TimedParts | None = None
    # Border-terminal KINDS ("i"/"N"/"cond") hidden via LabVIEW's "Visible
    # Items" (objFlags bit 0x800000 on the inner sRN term). The renderer omits
    # a hidden terminal's glyph; a future viewer toggle can reveal them. Empty
    # when all are shown. See ParsedLoopStructure.hidden_border_terminals.
    hidden_border_terminals: frozenset[str] = frozenset()

    def iteration_terminal_of(self) -> Terminal | None:
        """The terminal ``iteration_terminal`` names (the loop's ``i``), or None
        when the loop has none."""
        return next(
            (t for t in self.terminals if t.id == self.iteration_terminal), None
        )


class SequenceLocalLink(BaseModel):
    """One sequence local of a Stacked Sequence as the graph sees it: the
    frame terminal that writes it and the later-frame terminals that read it.
    A local nothing is wired to has neither. A local wired in a way LabVIEW
    does not allow (read but never written, written more than once, read in a
    frame that does not come after its write, wired off the frame boundary) is
    ``unreadable``: it gets no join between write and reads, and
    ``unreadable_frame`` (its first frame with a wired terminal) is where the
    reason is shown."""

    # The local's terminal in every frame, in frame order (wired or not): the
    # terminals that carry its type.
    frame_terminals: list[str] = []
    write_terminal: str | None = None
    write_frame: int | None = None
    read_terminals: list[str] = []
    unreadable: str | None = None
    unreadable_frame: int | None = None


class SequenceNode(StructureNode):
    """A flat or stacked sequence with ordered frames."""

    model_config = {"arbitrary_types_allowed": True}

    frames: list[SequenceFrame] = []
    # Sequence locals in heap list order; the position is the ``K`` of the
    # ``sequence_<uid>.local<K>`` net.
    sequence_locals: list[SequenceLocalLink] = []
    # Frame a STACKED sequence last displayed (heap ``dIdx``, range-checked) —
    # the faithful initial view. None for a flat sequence (all frames shown)
    # and when ``dIdx`` is an out-of-range legacy ordinal → renderer opens
    # frame 0.
    displayed_frame: int | None = None
    # Which sequence this is (from the parser's XML class,
    # ``ParsedFlatSequenceStructure.kind``) -- NOT inferred from
    # ``displayed_frame`` (ambiguous: None for both a flat sequence and an
    # out-of-range legacy stacked one).
    sequence_kind: SequenceKind = SequenceKind.FLAT
    # Timed Sequence only: its four data nodes (qualified node ids), as the file
    # names them; None for a Flat or Stacked Sequence.
    timing: TimedParts | None = None

    @property
    def kind_word(self) -> str:
        """``Flat``, ``Stacked`` or ``Timed`` -- which kind of sequence this is."""
        return self.sequence_kind.value.capitalize()


class InPlaceNode(StructureNode):
    """An In Place Element Structure (decompose/recompose).

    In Python, objects are mutable references so IPES is transparent —
    no control flow, just field access and in-place write-back.
    """

    pass


class DisableStructureNode(StructureNode):
    """A Diagram/Conditional Disable structure.

    Frame-bearing like a case (one of several subdiagrams is active), but
    has NO selector terminal -- the active frame is fixed at compile/edit
    time (the heap's ``activeDiag``, driven by a conditional-compile symbol
    or the user's Enable/Disable toggle), not chosen by a runtime wire
    value. Kept as its own type (NOT a CaseStructureNode subclass) so it
    does not fall into case-structure codegen, which assumes a real runtime
    selector -- render treats it like a case (see render/scene.py,
    render/draw.py); codegen generates its enabled subdiagram
    (``codegen/nodes/disable.py``).
    """

    model_config = {"arbitrary_types_allowed": True}

    frames: list[CaseFrame] = []
    # Index of the enabled/active/accepted subdiagram (heap ``activeDiag``) --
    # drives the frame LABELS. Absent-means-0; None only if present-but-
    # unparseable.
    active_frame: int | None = None
    # Index of the default subdiagram (heap ``defaultDiag``); None when the
    # file stores "none" (``FF``). For a Conditional Disable it is the frame
    # with no condition.
    default_frame: int | None = None
    # Frame LabVIEW last displayed (heap ``dIdx``, range-checked) -- the saved
    # visible frame, which for a Conditional Disable can differ from the enabled
    # one. Preferred as the initial view when present; None for an out-of-range
    # legacy ``dIdx`` → renderer falls back to Enabled/active_frame. See #30.
    displayed_frame: int | None = None
    # Which disable-family structure this is -- render styles per kind
    # (dotted border for Diagram/Conditional Disable; solid border + type icon
    # for Type Specialization).
    kind: DisableStructureKind = DisableStructureKind.DIAGRAM


class EventStructureNode(StructureNode):
    """An Event Structure — one frame per registered event.

    Unlike CaseStructureNode, the active frame is chosen at RUNTIME by
    whichever event actually fires — there is no selector wire/value, so
    frames are keyed by INDEX (matching a stacked sequence's convention, not
    a case's ``selector_value``). See EventFrame.
    """

    model_config = {"arbitrary_types_allowed": True}

    frames: list[EventFrame] = []
    # Frame LabVIEW last displayed (heap ``dIdx``), whose ``event_label``
    # came from the heap's own precomputed ``selString`` text — the
    # faithful initial view. None if unresolved (renderer falls back to
    # frame 0).
    displayed_frame: int | None = None
    # Qualified (vi-prefixed) node ids of this structure's Event FILTER Nodes
    # — same heap class (``eventDataNode``) as an Event DATA Node, so this is
    # the only way to tell which is which (see parser/nodes/event.py). Used
    # by the renderer to draw the Filter Node's accent band on the opposite
    # (right) edge from a Data Node's (left) — see render/nodes.py.
    filter_node_uids: frozenset[str] = frozenset()


class FormulaNode(GraphNode):
    """A Formula Node (fBox) — an embedded C-like script over typed terminals.

    Terminals carry the script's variables (name, type, direction); ``script``
    is the formula text (``None`` when the VI stores none where lvkit reads it).
    An Expression Node (``node_type`` ``exprNode``) is the same model.
    """

    kind: Literal["formula"] = "formula"
    script: str | None = None


class ConstantNode(GraphNode):
    """A constant value. One output terminal (index 0)."""

    kind: Literal["constant"] = "constant"
    value: ScalarValue = None
    lv_type: LVType | None = None
    raw_value: str | None = None
    # A static VI reference: the identity of the VI it refers to (same form as
    # ``VINode.callee_key``); None for every other constant.
    referenced_vi_key: str | None = None
    # Human-readable DISPLAY form of a string constant, decoded with the LabVIEW
    # codepage (a repr'd literal, like ``value``) — render/describe show this so
    # CJK/localized text stays readable, while ``value`` is byte-faithful latin-1
    # for codegen. None for non-string constants (``value`` is already legible).
    # Mirrors the Terminal.name (codegen) vs display_name (display) split.
    display_value: str | None = None
    # Set when ``value`` shows an array (itself, or inside a cluster) whose values
    # were not kept because it is too large.
    unwritable: UnwritableValue | None = None
    # True for the empty Variant (no value, no attributes): ``value`` is its
    # display text ``Variant()``, and the Python value is ``None``.
    empty_variant: bool = False
    # The decoded value, by field name for a cluster, by element for an array, a
    # ``VariantData`` for a Variant (see ``parser.vi._decode_element``); None when
    # the type-aware decode did not run. Codegen writes a cluster or array
    # constant from it and the constant's type.
    structured_value: object = None
    # ``label`` inherited from GraphNode (partID 16) — this IS the constant's
    # display text; codegen never treats a constant's label as an identity.
    # The label's text whether or not it is shown, and whether it is shown;
    # ``label`` above is the text of a shown label only.
    label_text: str | None = None
    label_visible: bool = False
    # Raw printf-style numeric display-format string from the parser
    # (``ParsedConstant.display_format``, e.g. ``%.0x`` for hex), threaded
    # through unchanged — render/nodes.py is where it's interpreted.
    display_format: str | None = None
    # The unit label of a number with units (``ParsedConstant.unit_label``): its
    # text whether or not it is shown, and whether it is shown.
    unit_label: str | None = None
    unit_label_visible: bool = False
    # True when this cluster/array constant is drawn COLLAPSED ("View As Icon",
    # ``ParsedConstant.collapsed``): render shows a compact icon, not its
    # members/elements (LabVIEW never shrinks a value's natural height).
    collapsed: bool = False
    # A type-defined constant's stored flag that its default value matches the
    # type definition's: True, False, or None when the file stores none
    # (``ParsedConstant.default_matches_typedef``).
    default_matches_typedef: bool | None = None
    # A class constant's class and stored version text
    # (``ParsedConstant.value_class``, ``value_class_version``).
    value_class: str | None = None
    value_class_version: str | None = None


class StaticVIReferenceNode(ConstantNode):
    """A Static VI Reference (class="statVIRef"): a reference to a VI, drawn
    on the diagram as a constant. ``value`` is the VI's name, ``lv_type`` the
    reference type the file stores for its output (a strict reference holds the
    connector pane), ``referenced_vi_key`` the VI it refers to."""

    kind: Literal["static_vi_reference"] = "static_vi_reference"  # type: ignore[assignment]


class LabelNode(GraphNode):
    """A free label (block-diagram comment) -- LabVIEW's ``class="label"``
    zPlaneList decoration text, distinct from a node's own label/caption.
    Carries no terminals and no dataflow; render draws it as a colored
    text box (``LabelGlyph``), positioned by ``Layout.node_bounds[node.id]``
    like any other node -- see ``parser/nodes/free_label.py``.
    """

    kind: Literal["label"] = "label"
    text: str
    bg_color: str | None = None  # heap "00RRGGBB" hex, e.g. "00FFFFD7"
    # Qualified id of the node this label is attached to (LabVIEW's
    # "attachment"/pushpin), resolved best-effort from the attachment
    # element's anchor point -- None when unattached or unresolved.
    attached_to: str | None = None


class LocalVariableNode(GraphNode):
    """A Local Variable (class="gRef") — reads or writes an FP control's
    value from a POSITION on the diagram, not a passthrough alias.

    One terminal: direction "output" when reading the control's current
    value, "input" when writing a new value to it (``is_write``).

    ``control_terminal_id`` is the referenced control's own FP terminal id
    (qualified), when the local variable's paramIdx resolved to a known
    front-panel control. It may be None if the index is out of range — the
    node is still created (name falls back to "Local Variable") so its
    position/wires are never silently dropped.
    """

    kind: Literal["local_variable"] = "local_variable"
    control_name: str | None = None
    control_terminal_id: str | None = None
    is_write: bool = False
    # A Control Reference constant only: the ``oMId`` the file stores for it
    # (4 hex digits), the object-model class id of the referenced control; None
    # for a local variable or a constant with none.
    object_method_id: str | None = None


class GlobalVIRef(BaseModel):
    """The Global VI a global variable node refers to, as the calling VI's
    block-diagram link table records it: the qualified name, the path tokens
    (caller-relative, see ``ParsedDependencyRef.resolve_against``) and the
    dependency key (file path) the load gave that record (``None`` when the
    dependencies were not loaded)."""

    model_config = {"frozen": True}

    qualified_name: str
    path_tokens: tuple[str, ...]
    key: str | None = None


class GlobalVariableNode(GraphNode):
    """A Global Variable (class="gRef" carrying a connector type) — reads or
    writes one front-panel control of a Global VI.

    The control is not one of the calling VI's own: ``global_vi`` names the VI
    that owns it, and ``control_name`` / ``lv_type`` come from the field of the
    node's connector cluster (the Global VI's controls, as this VI last saw
    them) at ``param_idx``. The calling VI depends on the Global VI, so it is
    loaded and listed like a subVI; the node has no wire to any control of the
    calling VI.

    One terminal: direction "output" when reading the control's current value,
    "input" when writing a new value to it (``is_write``).
    """

    kind: Literal["global_variable"] = "global_variable"
    global_vi: GlobalVIRef
    control_name: str
    param_idx: int
    lv_type: LVType | None = None
    is_write: bool = False


class SharedVariableLibrary(BaseModel):
    """The project library a Shared Variable belongs to, as the calling VI's
    block-diagram link table records it: the library's qualified name, how the
    variable is published, and its persistent ID (the one the ``.lvproj`` records
    as ``varPersistentID``). ``network_path`` is the path a network-published
    variable is published at; ``None`` for a single-process one."""

    model_config = {"frozen": True}

    qualified_name: str
    kind: SharedVariableKind
    persistent_id: str
    network_path: str | None = None


class SharedVariableNode(GraphNode):
    """A Shared Variable node (class="sharedVariable") -- reads or writes a
    variable of a project library.

    ``variable_name`` is the variable's name. ``library`` is the library it
    belongs to, found by the node's uid in the calling VI's link table; ``None``
    when that table holds no record for the node that is read here, so the library
    is unknown. ``library_unreadable`` is why, when the table's record for the
    node (or, if the record failed before it listed its nodes, a record that could
    be the node's) could not be decoded; ``None`` otherwise. The calling VI depends
    on the library, so it is loaded and listed
    like a subVI. ``is_write``: the value terminal (``Variable``) is an input on a
    write node, an output on a read node. The other terminals are the error
    cluster in and out.
    """

    kind: Literal["shared_variable"] = "shared_variable"
    variable_name: str
    library: SharedVariableLibrary | None = None
    library_unreadable: str | None = None
    is_write: bool = False


# Discriminated union of all node types
AnyGraphNode = (
    VINode
    | PrimitiveNode
    | StructureNode
    | ConstantNode
    | StaticVIReferenceNode
    | InPlaceNode
    | FormulaNode
    | LocalVariableNode
    | GlobalVariableNode
    | SharedVariableNode
    | DisableStructureNode
    | EventStructureNode
    | LabelNode
)


# ============================================================
# Wire types (Pydantic) — stored on graph edges
# ============================================================


class WireEnd(BaseModel):
    """One end of a wire — identifies the terminal and its parent node."""

    model_config = {"frozen": True}

    terminal_id: str
    node_id: str
    index: int | None = None
    name: str | None = None
    parent_kind: str | None = None


class Wire(BaseModel):
    """A wire (edge) in the dataflow graph.

    Each wire connects a source WireEnd to a destination WireEnd.
    """

    model_config = {"frozen": True}

    source: WireEnd
    dest: WireEnd
    # The text typed into the wire's Description box; "" for none.
    description: str = ""

    @classmethod
    def from_terminals(
        cls,
        from_terminal_id: str,
        to_terminal_id: str,
        from_parent_id: str | None = None,
        to_parent_id: str | None = None,
        from_parent_name: str | None = None,
        to_parent_name: str | None = None,
        from_parent_kind: str | None = None,
        to_parent_kind: str | None = None,
        from_slot_index: int | None = None,
        to_slot_index: int | None = None,
    ) -> Wire:
        """Create Wire from flat terminal args (backward compat for tests)."""
        return cls(
            source=WireEnd(
                terminal_id=from_terminal_id,
                node_id=from_parent_id or from_terminal_id,
                index=from_slot_index,
                name=from_parent_name,
                parent_kind=from_parent_kind,
            ),
            dest=WireEnd(
                terminal_id=to_terminal_id,
                node_id=to_parent_id or to_terminal_id,
                index=to_slot_index,
                name=to_parent_name,
                parent_kind=to_parent_kind,
            ),
        )

    # Backward-compatible properties for codegen consumers
    @property
    def from_terminal_id(self) -> str:
        return self.source.terminal_id

    @property
    def to_terminal_id(self) -> str:
        return self.dest.terminal_id

    @property
    def from_parent_id(self) -> str:
        return self.source.node_id

    @property
    def to_parent_id(self) -> str:
        return self.dest.node_id

    @property
    def from_parent_name(self) -> str | None:
        return self.source.name

    @property
    def to_parent_name(self) -> str | None:
        return self.dest.name

    @property
    def from_parent_kind(self) -> str | None:
        return self.source.parent_kind

    @property
    def to_parent_kind(self) -> str | None:
        return self.dest.parent_kind

    @property
    def from_slot_index(self) -> int | None:
        return self.source.index

    @property
    def to_slot_index(self) -> int | None:
        return self.dest.index


# ============================================================
# Codegen context types (Pydantic)
# ============================================================


class Constant(BaseModel):
    """A constant value for code generation."""

    model_config = {"arbitrary_types_allowed": True}

    id: str
    value: ScalarValue
    lv_type: LVType | None = None
    # DCO printf-style display spec (e.g. "%.0x" for hex), threaded from the
    # ConstantNode so describe/netlist render the LabVIEW radix like the renderer.
    display_format: str | None = None
    raw_value: str | None = None
    referenced_vi_key: str | None = None
    # True for a Static VI Reference (``StaticVIReferenceNode``).
    static_vi_reference: bool = False
    unwritable: UnwritableValue | None = None
    empty_variant: bool = False
    structured_value: object = None
    label: str | None = None  # LabVIEW label (partID 16), the author's caption
    # The label's text whether or not it is shown (``label`` is a shown label's).
    label_text: str | None = None
    # The unit label of a number with units, whether or not it is shown, and
    # whether it is shown.
    unit_label: str | None = None
    unit_label_visible: bool = False
    default_matches_typedef: bool | None = None
    value_class: str | None = None
    value_class_version: str | None = None
    # Structure containment (None = top-level diagram). Mirrors GraphNode:
    # parent = containing structure's node id, frame = that frame's frame_key.
    parent: str | None = None
    frame: str | int | None = None


class Label(BaseModel):
    """A free label (block-diagram comment) for code generation / describe.

    Codegen never emits these -- they carry no dataflow -- but describe and
    the MCP query surface use them to show the VI's authored documentation.
    """

    id: str
    text: str
    bg_color: str | None = None
    attached_to: str | None = None
    # Structure containment (None = top-level diagram). Mirrors GraphNode /
    # Constant: parent = containing structure's node id, frame = that frame's
    # frame_key.
    parent: str | None = None
    frame: str | int | None = None


class SubVICall(BaseModel):
    """A SubVI call reference in VIContext."""

    call_name: str | None = None
    vi_name: str | None = None


class TerminalRef(BaseModel):
    """A terminal reference in VIContext (legacy skeleton generator support)."""

    id: str
    parent_id: str
    index: int | None
    type: str
    name: str | None = None
    direction: str


class TypedefStatus(Enum):
    """VI Structure -> type-definition kind (the LVSR ``TypeDefVI``/
    ``StrictTypeDefVI`` pair, NI-doc + corpus verified).

    Derived from ``<Execution TypeDefVI>``/``<Execution StrictTypeDefVI>`` --
    see ``parser.metadata._parse_lvsr_properties``: ``(0, 0)`` ->
    not_a_typedef, ``(1, 0)`` -> typedef, ``(1, 1)`` -> strict_typedef.
    ``(0, 1)`` never occurs.
    """

    NOT_A_TYPEDEF = "not_a_typedef"
    TYPEDEF = "typedef"
    STRICT_TYPEDEF = "strict_typedef"


class Priority(Enum):
    """VI Properties -> Execution -> Priority (the LVSR ``Priority``
    attribute -- a 0-indexed FILE FORMAT code, NOT the VI-Server scripting
    enum, NI-doc + corpus verified).

    Derived from ``<Execution Priority="N">``: 0=background, 1=normal,
    2=above_normal, 3=high, 4=time_critical, 5=subroutine (also implies the
    legacy ``IsSubroutine`` flag -- redundant, so the parser stops reading
    it). See ``parser.metadata._parse_lvsr_properties``.
    """

    BACKGROUND = "background"
    NORMAL = "normal"
    ABOVE_NORMAL = "above_normal"
    HIGH = "high"
    TIME_CRITICAL = "time_critical"
    SUBROUTINE = "subroutine"


class Reentrancy(Enum):
    """VI Properties -> Execution -> Reentrant execution (the LVSR
    ``IsReentrant``/``SaveParallel``/``PooledReentrancy`` flags, NI-doc +
    corpus verified).

    Derived from ``<Execution IsReentrant>``/``<Execution SaveParallel>``/
    ``<Execution PooledReentrancy>``: LabVIEW records a reentrant VI with
    EITHER ``IsReentrant`` or ``SaveParallel`` (never both). Neither set ->
    non_reentrant (``PooledReentrancy`` is then IGNORED -- a sticky leftover
    bit when non-reentrant); either set + ``Pooled=0`` -> preallocated_clone;
    either set + ``Pooled=1`` -> shared_clone. See
    ``parser.metadata._parse_lvsr_properties`` and
    ``docs/_internal/design/labview-binary-format.md``.
    """

    NON_REENTRANT = "non_reentrant"
    SHARED_CLONE = "shared_clone"
    PREALLOCATED_CLONE = "preallocated_clone"


class WindowBehavior(Enum):
    """VI Properties -> Window Appearance -> Customize -> Window Behavior (the
    ``<Flags12>`` bits ``WndBit0``, ``WndFloatUnk1``, ``WndFloatUnk9`` and
    ``WndBit10`` of the LVSR block; NI's Front Panel Window:Behavior names the
    values: 1 Default, 2 Floating, 3 Floating/Auto-Hide, 4 Modal).

    Derived by ``parser.metadata._window_behavior``: ``WndBit0`` set -> modal;
    else both float bits set -> floating, and auto-hide with ``WndBit10``; else
    default. See ``docs/_internal/design/labview-binary-format.md``.
    """

    DEFAULT = "default"
    FLOATING = "floating"
    FLOATING_AUTO_HIDE = "floating_auto_hide"
    MODAL = "modal"


class ExecSystem(Enum):
    """VI Properties -> Execution -> Preferred execution system (the LVSR
    ``PrefExecSyst`` attribute, NI-doc + corpus verified).

    Derived from ``<Execution PrefExecSyst="N">``: -1=same_as_caller,
    0=user_interface, 1=standard, 2=instrument_io, 3=data_acquisition,
    4=other_1, 5=other_2. Any other/absent value -> same_as_caller (the
    default). See ``parser.metadata._parse_lvsr_properties``.
    """

    SAME_AS_CALLER = "same_as_caller"
    USER_INTERFACE = "user_interface"
    STANDARD = "standard"
    INSTRUMENT_IO = "instrument_io"
    DATA_ACQUISITION = "data_acquisition"
    OTHER_1 = "other_1"
    OTHER_2 = "other_2"


class LockState(Enum):
    """VI Properties -> Protection tri-state (the LabVIEW VI Properties
    dialog's Protection page has exactly these three states — verified
    against NI docs).

    Derived from the main XML's ``<LVSR>`` block: ``Library[@Protected]``
    (the LVSR ``<Library>``, NOT the ``<LIBN>`` owning-library name) plus
    whether a real (non-empty, non-placeholder) BD ``<Password Hash>`` is
    present — see ``parser.metadata._parse_lvsr_properties``. There is no
    unlocked-with-password state.
    """

    UNLOCKED = "unlocked"
    LOCKED = "locked"
    PASSWORD_PROTECTED = "password_protected"


@dataclass
class ExecutionProps:
    """VI Properties -> Execution page, from ``<Execution>`` unless noted.

    ``inline``/``inlinable``/``auto_error_handling``/``always_calls_parent``
    come from ``<Execution2>``; ``allow_debugging``/``print_after_exec`` come
    from ``<Instrument>`` (verified against a real extracted main .xml).

    ``priority``/``reentrancy``/``exec_system`` are FAITHFUL enums (see
    ``Priority``/``Reentrancy``/``ExecSystem`` above) -- the legacy
    ``IsSubroutine`` flag is redundant with ``priority == SUBROUTINE`` and is
    no longer read.
    """

    priority: Priority = Priority.NORMAL  # Priority
    reentrancy: Reentrancy = Reentrancy.NON_REENTRANT  # IsReentrant + PooledReentrancy
    exec_system: ExecSystem = ExecSystem.SAME_AS_CALLER  # PrefExecSyst
    run_when_opened: bool = False  # RunOnOpen
    show_fp_when_loaded: bool = False  # ShowFPOnLoad
    show_fp_when_called: bool = False  # ShowFPOnCall
    close_fp_after_call: bool = False  # CloseAfterCall
    auto_preallocate_arrays: bool = False  # AllowAutoPrealloc
    inline: bool = False  # ShouldInline (<Execution2>)
    inlinable: bool = False  # InlinableDiagram (<Execution2>)
    # DefaultErrorHandling (<Execution2>); None when the VI has no <Execution2>
    auto_error_handling: bool | None = None
    allow_debugging: bool = False  # DebugCapable (<Instrument>)
    always_calls_parent: bool = False  # AlwaysCallsParent (<Execution2>)
    # "Clear indicators when called": ClearIndMask (<Execution2>)
    clear_indicators_when_called: bool = False
    print_after_exec: bool = False  # PrintAfterExec (<Instrument>)


@dataclass
class WindowProps:
    """VI Properties -> Window Appearance, from ``<FrontPanel>`` unless
    noted. ``auto_handle_menus`` comes from ``<Flags0C>``; the
    ``can_*``/``transparent`` fields come from ``<Flags12>``.
    """

    # The custom Window title, from the file's ``<TITL>`` block; None when the
    # file has none: the window's title is then the VI's name ("Same as VI name").
    window_title: str | None = None
    # The window's saved bounds ``(left, top, right, bottom)`` in screen pixels,
    # from the front panel heap (not ``<LVSR>``); None when the file records none.
    window_bounds: tuple[int, int, int, int] | None = None
    show_title_bar: bool = False  # ShowTitleBar
    show_menu_bar: bool = False  # ShowMenuBar
    show_toolbar: bool = False  # ToolBarVisible
    # ShowScrollBar: raw int, kept VERBATIM -- NOT remodeled. Really TWO
    # checkboxes (horizontal/vertical scroll bar): 3=both (default), 0=none,
    # 2=one. The bit<->axis mapping is unverified (insufficient corpus
    # samples showing every combination), so this stays the raw LVSR value
    # rather than a guessed enum/pair of bools.
    show_scrollbar: int | None = None  # ShowScrollBar
    auto_center: bool = False  # AutoCenter
    size_to_screen: bool = False  # SizeToScreen
    no_runtime_popup_menu: bool = False  # NoRuntimePopUp
    scale_with_window: bool = False  # ScaleProportn
    mark_return_button: bool = False  # MarkReturnBtn
    auto_handle_menus: bool = False  # AutoHndlMenus (<Flags0C>)
    can_close: bool = False  # WndCanClose (<Flags12>)
    can_resize: bool = False  # WndCanResize (<Flags12>)
    can_minimize: bool = False  # WndCanMinimize (<Flags12>)
    transparent: bool = False  # WndTransparent (<Flags12>)
    behavior: WindowBehavior = WindowBehavior.DEFAULT  # <Flags12>, see the enum


@dataclass
class ToolbarProps:
    """VI Properties -> Window Appearance -> hidden toolbar buttons, from
    ``<ButtonsHidden>``. Only the three NAMED attributes -- the rest of
    ``<ButtonsHidden>`` is unnamed ``ViBhBitN`` heap bits, deliberately
    skipped (see ``VIProperties`` docstring).
    """

    hide_run_button: bool = False  # RunButton
    hide_abort_button: bool = False  # AbortButton
    hide_free_run_button: bool = False  # FreeRunButton


@dataclass
class InstanceProps:
    """VI Properties instance/poly-VI flags, from ``<Execution2>``."""

    is_system_vi: bool = False  # SystemVI
    show_poly_selector: bool = False  # ShowPolySelector
    hide_instance_caption: bool = False  # HideInstanceVICaption
    draw_instance_icon: bool = False  # DrawInstanceIcon
    remote_panel: bool = False  # RemotePanel


@dataclass
class KindProps:
    """What ROLE the user made this VI. All user-configured, but set
    outside the LVSR VI-Properties dialog (control-editor Type Def dropdown,
    connector-pane Dynamic Dispatch, save options) -- so grouped as its own
    sub-struct alongside Execution/Window/Toolbar/Instance. (Formerly part
    of the mislabeled ``VIStructure`` facet.)
    """

    # TypeDefVI + StrictTypeDefVI
    typedef_status: TypedefStatus = TypedefStatus.NOT_A_TYPEDEF
    dynamic_dispatch: bool = False  # DynamicDispatch
    source_only: bool = False  # SourceOnly (<Execution2>)
    has_no_block_diagram: bool = False  # HasNoBD
    is_instance_vi: bool = False  # InstanceVI (<Execution2>)


@dataclass
class VIHealth:
    """Emergent compile-health STATE -- the ONLY non-choice VI facet (all
    False for a healthy VI). A SIBLING facet to ``VIProperties`` (graph
    ``_vi_health`` / ``VIContext.health``), never nested. Was
    ``VIStructure``; its kind fields moved into ``VIProperties.kind``.
    """

    bad_node: bool = False  # BadNode
    bad_subvi: bool = False  # BadSubVI
    bad_subvi_link: bool = False  # BadSubVILink
    bad_compile: bool = False  # BadCompile
    broken_poly: bool = False  # BrokenPolyVI

    @property
    def is_broken(self) -> bool:
        return any(
            [
                self.bad_node,
                self.bad_subvi,
                self.bad_subvi_link,
                self.bad_compile,
                self.broken_poly,
            ]
        )


@dataclass
class VIProperties:
    """VI Properties dialog settings read from the main XML's ``<LVSR>``
    block -- comprehensive named flags, grouped to match the dialog's own
    pages. Only unnamed heap bits (``ViBhBitN``/``InStBitN``/``ViFpBitN``/
    ``WndBitN``/``WndFloatUnk*``) and opaque transient masks (``*Mask``/
    ``UndoRedo*``/watermarks/``State``) are excluded.

    ``kind`` (what ROLE the VI plays -- see ``KindProps``) is a sub-struct
    here, like execution/window/toolbar/instance. Compile-HEALTH (an
    emergent STATE, not a choice) is the separate ``VIHealth`` facet -- a
    sibling to this whole dataclass, never nested inside it.
    """

    # "Major.Minor.Bugfix", e.g. "21.0.0" -- from <Version Major Minor Bugfix>.
    lv_version: str | None = None
    # The VI kind in LabVIEW's words, decoded from <Instrument Type> by
    # ``models.VIKind``: "VI", "Global VI", "Control", "Polymorphic VI", or
    # "unknown (code N)" for a code that is not a known kind.
    vi_type: str | None = None
    # The Documentation page's Help Website URL, from the ``HLPW`` block ('' when
    # the VI records none).
    help_url: str = ""
    lock_state: LockState = LockState.UNLOCKED
    execution: ExecutionProps = field(default_factory=ExecutionProps)
    window: WindowProps = field(default_factory=WindowProps)
    toolbar: ToolbarProps = field(default_factory=ToolbarProps)
    instance: InstanceProps = field(default_factory=InstanceProps)
    kind: KindProps = field(default_factory=KindProps)

    @property
    def is_global_vi(self) -> bool:
        """Whether the VI is a Global VI (stored kind code 4)."""
        return self.vi_type == VIKind.GLOBAL.label


def bool_str(v: bool) -> str:
    """Lowercase display form of a bool VI-Properties/VIHealth flag value
    (``"false"``/``"true"``) -- NOT Python's ``str(bool)`` (``"False"``/
    ``"True"``). The ONE shared formatter for a curated flag's old/new value, e.g. in
    ``diff._diff_vi_properties``/``_diff_vi_health``."""
    return "true" if v else "false"


# Curated boolean ``ExecutionProps`` (VI Properties -> Execution page) flags
# -> display label -- the ONE canonical set of high-signal BOOLEAN settings
# that actually change VI behaviour. NOT every ``ExecutionProps`` field --
# window/toolbar cosmetics are deliberately excluded noise (see
# ``VIProperties``'s own docstring); ``priority``/``reentrancy``/
# ``exec_system`` are ENUM-valued (like ``lock_state``) and are handled
# separately everywhere -- an enum transition in diff, an enum row in
# describe/the popover -- NEVER folded into this bool-flag map. Drives
# ``diff.py``'s ``_PROPERTY_BOOL_FIELDS`` and the render-viewer's status
# chips (``render/properties_panel.py``) -- one edit changes both surfaces.
CURATED_PROPERTY_FLAGS: dict[str, str] = {
    "run_when_opened": "run-on-open",
}

# Curated boolean ``KindProps`` (``VIProperties.kind``) flags -> display
# label (lowercase, hyphenated). Drives
# ``diff.py``'s ``_KIND_BOOL_FIELDS`` and the render-viewer's status chips --
# one edit changes both surfaces. ``typedef_status`` is handled separately
# everywhere (an enum transition, not a bool flag).
CURATED_KIND_FLAGS: dict[str, str] = {
    "dynamic_dispatch": "dynamic-dispatch",
    "source_only": "source-only",
    "has_no_block_diagram": "no-block-diagram",
    "is_instance_vi": "instance-vi",
}

# Curated boolean ``VIHealth`` flags -> display label (lowercase,
# hyphenated). Drives ``diff.py``'s ``_HEALTH_BOOL_FIELDS`` and the
# render-viewer's status chips -- one edit changes both surfaces.
CURATED_HEALTH_FLAGS: dict[str, str] = {
    "is_broken": "broken",
}


def vi_properties_to_dict(p: VIProperties) -> dict:
    """Canonical JSON shape for a ``VIProperties``: full nested groups
    (``execution``/``window``/``toolbar``/``instance``/``kind``, each a
    faithful ``dataclasses.asdict`` -- they have no nested Enum/dataclass
    fields of their own EXCEPT ``execution``'s ``priority``/``reentrancy``/
    ``exec_system``, ``window``'s ``behavior`` and ``kind``'s
    ``typedef_status``), with every Enum field
    (``lock_state`` plus those four) unwrapped to its string value
    (``dataclasses.asdict`` alone wouldn't convert them). The ONE converter
    both the render viewer's SVG data attrs (``render/__init__.py``'s
    ``_vi_properties_data_attrs``) and the netlist JSON IR (``netlist.py``'s
    ``netlist_to_dict``) call, so the two surfaces can't drift into
    different shapes."""
    d = dataclasses.asdict(p)
    d["lock_state"] = p.lock_state.value
    d["execution"]["priority"] = p.execution.priority.value
    d["execution"]["reentrancy"] = p.execution.reentrancy.value
    d["execution"]["exec_system"] = p.execution.exec_system.value
    d["window"]["behavior"] = p.window.behavior.value
    d["kind"]["typedef_status"] = p.kind.typedef_status.value
    return d


def vi_health_to_dict(h: VIHealth) -> dict:
    """Canonical JSON shape for a ``VIHealth``: every field, PLUS the
    derived ``is_broken`` property (``dataclasses.asdict`` alone omits it --
    it isn't a dataclass field). The ONE converter both the render viewer's
    SVG data attrs and the netlist JSON IR call."""
    d = dataclasses.asdict(h)
    d["is_broken"] = h.is_broken
    return d


@dataclass(frozen=True)
class FrontPanelPane:
    """A pane of the front panel: its front-panel object uid and the text of its
    label (None when it has none)."""

    uid: str
    label: str | None = None


@dataclass(frozen=True)
class FrontPanelFreeLabel:
    """A free label on the front panel: its front-panel object uid and its text."""

    uid: str
    text: str


class VIContext(BaseModel):
    """Complete VI context for code generation."""

    model_config = {"arbitrary_types_allowed": True}

    name: str
    library: str | None = None
    qualified_name: str | None = None
    inputs: list[Terminal] = []
    outputs: list[Terminal] = []
    # Front-panel controls / indicators NOT wired to the connector pane: they
    # take no part in how a caller wires the VI, but the VI still reads / drives
    # them. In interface order, like ``inputs`` / ``outputs``.
    off_pane_inputs: list[Terminal] = []
    off_pane_outputs: list[Terminal] = []
    constants: list[Constant] = []
    labels: list[Label] = []
    terminals: list[TerminalRef] = []
    data_flow: list[Wire] = []
    subvi_calls: list[SubVICall] = []
    poly_variants: list[str] = []
    # User-settable VI Properties (Protection/Execution/…/Kind) from <LVSR>.
    properties: VIProperties = VIProperties()
    # Compile-health (emergent state, not a user setting) -- a SIBLING facet
    # to ``properties``, never nested inside it.
    health: VIHealth = VIHealth()
    # Connector-pane PATTERN number (FPHb conId) — key into the pattern-geometry
    # table for a faithful pane render. None when the VI has no connector pane.
    connector_pattern_id: int | None = None
    # The VI's own documentation text (STRG/DSTM), including any callee-propagated
    # description — the hover-help body. See VINode.description.
    description: str | None = None
    # The ``Language`` of the VI's own ``vers`` resource, as stored.
    language: int | None = None
    # Every pane of the front panel and every free label on it, in the order the
    # panel's object lists hold them.
    panes: list[FrontPanelPane] = []
    front_panel_labels: list[FrontPanelFreeLabel] = []


# ============================================================
# VI metadata types (dataclasses)
# ============================================================


@dataclass
class PolyInfo:
    """Polymorphic VI metadata."""

    is_polymorphic: bool = True
    # The variants' qualified names as the wrapper's own link table records them.
    variants: list[str] = field(default_factory=list)
    # The dep-graph key (the identity) of each variant that is a dependency of the
    # wrapper, in the recorded order; empty until the wrapper's dependencies load.
    variant_keys: list[str] = field(default_factory=list)
    selectors: list[str] = field(default_factory=list)


@dataclass
class VIMetadata:
    """VI metadata from main XML -- IDENTITY only (library/qualified_name/
    owning_libraries/description). VI Properties/VIHealth are separate,
    sibling name-keyed facets on the graph (``_vi_properties``/
    ``_vi_health``), NOT fields here -- see ``InMemoryVIGraph.__init__``.
    """

    library: str | None = None
    qualified_name: str | None = None
    # Ownership chain from ``<LIBN>`` (owning .lvlib/.lvclass, outermost first) —
    # for a DISPLAY class-qualified name; see VINode.owning_libraries.
    owning_libraries: list[str] = field(default_factory=list)
    # The VI's own documentation text (STRG/DSTM), shown in the hover help box.
    description: str | None = None
    # The ``Language`` of the VI's own ``vers`` resource, as stored.
    language: int | None = None


@dataclass
class VIDotNetAssemblies:
    """The .NET assemblies a VI calls (from its ``DNVA`` / ``DNDA`` link records)
    and why any such record could not be read. A sibling facet of ``VIMetadata``,
    keyed by VI like it."""

    assemblies: list[DotNetAssembly] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)


# ============================================================
# Source/Destination info types (returned by context queries)
# ============================================================


@dataclass
class SourceInfo:
    """Source terminal info from an incoming edge."""

    src_terminal: str
    src_parent_id: str
    src_parent_name: str | None = None
    src_parent_kind: str | None = None
    src_slot_index: int | None = None


@dataclass
class DestinationInfo:
    """Destination terminal info from an outgoing edge."""

    dest_terminal: str
    dest_parent_id: str
    dest_parent_name: str | None = None
    dest_parent_kind: str | None = None
    dest_slot_index: int | None = None


# ============================================================
# Query result types (returned by graph queries)
# ============================================================


@dataclass
class StubTerminalInfo:
    """Terminal info for a stub VI."""

    name: str
    type: str


@dataclass
class StubVIInfo:
    """Info about a stub VI (missing dependency)."""

    name: str
    vilib_path: str | None = None
    python_hint: str | None = None
    inputs: list[StubTerminalInfo] = field(default_factory=list)
    outputs: list[StubTerminalInfo] = field(default_factory=list)
    input_types: list[str] = field(default_factory=list)
    output_types: list[str] = field(default_factory=list)


# ============================================================
# Class hierarchy types (docs: class landing pages + navigation)
# ============================================================


@dataclass
class ClassFieldEntry:
    """One private-data field on a class's Properties list.

    ``inherited`` distinguishes fields declared on this class (own, from the
    class's own private-data cluster) from fields declared on an ancestor
    class (inherited, present because LabVIEW nests the parent's private
    data cluster as the first field of the child's).
    """

    field: ClusterField
    inherited: bool


@dataclass
class ClassHierarchyInfo:
    """Hierarchy info for one loaded LabVIEW class.

    The class names are fully-qualified (``"X.lvclass"``, or
    ``"Lib.lvlib:X.lvclass"`` for library-nested classes). ``methods`` holds the
    keys (the identity) of the loaded VIs the class owns, ordered by display name;
    ``methods`` and ``child_classes`` only include entries that are themselves
    loaded/documented (no dangling links).
    """

    classname: str
    parent_class: str | None
    child_classes: list[str]
    methods: list[str]
    fields: list[ClassFieldEntry]


@dataclass
class MethodAccessInfo:
    """Access-scope info for a class method VI, from its owning class.

    ``scope`` is one of the scopes LabVIEW class items are parsed with today
    ("public" / "protected" / "private" / "community" — see
    ``structure.SCOPE_MAP``).

    ``is_static`` / ``must_override`` / ``must_call_parent`` mirror
    ``structure.LVMethod``'s same-named fields — carried onto the "owns" edge
    at load time (``loading.load_lvclass``) so this per-VI query surfaces
    them without a second class-file parse.
    """

    vi_name: str
    scope: str
    # ``is_accessor``: the class lists the VI in a property folder (named
    # ``accessor_field``); ``accessor_type`` is "getter" or "setter" from the
    # VI's own connector pane, None when the pane is neither. ``accessor_path``
    # is the property's path in the class's project tree
    # (``structure.LVMethod.property_path``), the name a class Property Node row
    # gives it.
    is_accessor: bool
    accessor_type: str | None
    accessor_field: str | None
    accessor_path: str | None = None
    is_static: bool = False
    must_override: bool = False
    must_call_parent: bool = False


@dataclass
class MethodOverrideInfo:
    """Bidirectional override links for a class method VI.

    ``overrides`` is the key of the immediate parent class's same-named method
    (if it is itself a documented VI). ``overridden_by`` is the keys of every
    immediate child class's same-named method that is documented, ordered by
    display name.
    """

    vi_name: str
    overrides: str | None
    overridden_by: list[str]
