"""Shared dataclasses for parser module."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from ..dotnet_types import DotNetAssembly, DotNetType
from ..key_binding import KeyBinding
from ..library_folders import is_symbolic_root
from ..models import (
    ClusterField,
    DisableStructureKind,
    EventFrame,
    EventRegRow,
    FixedPointFormat,
    LoopKind,
    LVType,
    PaneSlot,
    SequenceKind,
    TimedParts,
    Tunnel,
    UnwritableValue,
)
from ..refnum_tag import RefnumTag, RefnumTagNode
from .layout import ClusterGeom
from .link_table import (
    DotNetAssemblyRecordFailure,
    SharedVariableLink,
    SharedVariableRecordFailure,
)
from .utils import FP_HIDDEN

if TYPE_CHECKING:
    from .layout import Layout

# Panels saved before this LabVIEW (major, minor) version store a container's
# children in the space of the pane that holds the container.
CONTAINER_SPACE_SINCE = (8, 6)


def children_in_container_space(lv_version: str | None) -> bool:
    """Whether a container's children (a grouper's, a tab control's page's) are
    stored relative to the container: from LabVIEW 8.6, and when the file records
    no version or a non-numeric one; before it they are in the space of the pane
    that holds the container."""
    if lv_version is None:
        return True
    major, _, rest = lv_version.partition(".")
    minor = rest.partition(".")[0] or "0"
    if not (major.isdigit() and minor.isdigit()):
        return True
    return (int(major), int(minor)) >= CONTAINER_SPACE_SINCE


_Coord = TypeVar("_Coord", int, float)


def children_origin(
    container_local: bool,
    container_origin: tuple[_Coord, _Coord],
    outer: tuple[_Coord, _Coord],
) -> tuple[_Coord, _Coord]:
    """The ``(x, y)`` to add to the stored position of a container's children:
    the container's own origin when they are stored relative to it
    (``container_local``, see :func:`children_in_container_space`), else the
    ``outer`` shift its own position carries."""
    return container_origin if container_local else outer


def moved_bounds(
    bounds: tuple[_Coord, _Coord, _Coord, _Coord], shift: tuple[_Coord, _Coord]
) -> tuple[_Coord, _Coord, _Coord, _Coord]:
    """``bounds`` ``(top, left, bottom, right)`` moved by ``shift`` ``(x, y)``."""
    x, y = shift
    return (bounds[0] + y, bounds[1] + x, bounds[2] + y, bounds[3] + x)


@dataclass
class ParsedType:
    """Type info extracted from XML - clean, no TypeID strings.

    This is the parser's output format for types. It contains everything
    that can be determined from the single VI's XML, without loading
    external files.

    The graph layer enriches this to LVType by adding:
    - values (enum members from vilib_resolver)
    """

    kind: str  # "primitive", "cluster", "array", "typedef_ref"
    type_name: str  # "Path", "Cluster", "NumInt32"
    typedef_name: str | None = None  # Qualified: "sysdir.llb:Type.ctl"
    typedef_file: str | None = None  # The typedef's own file: "Type.ctl"
    ref_type: str | None = None  # "UDClassInst", "Queue", etc.
    server_class: str | None = None  # a generic reference's VI Server class name
    class_id: int | None = None  # its stored class number when no class names it
    classname: str | None = None  # "Lib.lvlib:TestCase.lvclass"
    class_file: str | None = None  # The class's own file: "TestCase.lvclass"
    fields: list[ClusterField] | None = None  # Recursive cluster fields
    enum_values: dict | None = None  # {name: EnumValue} from VCTP
    element_type: ParsedType | None = None  # Array element type (recursive)
    value_type: ParsedType | None = None  # Map value type (recursive)
    dimensions: int | None = None  # Array dimension count
    # Array size per dimension (None: variable)
    dimension_sizes: tuple[int | None, ...] | None = None
    fixed_point: FixedPointFormat | None = None  # FixedPoint: its format
    # A number with units: its (base unit id, power) pairs
    unit: tuple[tuple[int, int], ...] | None = None
    measure_flavor: str | None = None  # MeasureData flavor (waveform/digital data)
    user_event_name: str | None = None  # User Event refnum: its data type label
    ref_ident: str | None = None  # A reference's stored class: "Task", "Instr"
    ref_type_name: str | None = None  # The library that owns it: "NIDAQ"
    tag_code: int | None = None  # An I/O name type: its stored tagType
    tag_ident: str | None = None  # A user-defined I/O name type's own Ident
    event_rows: tuple[EventRegRow, ...] | None = None  # Event Registration rows
    dotnet_type: DotNetType | None = None  # .NET node terminal: its .NET type
    unreadable: str | None = None  # Why the type's descriptor could not be read
    pane: tuple[PaneSlot, ...] | None = None  # A Function type: its connector pane
    pane_pattern: int | None = None  # A Function type: its pane pattern id
    descriptor_label: str | None = None  # The label its type descriptor records
    type_id: int | None = None  # The type's position in its VI's type table


@dataclass
class ParsedNode:
    """A node in the block diagram (SubVI call, primitive, or terminal).

    This is the base class. Subclasses in node_types.py add type-specific fields.
    """

    uid: str
    node_type: str  # XML class: "iUse", "prim", "cpdArith", "aBuild", etc.
    name: str | None = None
    label: str | None = None  # LabVIEW label (partID 16), see extract_label
    # Whether that label is shown (``extract_label_shown``); True when there is no
    # label, which has nothing to hide.
    label_visible: bool = True
    caption: str | None = None  # LabVIEW caption (partID 82), see extract_caption
    # The pair object an In Place Element border node is stored with (the
    # ``<poser uid>`` of its two halves); None for any other node.
    poser_uid: str | None = None


@dataclass
class ParsedConstant:
    """A constant value on the block diagram."""

    uid: str
    type_desc: str
    # The value as hex; None when the block diagram holds none (the VI keeps it in
    # its default data, which is not decoded).
    value: str | None
    # The label LabVIEW shows with the constant: its text when it is shown, else None.
    label: str | None = None
    # The label's text whether or not it is shown, and whether it is shown (the
    # constant has no label part: no text, not shown).
    label_text: str | None = None
    label_visible: bool = False
    caption: str | None = None  # LabVIEW caption (partID 82), see extract_caption
    # Why ``value`` is None although the VI's default data was looked in: the part
    # of it that is not read (a tag, a type). None when it was not looked in.
    value_gap: str | None = None
    # Raw printf-style display-format string from the constant's own numeric
    # label part (e.g. '%.0x' = hex, '%.2f' = 2 decimal digits), verbatim
    # from the DCO's ddo/partsList/numLabel/format XML element. None when
    # the constant isn't numeric or carries no explicit format (LabVIEW
    # default decimal display). Interpreted at render time — the parser
    # does not decide what it means.
    display_format: str | None = None
    # The unit label of a number with units (``mm``): its text whether or not it is
    # shown, and whether it is shown (no unit label part: no text, not shown).
    unit_label: str | None = None
    unit_label_visible: bool = False
    # True when a cluster/array constant is drawn COLLAPSED ("View As Icon") —
    # its DDO ``objFlags`` bit 0x10000000. A collapsed constant shows a compact
    # icon, NOT its members/elements (LabVIEW cannot shrink a value's natural
    # height, so a small box is a collapse, never squashed content).
    collapsed: bool = False
    # A RING constant's items, from its own ``stdRing`` ddo: the item labels
    # (``multiLabel`` ``<buf>``) and, when they differ from the ordinals, the
    # item values (``ringSparseValues``). The VI's type map only knows the
    # ring's integer representation, so these are where its items live. Empty
    # for every other constant.
    ring_labels: list[str] = field(default_factory=list)
    ring_values: list[int] = field(default_factory=list)
    # The ring's disabled item numbers (``ringDisabledIndicies``); empty for none.
    ring_disabled: list[int] = field(default_factory=list)
    # The flag on the constant's ``typeDef`` ddo (for an array, its element's)
    # that its default value matches the type definition's: True, False, or None
    # when the file stores none (also for any other constant).
    default_matches_typedef: bool | None = None
    # The tag parts of a reference constant, an array of them or a cluster with
    # reference fields (``stdTag``); None when it holds none.
    refnum_tags: RefnumTagNode | None = None
    # A class constant's class (``Lib.lvlib:Class.lvclass``, from its default
    # data's ``LibName``) and the ``LibVersion`` text stored beside it; None for
    # any other constant.
    value_class: str | None = None
    value_class_version: str | None = None


@dataclass
class ParsedWire:
    """A wire connecting terminals."""

    uid: str
    from_term: str
    to_term: str
    # The text typed into the wire's Description box ("" for none). A signal with
    # several destinations is several wires, each carrying the signal's text.
    description: str = ""


@dataclass
class ParsedFPTerminal:
    """A front panel terminal (VI input or output)."""

    uid: str
    fp_dco_uid: str  # Links to front panel control/indicator
    name: str | None = None
    is_indicator: bool = False  # True = output, False = input (control)
    parsed_type: ParsedType | None = None  # Type info from same VI's XML


@dataclass
class ParsedTerminalInfo:
    """Detailed info about a terminal for graph-native representation."""

    uid: str
    parent_uid: str
    index: int  # Position in parent's termList
    is_output: bool  # True if output terminal (data flows out)
    parsed_type: ParsedType | None = None  # Type info from same VI's XML
    name: str | None = None  # Terminal name (from FP, primitive ref, or SubVI)
    inverted: bool = False  # DCO objFlags bit 16: "Not" applied to this terminal
    # Index Array: DCO objFlags bit 16 on an index terminal, indexing disabled.
    indexing_disabled: bool = False
    # The uid of the DCO this terminal's ``<dco>`` element names. Terminals
    # that name the same DCO are one value (an In Place Element structure's
    # In/Out Element port and its border node's cluster/array/index terminal).
    dco_uid: str | None = None
    # Why the .NET type a .NET node's terminal passes could not be read, when the
    # VI records a name that does not decode.
    dotnet_type_unreadable: str | None = None
    # The terminal is hidden (Visible Items): bit 0x800000 of its ``<term>``
    # ``objFlags`` (``parser/flags.py``).
    hidden: bool = False
    # An XNode terminal's numeric ``<id>`` (``parser/utils.py``
    # ``extract_xtunnel_id``): a Timed Loop data node's names the field of its state
    # the terminal shows.
    xtunnel_id: int | None = None


class ParsedWiringRule(IntEnum):
    """Terminal wiring rule - controls required/recommended/optional status.

    ``IntEnum`` so a member IS its LabVIEW wiring-rule int (0-4): it compares
    equal to the raw ``Terminal.wiring_rule`` value and serializes as that int,
    while giving the value set a name, iteration, and value->name lookup.
    """

    INVALID = 0
    REQUIRED = 1
    RECOMMENDED = 2
    OPTIONAL = 3
    DYNAMIC_DISPATCH = 4


# TunnelMapping moved to graph_types.Tunnel - import from there


@dataclass
class ParsedLoopStructure:
    """A loop structure (while or for) on the block diagram.

    Contains:
    - Loop boundary terminals that connect to tunnels
    - Tunnel mappings linking outer<->inner terminals
    - Reference to inner diagram containing loop body operations
    - Stop condition terminal (for while loops)
    - Stop condition polarity (for while loops)
    """

    uid: str
    loop_type: LoopKind
    boundary_terminal_uids: list[str] = field(default_factory=list)
    tunnels: list[Tunnel] = field(default_factory=list)
    inner_diagram_uid: str | None = None
    inner_node_uids: list[str] = field(default_factory=list)
    stop_condition_terminal_uid: str | None = None  # While loop stop (lTst)
    iteration_terminal_uid: str | None = None  # The iteration terminal i (lCnt)
    # While loop conditional-terminal polarity. True = Continue-if-True
    # (loop keeps running while the condition is True; stops when False).
    # False (default) = Stop-if-True (loop stops when the condition is
    # True). Derived from loopTestDCO's own <objFlags> bit 16. See
    # .tmp/task19_findings.md for the data evidence establishing this
    # polarity: bit 16 SET -> Stop-if-True, bit 16 CLEAR -> Continue-if-True
    # (the opposite of TERMINAL_DCO_INVERTED's meaning on cpdArith
    # terminals, where bit 16 set means "invert").
    stop_condition_inverted: bool = False
    # For-loop parallelism -- True when the forLoop element has a child
    # <ParForWorkers uid=.../>. Always False for while loops.
    parallel: bool = False
    # <ParForNumStaticWorkers>, hex-parsed (e.g. "08" -> 8); None when absent
    # or 0 (no static worker count configured).
    parallel_static_workers: int | None = None
    # Border-terminal KINDS ("i"/"N"/"cond") the developer HID via LabVIEW's
    # "Visible Items" (objFlags bit 0x800000 on the terminal's inner sRN term).
    # Empty when every terminal is shown (the common case). The renderer omits
    # a hidden terminal's glyph; see loop.py::_hidden_border_terminals.
    hidden_border_terminals: frozenset[str] = field(default_factory=frozenset)
    # This loop's own saved background fill, decoded from its inner diagram's
    # DIRECT-CHILD ``<bgColor>`` (``parser.utils.heap_color``). None when
    # absent/unparseable (falls back to the theme default fill).
    bg_color: str | None = None
    # Timed Loop only: its four data nodes as the file names them on the loop, and
    # the number of diagrams (frames) it holds; None / 1 for any other loop.
    timing: TimedParts | None = None
    diagram_count: int = 1


from ..models import CaseFrame, SequenceFrame, SequenceLocal  # noqa: E402


@dataclass
class ParsedDecomposeRecomposeStructure:
    """An In Place Element Structure on the block diagram.

    Decomposes a cluster/array/DVR into fields at entry, executes inner
    operations that modify those fields, then recomposes at exit.
    In Python codegen, this is transparent (no control flow) — just field
    access and in-place write-back.
    """

    uid: str
    tunnels: list[Tunnel] = field(default_factory=list)
    inner_node_uids: list[str] = field(default_factory=list)


@dataclass
class SelectorTable:
    """A case structure's stored selector-value table from the dataspace DFDS.

    LabVIEW does not store per-frame selector labels in the block-diagram heap;
    it stores them once, in the default-data space (the main ``*.xml``), as a
    ``DataFill`` cluster of shape::

        {I32 displayed_frame, I32 range_count,
         Array[Cluster{I32 start, I32 end, U8, U8, I16 diagram_idx}],
         Array[String] value_strings,
         Cluster trailer}

    For a STRING selector ``start``/``end`` index ``value_strings`` (a frame can
    match several strings); otherwise they are literal numeric/enum values. A
    frame's index is ``diagram_idx``; the frame that appears in no range is the
    (implicit) Default. ``displayed_frame`` is the frame LabVIEW last showed.
    """

    type_id: int
    displayed_frame: int
    #: (start, end, diagram_idx) — inclusive value range → frame index
    ranges: list[tuple[int, int, int]] = field(default_factory=list)
    #: value strings for a string selector; empty for numeric/enum/boolean
    strings: list[str] = field(default_factory=list)

    @property
    def has_strings(self) -> bool:
        return bool(self.strings)


class SelectorKind(StrEnum):
    """What a case structure's selector terminal carries, as far as framing its
    values goes."""

    BOOLEAN = "boolean"
    INTEGER = "integer"
    STRING = "string"
    ENUM = "enum"
    ERROR = "error"


@dataclass
class ParsedCaseStructure:
    """A case structure on the block diagram."""

    uid: str
    selector_terminal_uid: str | None = None
    selector_type: SelectorKind | None = None
    frames: list[CaseFrame] = field(default_factory=list)
    tunnels: list[Tunnel] = field(default_factory=list)
    # VCTP index of the caseSel selector-value type (``typeDesc TypeID(N)``).
    # Assigned in DCO-enumeration order, so it orders cases consistently with
    # the dataspace ``DataFill`` TypeID order — used to correlate each case to
    # its ``SelectorTable``.
    selector_vctp_index: int | None = None
    # True when the heap stores the selector values (``SelectRangeArray32``,
    # LabVIEW 2010+), so ``SelectDefaultCase`` is authoritative. False when they
    # live only in the dataspace table: the heap then records no default at all.
    selector_values_in_heap: bool = False
    # The select node's ``tdOffset`` — a client index into the dataspace type
    # map (TM80). Adding the TM80 ``IndexShift`` yields the TypeID of THIS case's
    # ``DataFill`` selector table, so each case maps DIRECTLY to its table (no
    # positional guess; orphan tables from deleted cases are simply unreferenced).
    selector_table_offset: int | None = None
    # Frame LabVIEW last displayed (from the correlated SelectorTable). None if
    # no table correlated. Consumed by the renderer's faithful initial view.
    displayed_frame: int | None = None
    # "Case Insensitive Match" enabled (string selectors). Default matching is
    # case-sensitive; LabVIEW 2015+ shows an "A=a" badge when this is set.
    case_insensitive: bool = False


@dataclass
class ParsedDisableStructure:
    """A Diagram/Conditional Disable structure on the block diagram.

    Serialized as ``class="commentNode"`` in the heap -- the SAME element
    class name suggested a plain free-text comment might share, but every
    ``commentNode`` observed in the corpus (152 instances / 112 real VIs)
    carries subdiagrams; a plain label is a separate element
    (``class="label"``). See ``parser/nodes/disable.py:is_disable_structure``,
    which still gates on the actual structural feature (a ``diagramList`` of
    >=1 ``diag`` children) rather than trusting that invariant blindly.

    Frame-bearing like a case (each ``diag`` child is a frame; exactly one is
    "active") but has NO selector terminal -- the active frame is fixed at
    compile/edit time (the heap's ``activeDiag`` index, driven by a
    conditional-compile symbol for a Conditional Disable Structure, or by the
    user's Enable/Disable toggle for a plain Diagram Disable Structure), not
    chosen by a runtime wire value.
    """

    uid: str
    frames: list[CaseFrame] = field(default_factory=list)
    tunnels: list[Tunnel] = field(default_factory=list)
    # Index into ``frames`` of the enabled/active/accepted subdiagram (heap
    # ``activeDiag``, hex). Absent in the heap means 0 (zero-valued fields are
    # dropped); None only when the value was present but unparseable/out of
    # range. Drives the frame LABELS.
    active_frame: int | None = None
    # Index into ``frames`` of the default subdiagram (heap ``defaultDiag``, hex;
    # absent means 0, ``FF`` means none, which reads None). In a Conditional
    # Disable it is the frame with no condition.
    default_frame: int | None = None
    # Frame LabVIEW last displayed (heap ``dIdx``, range-checked) -- the saved
    # visible frame, which for a Conditional Disable can differ from the
    # enabled one. None for an out-of-range legacy ``dIdx``. See issue #30.
    displayed_frame: int | None = None
    # Which disable-family structure this is (detected from stored fields) --
    # drives the per-kind render styling.
    kind: DisableStructureKind = DisableStructureKind.DIAGRAM
    # Each Conditional Disable frame whose condition lvkit could not read in
    # full: (frame position, why). Its label shows the symbols and values it
    # read, with ``?`` for an operator it could not read.
    unread_conditions: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class ParsedFlatSequenceStructure:
    """A flat OR stacked sequence structure on the block diagram."""

    uid: str
    tunnels: list[Tunnel] = field(default_factory=list)
    frames: list[SequenceFrame] = field(default_factory=list)
    # Sequence locals, in heap list order (``seqLocDCOList``).
    sequence_locals: list[SequenceLocal] = field(default_factory=list)
    # Frame LabVIEW last displayed (heap ``dIdx``, range-checked). Only a
    # STACKED sequence stacks its frames, so this is None for a flat sequence
    # (which shows every frame) and None when ``dIdx`` is an out-of-range
    # legacy global-diagram ordinal. Consumed by the renderer's initial view.
    displayed_frame: int | None = None
    # Which sequence this is, straight from the XML class (``sequence.py``'s
    # ``seq_class``) -- NOT inferred from ``displayed_frame`` (that field is None
    # for a flat sequence AND for a stacked one with an out-of-range legacy
    # ``dIdx``, so it is not a clean proxy for this axis).
    kind: SequenceKind = SequenceKind.FLAT
    # Timed Sequence only: its four data nodes as the file names them; None for
    # a Flat or Stacked Sequence.
    timing: TimedParts | None = None


@dataclass
class ParsedEventStructure:
    """An Event Structure on the block diagram.

    Structurally close to a case structure — one frame ("diag") per
    registered event, border tunnels threading data through every frame —
    but the active frame is chosen at runtime by whichever event fires, not
    a selector wire. See parser/nodes/event.py.
    """

    uid: str
    frames: list[EventFrame] = field(default_factory=list)
    tunnels: list[Tunnel] = field(default_factory=list)
    # Frame LabVIEW last displayed (heap ``dIdx``), whose ``event_label``
    # came from the heap's own precomputed ``selString`` text — the
    # faithful initial view. None if ``dIdx`` was out of range.
    displayed_frame: int | None = None
    # uids of frames' Event FILTER Node (heap class ``eventDataNode``, same as
    # the Event Data Node — see module docstring), from the eventStruct's own
    # ``filterNodeList``. The renderer uses this to tell a frame's Filter Node
    # apart from its Data Node (same heap class, only this list says which is
    # which) so it draws the Filter Node's accent band on the opposite edge.
    filter_node_uids: frozenset[str] = field(default_factory=frozenset)


@dataclass
class ParsedConnectorPaneSlot:
    """A slot on the connector pane."""

    index: int  # Slot position (0-based)
    fp_dco_uid: str | None = None  # UID of the connected fPDCO
    # NB: a slot carries only its position + the fPDCO it connects. Direction,
    # wiring rule, and type are NOT stored here -- they are read per FP terminal
    # (is_indicator) and via the separate parse_connector_pane_types path.


@dataclass
class ParsedConnectorPane:
    """The VI's connector pane - defines its external interface."""

    pattern_id: int  # conId - identifies the connector pane pattern
    slots: list[ParsedConnectorPaneSlot] = field(default_factory=list)

    def get_connected_uids(self) -> list[str]:
        """Get UIDs of all controls/indicators connected to the pane."""
        return [s.fp_dco_uid for s in self.slots if s.fp_dco_uid]


@dataclass
class ParsedTypeDefRef:
    """A reference to a vilib TypeDef/custom control."""

    type_id: int
    name: str  # e.g., "System Directory Type.ctl"
    vilib_path: str  # e.g., "Utility/sysdir.llb"


@dataclass
class ParsedResolvedTypeDefValue:
    """A resolved typedef enum value with OS paths."""

    name: str
    description: str
    windows_path: str | None = None
    unix_path: str | None = None


ABSOLUTE_PATH_TYPE = 0


@dataclass
class ParsedDependencyRef:
    """A dependency recorded by LabVIEW in a LinkSavePathRef element.

    Spans every file type LabVIEW tracks: .vi, .lvclass, .ctl, .lvlib.
    """

    name: str  # Leaf filename, e.g., "TestCase.lvclass" or "listTestMethods.vi"
    path_tokens: list[str]  # Raw path tokens from LinkSavePathRef/String
    qualified_name: str | None = None  # e.g., "TestCase.lvclass:TestCase_Init.vi"
    # The recorded path's type: 0 absolute (a machine path, outside any project),
    # 1 relative to the calling file; None when the record does not say.
    path_type: int | None = None
    # The link record's kind (its four-letter ident: ``TDCC`` a typedef,
    # ``FPPI`` a class on the panel, ``VILB`` the VI's own class or library,
    # ...); None when the ref does not come from a link-table record.
    record: str | None = None
    # The record's link flag (``link_table._read_link_flag``): bit 2 marks a file
    # in the caller's own library or class, whose ``qualified_name`` omits the
    # owners the two share. None when the record's flag was not read.
    link_flag: int | None = None
    # The heap objects the record is for (``LinkOffsetList``: TDCC and IUVI
    # records), and the link table section it is in (``LIfp``, ``LIbd``, ``LIvi``).
    uids: tuple[int, ...] = ()
    section: str | None = None
    # A TDCC record's typedef: the flat type ids of the typedef instances its
    # ``uids`` are (``typedef_ties.typedef_type_ids``).
    type_ids: tuple[int, ...] = ()

    def get_relative_path(self) -> str:
        """Get a display string for the path tokens (display only).

        For vilib/userlib deps, returns the path relative to the library root.
        For caller-relative deps, returns the raw token join (leading empty
        strings appear as leading slashes — not a valid file path).

        Use ``resolve_against()`` for actual path resolution.
        """
        if self.path_tokens and is_symbolic_root(self.path_tokens[0]):
            return "/".join(self.path_tokens[1:])
        return "/".join(self.path_tokens)

    def absolute_path(self) -> Path | None:
        """The file an ABSOLUTE recorded path names on this machine: a
        drive-letter first token (``C``) is that drive on Windows, an empty
        first token the root of the current drive (``Path.cwd().anchor``).
        None for a relative or symbolic-root path, and for a drive letter on a
        machine without drives (it names no file here)."""
        tokens = self.path_tokens
        if (
            self.path_type != ABSOLUTE_PATH_TYPE
            or len(tokens) < 2
            or is_symbolic_root(tokens[0])
        ):
            return None
        head = tokens[0]
        if head == "":
            base = Path(Path.cwd().anchor)
        elif len(head) == 1 and head.isalpha() and os.name == "nt":
            base = Path(f"{head}:\\")
        else:
            return None
        return base.joinpath(*tokens[1:])

    def resolve_against(
        self,
        caller_file: Path,
        vilib_root: Path | None = None,
        userlib_root: Path | None = None,
        instrlib_root: Path | None = None,
    ) -> Path | None:
        """Resolve LabVIEW's LinkSavePathRef tokens to an absolute path.

        Convention: start at the caller file itself, then each leading
        empty string pops one level (1 empty -> caller's containing
        directory, 2 empties -> its parent, etc.). Non-empty tokens are
        appended as path components. If the first token is a symbolic root
        (``<vilib>``, ``<userlib>``, ``<instrlib>``, ``<resource>``, …), the
        configured root for it is the base instead; a symbolic root with no
        configured root returns None — such a dep lives outside the project and
        must never be treated as local or joined onto the caller's path.
        """
        tokens = self.path_tokens
        if not tokens:
            return None

        if tokens[0] == "<vilib>":
            if vilib_root is None:
                return None
            base: Path = vilib_root
            rest = tokens[1:]
        elif tokens[0] == "<userlib>":
            if userlib_root is None:
                return None
            base = userlib_root
            rest = tokens[1:]
        elif tokens[0] == "<instrlib>":
            if instrlib_root is None:
                return None
            base = instrlib_root
            rest = tokens[1:]
        elif is_symbolic_root(tokens[0]) or self.path_type == ABSOLUTE_PATH_TYPE:
            return None
        else:
            # Each leading empty = one '..' starting from the caller file
            empties = 0
            for tok in tokens:
                if tok == "":
                    empties += 1
                else:
                    break
            base = caller_file.absolute()
            for _ in range(empties):
                base = base.parent
            rest = tokens[empties:]

        if not rest:
            return None
        return (base / Path(*rest)).resolve()


@dataclass
class ParsedFPDCOType:
    """Type info for a front panel DCO (data container object)."""

    uid: str
    type_desc: str  # e.g., "TypeID(1)"


@dataclass
class ParsedFPDCOTypeMap:
    """Collection of FP DCO types from an FP XML file."""

    types: list[ParsedFPDCOType] = field(default_factory=list)

    def get_type(self, dco_uid: str) -> str | None:
        """Get typeDesc for a DCO by UID."""
        return next(
            (t.type_desc for t in self.types if t.uid == dco_uid),
            None,
        )


@dataclass(frozen=True)
class ParsedFPPartState:
    """One state of a ``bigMultiCosm`` part (an LED's off and on, a switch's
    up and down): the state's own bounds, literal colors and picture id."""

    bounds: tuple[int, int, int, int]  # top, left, bottom, right, part-local
    fg_color: str | None = None
    bg_color: str | None = None
    image_id: int | None = None


@dataclass(frozen=True)
class ParsedFPPart:
    """A constituent part of a composite front-panel control, with its geometry
    in the CONTROL'S OWN local coordinate space (the FPHb heap records these; the
    parser used to discard them). For an array control these carry the real
    layout the developer built: the index display (``part_id`` 8002), the caption
    (16), frame cosmetics, and the element type/cell (``part_id`` None, whose
    ``part_class`` is the element control type, e.g. ``stdNum``). A downstream
    view sizes the array from these instead of guessing constants.

    ``props`` carries the part's own control PROPERTIES straight from the heap
    (the scalar-valued children of its ddo) so a view can render the control
    accurately, not generically — e.g. a numeric element's ``StdNumMin`` /
    ``StdNumMax`` (data range), ``StdNumInc`` (increment), ``typeDesc``
    (representation). Empty for parts that carry none."""

    part_id: int | None  # LabVIEW partID; None for the array element's own ddo
    part_class: str  # e.g. "stdNum", "stdString", "label", "cosm"
    bounds: tuple[int, int, int, int]  # top, left, bottom, right, control-local
    props: dict[str, str] = field(default_factory=dict)
    # The part's OWN sub-parts (its nested `partsList`), each relative to THIS
    # part's top-left -- e.g. an array's index display is itself a numeric
    # control whose readout and spinner halves are sub-parts.
    parts: list[ParsedFPPart] = field(default_factory=list)
    # The part's own literal colors (``#RRGGBB``), when the heap records one;
    # None for a default/system color, which the view themes.
    fg_color: str | None = None
    bg_color: str | None = None
    # The picture ids of the part, in stored order: a ``cosm``/``label``/
    # ``numLabel`` has one, a ``multiCosm`` one per state, a ``bigMultiCosm``
    # one per ``states`` entry. A negative id is a built-in shape, a positive id
    # a picture embedded in the VI. They carry the control's look (Modern,
    # System, Silver; ``labview-binary-format.md`` "Front panel structure").
    image_ids: tuple[int, ...] = ()
    # The part's ``objFlags``; bit 0x8 is "hidden".
    flags: int = 0
    # A ``bigMultiCosm``'s per-state bounds, colors and picture, in stored order.
    states: tuple[ParsedFPPartState, ...] = ()
    # A ``multiLabel``'s texts, one per state, in stored order (a Boolean's
    # button text, a ring's items); empty for every other part.
    texts: tuple[str, ...] = ()
    # The literal color of a text part's first font run (``#RRGGBB``); None for
    # a system color or a part with no font run.
    text_color: str | None = None
    # The font of a text part's first font run; None for a part whose text has no
    # run (it is drawn in the default font).
    font: ParsedFPFont | None = None

    @property
    def hidden(self) -> bool:
        return bool(self.flags & FP_HIDDEN)


@dataclass(frozen=True)
class ParsedFPListbox:
    """A listbox's own table settings (``ddo`` children and its ``grid`` part).
    ``frozen_rows`` / ``label_pos_row`` are the grid's header-row settings;
    ``column_widths`` has one width per column; ``flags`` is ``listboxFlags``
    (not decoded)."""

    frozen_rows: int = 0
    label_pos_row: int = 0
    column_headers: tuple[str, ...] = ()
    column_widths: tuple[int, ...] = ()
    flags: int = 0
    border_color: str | None = None

    @property
    def has_header(self) -> bool:
        return self.frozen_rows > 0 and self.label_pos_row > 0


@dataclass
class ParsedFPControl:
    """A control or indicator on the front panel."""

    uid: str
    name: str
    control_type: str  # stdString, stdNumeric, stdBool, stdPath, stdEnum, etc.
    bounds: tuple[int, int, int, int]  # top, left, bottom, right
    is_indicator: bool = False  # True if output, False if input
    # The control's own ddo ``objFlags`` bit 0: how it LOOKS (an indicator is
    # drawn read-only). ``is_indicator`` follows the block diagram's terminal
    # (and so a cluster field or array element takes its container's); this is
    # the control's own.
    shows_as_indicator: bool = False
    # The control's own ddo ``objFlags`` also record how it starts: hidden
    # (Visible False), and the Disabled property's value (0 enabled, 2 disabled and
    # greyed out; None when the flags leave it open). See ``parser/flags.py``.
    starts_hidden: bool = False
    starting_enable_state: int | None = 0
    # A Boolean control's Mechanical Action (0-5, NI's order), from the same
    # ``objFlags``; None for any other control, or flags that name none.
    mechanical_action: int | None = None
    # For an array (``indArr``): the front-panel class of its element control
    # (``stdRing``, ``stdBool``, ``stdNum``, ...), and a Boolean element's
    # Mechanical Action; None for any other control.
    element_control_type: str | None = None
    element_mechanical_action: int | None = None
    # This control's own resolved LabVIEW type, from the VI's VCTP type map
    # (`type_mapping.parse_type_map_rich`) -- the SAME per-terminal machinery a
    # connector-pane terminal's type comes from. Real per-control identity
    # (a refnum's `ref_type`, an lvVariant's `Any`, ...) that `control_type`/
    # `parts` alone don't carry; resolved whenever the heap's own `typeDesc`
    # exists, whether or not this control has a serializable default (a
    # refnum's own type resolves even though a refnum has no default value).
    # None for an unresolved control or a VI whose VCTP was unreadable.
    lv_type: LVType | None = None
    default_value: str | None = None
    # Set when ``default_value`` shows an array (itself, or inside a cluster) whose
    # values were not kept because it is too large.
    unwritable: UnwritableValue | None = None
    # The stored bytes of ``default_value``, kept only when ``lv_type`` holds a
    # class instance: a class's private data is decoded once the class is loaded,
    # which happens after this parse (see ``graph.core._enrich_type``).
    default_raw: bytes | None = None
    # Whether the bytes ``default_value`` is read from equal the default of
    # ``lv_type`` (the bytes it saves when no ``DefaultData`` is written): decided
    # here once, by bytes, for every view. False when the default is not read.
    default_is_type_default: bool = False
    # A developer-set CAPTION (partID 82, see extract_caption) -- a display-
    # only alias, distinct from `name` (the LABEL, partID 16). Most controls
    # have none: a caption is something a developer sets deliberately, for a
    # more descriptive/exotic display string while keeping the underlying
    # label simple (e.g. for wiring/identification). `name` is ALWAYS the
    # label and is the only thing ever used for cluster-field IDENTITY/
    # matching (see layout._field_name/vi._parse_cluster_fields) -- caption
    # is for DISPLAY ONLY, and only when actually set.
    caption: str | None = None
    # Which caption text is SHOWN: the label (partID 16) and the caption
    # (partID 82) are alternatives a developer chooses between -- each has its
    # own hidden flag (objFlags bit 0x8). Verified on the real corpus: no
    # control shows both, and every visible caption sits on a control whose
    # label is hidden. Defaults suit a hand-built control (label shown).
    label_visible: bool = True
    caption_visible: bool = False
    # The unit a number with units is shown with (``mm``; part 65, see
    # ``utils.extract_unit_label``) and whether it is shown.
    unit_label: str | None = None
    unit_label_visible: bool = False
    enum_values: list[str] = field(default_factory=list)
    # A Combo Box saved with this many drop-down strings whose form is not decoded
    # (0: none, or not a Combo Box); ``enum_values`` is then empty.
    undecoded_strings: int = 0
    # The text typed into the control's Description box ("" for none): the first
    # string of the ddo's ``description`` (``parser/fp_starting_properties.py``).
    description: str = ""
    # The starting value of each settable property the control's ddo records and the
    # conversion decodes, by member name (``parser/fp_starting_properties.py``).
    starting_properties: dict[str, Any] = field(default_factory=dict)
    # A ring's own item values (``ringSparseValues``), parallel to
    # ``enum_values``, when they differ from the ordinals -- for an `indArr`,
    # its ring ELEMENT's. Empty for a ring numbered 0, 1, 2, ... and for every
    # non-ring control.
    ring_values: list[int] = field(default_factory=list)
    # The ring's disabled item numbers (``ringDisabledIndicies``, 0-based
    # positions in ``enum_values``); empty for none and for every non-ring
    # control.
    ring_disabled: list[int] = field(default_factory=list)
    # The ``typeDef`` ddo's ``kSLHDefaultValueMatchesCtlVI``: whether the
    # instance default value matches the type definition's: True, False, or None
    # when the file stores none (also for any other control).
    default_matches_typedef: bool | None = None
    # The tag part of a reference control (``stdTag``; for an array, of its
    # element); None for any other control.
    refnum_tag: RefnumTag | None = None
    # The keys bound to this control, in file order (the panel's
    # ``keyMappingList``); empty for none.
    key_bindings: tuple[KeyBinding, ...] = ()
    ddo_uid: str | None = None  # UID of the inner ddo element (for ctlRefConst lookup)
    # The uids of the controls a ``typeDef`` ddo wraps, outermost first: an event
    # names a typedef control by the wrapped control's uid. Empty for any other.
    wrapped_ddo_uids: tuple[str, ...] = ()
    children: list[ParsedFPControl] = field(default_factory=list)  # For clusters
    # Constituent parts with control-local geometry (array index display /
    # element cell / frame). Empty for simple scalar controls.
    parts: list[ParsedFPPart] = field(default_factory=list)
    # The PNG of each positive picture id its parts name (``fp_pictures``); an id
    # the VI stores no picture for is absent.
    pictures: dict[int, bytes] = field(default_factory=dict)
    # This control's REAL field geometry, decoded from the heap's own
    # front-panel-editor layout (`layout._cluster_field_geoms`) -- present when
    # `control_type == "stdClust"` (a standalone cluster, or a typedef-wrapped
    # one -- `.ctl` typedef controls included, see `layout._cluster_shape`), OR
    # when this is an `indArr` whose ELEMENT is a `stdClust` (the geometry
    # then describes one visible row's field layout). None for every other
    # control type, or when the heap carries no decodable `paneHierarchy`.
    # NOTE the coordinate convention differs from `bounds` above: `bounds` is
    # `(top, left, bottom, right)` (this module's convention); `ClusterGeom`'s
    # rects are `(x1, y1, x2, y2)` (the layout module's convention) relative
    # to this control's own (0, 0) at its NATIVE (`cluster_geom.width`/
    # `height`) size -- a consumer places/scales it into wherever it actually
    # draws this control (see `ClusterGeom`'s own docstring for the uniform-
    # scale contract).
    cluster_geom: ClusterGeom | None = None
    # For an `indArr` whose element is a SCALAR/enum (not `stdClust`, which
    # carries its own value through `children` instead): the display value an
    # unset/past-end row shows, decoded from a REPRESENTATIVE-ROW default the
    # heap stores as a `<DefaultData>` sibling of the array's own `<ddo>` --
    # one raw instance of the ELEMENT type (no array length prefix), distinct
    # from the array's own combined default (which this control's own
    # `default_value` already carries, and which is `[]`/empty for an array
    # saved with zero elements). Verified byte-exact against issue #101's
    # real `.ctl`: every disabled-row value on its reference screenshot,
    # numeric and enum-index alike, decodes from here, not from a generic
    # 0/False/first-enum type default. `None` when the heap carries no such
    # sibling (e.g. a control whose developer never set a custom element
    # default -- falls back to the type default, same as before).
    element_default_value: str | None = None
    # For an `indArr`: the ELEMENT's own resolved type (see `lv_type` above) --
    # an array of refnums/variants/etc. needs its element's type, not the
    # array's own (an ARRAY-kind `LVType`, unhelpful for drawing one element).
    # None for every non-array control.
    element_lv_type: LVType | None = None
    # For an `indArr` saved WITH elements: every element's own decoded value,
    # in index order -- a display string per scalar/enum element, a dict by
    # field name per cluster element (`_decode_element`'s structured breakdown,
    # recursively). Empty for an array saved with zero elements (whose rows
    # show `element_default_value` instead) and for every non-array control.
    element_values: list[object] = field(default_factory=list)
    # A numeric control's own LabVIEW display-format spec (its `numLabel`
    # part's `<format>`, e.g. `%#_g`, `%.0f`) -- for an `indArr`, its ELEMENT's.
    # None for every non-numeric control.
    number_format: str | None = None
    # For `control_type == "stdSlide"`: its own recorded `StdNumMin`/
    # `StdNumMax` range, decoded straight from the heap's `<StdNumMin>`/
    # `<StdNumMax>` element (a leading decimal, LabVIEW's own `-inf`/`inf`
    # "no bound set" sentinel, or a raw bit pattern -- see `vi._std_num_bound`).
    # None for every non-slide control. Unlike `lv_type`/`element_lv_type`,
    # there is no `element_slide_min`/`element_slide_max`: no real corpus
    # array-of-stdSlide was found, so an indArr's own element range is not
    # extracted (a future one would render with no thumb, the same as any
    # other unresolvable range, never a wrong one).
    slide_min: float | None = None
    slide_max: float | None = None
    # For ``control_type == "tabControl"`` in a pane's, page's or grouper's
    # object list: its pages in tab order, and the index of the page shown when
    # the VI was saved. Empty / None for every other control.
    tab_pages: list[ParsedFPTabPage] = field(default_factory=list)
    tab_selected: int | None = None
    # For a cluster: the objects of its own pane in stored order (first = topmost),
    # each a field control (the same object as in ``children``), a free decoration or
    # a free label, with bounds in the cluster's own space; empty for any other
    # control (``parser/fp_structure.py``).
    cluster_objects: list[ParsedFPObject] = field(default_factory=list)
    # For ``control_type == "listbox"``: its table settings; None otherwise.
    listbox: ParsedFPListbox | None = None


@dataclass(frozen=True)
class ParsedFPFont:
    """One row of the VI's font table, with the props that are settled
    (``parser/fp_fonts.py``): ``name`` is a real font name (None for a row that
    refers to a predefined font), ``predefined`` the number of the predefined
    font it is or refers to (0 Application, 1 System, 2 Dialog; None for a named
    font past the first three rows), ``size`` the size in points (None: the
    default size), ``bold`` whether it is drawn bold."""

    name: str | None
    predefined: int | None
    size: int | None
    bold: bool


@dataclass(frozen=True)
class ParsedFPFontRun:
    """One run of a free label's text: the character ``offset`` where it
    starts (0 when the file stores none), the index of its font in the VI's
    font table, and its literal text color (``#RRGGBB``, None when absent)."""

    offset: int
    font_id: int | None
    color: str | None


@dataclass(frozen=True)
class ParsedFPLabel:
    """A free label on a front panel (a text object that is not a control's
    own label). ``bounds`` is ``(top, left, bottom, right)`` in the space of
    the pane, tab page or grouper that holds it."""

    uid: str
    bounds: tuple[int, int, int, int]
    text: str
    fg_color: str | None
    bg_color: str | None
    starts_hidden: bool
    font_runs: list[ParsedFPFontRun]
    # The font of the first run (a label with several runs is drawn in it); None
    # for a label with no run.
    font: ParsedFPFont | None = None


@dataclass(frozen=True)
class ParsedFPDecoration:
    """A free decoration on a front panel. ``image_res_id`` is the stored
    number that says which shape it is; ``bounds`` is ``(top, left, bottom,
    right)`` in the space of the holder."""

    uid: str
    bounds: tuple[int, int, int, int]
    image_res_id: int
    fg_color: str | None
    bg_color: str | None
    # The decoration's own ``objFlags`` hidden bit: its Visible property starts False.
    starts_hidden: bool = False


@dataclass
class ParsedFPGrouper:
    """A group of front-panel objects. ``bounds`` is in the space of the
    holder; the bounds of ``objects`` are relative to the grouper's own
    top-left, as stored. List order is front to back."""

    uid: str
    bounds: tuple[int, int, int, int]
    objects: list[ParsedFPObject]
    # The grouper's own ``objFlags`` hidden bit: everything in it starts hidden.
    starts_hidden: bool = False


@dataclass(frozen=True)
class ParsedFPSubPanel:
    """A Subpanel control: it shows another VI's front panel and has no
    terminal. ``bounds`` is in the space of the holder; ``label`` (None when
    the file stores none) and ``parts`` -- the label, the content area, the
    edges and the frame -- are relative to the Subpanel's own top-left."""

    uid: str
    bounds: tuple[int, int, int, int]
    label: ParsedFPLabel | None
    parts: list[ParsedFPPart]
    # The Subpanel's own ``objFlags`` hidden bit: its Visible property starts False.
    starts_hidden: bool = False


ParsedFPObject = (
    ParsedFPControl
    | ParsedFPLabel
    | ParsedFPDecoration
    | ParsedFPGrouper
    | ParsedFPSubPanel
)


@dataclass
class ParsedFPTabPage:
    """One page of a tab control. ``bounds`` is as stored (tab-local); the
    page's ``objects`` keep the stored order, first = topmost."""

    name: str
    bounds: tuple[int, int, int, int]
    objects: list[ParsedFPObject]


@dataclass
class ParsedFPPane:
    """A pane of the front panel: the whole panel, or one leaf of a splitter.

    ``bounds`` is ``(top, left, bottom, right)`` in the parent splitter's
    space; its size is the size of the saved window. ``window_offset`` is the
    pane's top-left ``(x, y)`` in the window's frame: the root's top-left, plus
    for a leaf of a splitter its offset down the splitter tree. Every object of
    the pane is in the pane's content frame (a free label, decoration, grouper
    or Subpanel is read with ``window_offset`` added to its stored position).
    ``origin`` is the pane's scroll offset ``(x, y)``: the saved window shows the
    content shifted by it; ``(0, 0)`` when the file stores none. ``doc_bounds`` is the
    scroll extent in the pane's content frame (``docBounds``), None when absent
    (``docs/_internal/design/labview-binary-format.md`` "Front panel
    structure"). ``objects`` keep the stored order: the first object is the
    topmost."""

    bounds: tuple[int, int, int, int]
    origin: tuple[int, int]
    objects: list[ParsedFPObject]
    doc_bounds: tuple[int, int, int, int] | None = None
    window_offset: tuple[int, int] = (0, 0)
    # The pane's own colour (``#RRGGBB``): the ``fgColor`` of its ``partID`` 28
    # background cosm; None when it records none or a system colour.
    background: str | None = None
    # The pane's own front-panel object uid, and the text of its label (the
    # ``label`` part with ``partID`` 16, the name a pane shows); None when it has
    # none.
    uid: str = ""
    label: str | None = None


@dataclass
class ParsedFPSplitter:
    """A splitter: two panes (or nested splitters) divided by a bar.

    ``ratio`` is the first side's share of the splitter's size.
    ``side_by_side`` is True when ``first`` is left of ``second``, False when
    it is above it; it is read from the two children's bounds."""

    bounds: tuple[int, int, int, int]
    ratio: float
    side_by_side: bool
    first: ParsedFPPane | ParsedFPSplitter
    second: ParsedFPPane | ParsedFPSplitter


@dataclass
class ParsedFrontPanel:
    """Parsed front panel representation.

    Contains rich control details for UI generation.
    """

    controls: list[ParsedFPControl]
    panel_bounds: tuple[int, int, int, int]
    title: str | None = None
    # fPDCO uids in LabVIEW's DCO-table order (``dcoIndex``), read from the
    # FP heap root's ``<ddoList>``. A local variable's ``paramIdx`` indexes
    # THIS order -- not ``controls``, which follows the heap's z-order walk
    # and differs once controls were added, moved forward/back or nested.
    # Empty when the heap carried no ``<ddoList>``.
    dco_order: list[str] = field(default_factory=list)
    # The fPDCO uids of the controls that record no label anywhere the VI
    # keeps one: each is named ``control_<uid>``. Sorted.
    unlabeled_controls: list[str] = field(default_factory=list)
    # The panel's object tree (panes, splitters, tab pages, groupers, free
    # labels, decorations), holding the same control objects as ``controls``.
    # None when the heap carries no ``paneHierarchy``.
    layout: ParsedFPPane | ParsedFPSplitter | None = None
    # What lvkit could not read in that tree, each a phrase ("a tab page with no
    # bounds"); every one is a problem on the VI (``unread_panel_problems``).
    unread_objects: list[str] = field(default_factory=list)
    # The LabVIEW version the file was saved with ("8.5.0"), None when the file
    # records none. It decides how a tab page's or grouper's children are placed
    # (`render.front_panel.geometry`).
    lv_version: str | None = None
    # The VI's font table (``fontid`` indexes it from 0); empty when it has none.
    fonts: tuple[ParsedFPFont, ...] = ()
    # The window's bounds the file saves, ``(left, top, right, bottom)`` in screen
    # pixels; None when the heap records none (``utils.saved_window_bounds``).
    window_bounds: tuple[int, int, int, int] | None = None

    @property
    def children_in_container_space(self) -> bool:
        """Whether a container's children are stored relative to it
        (:func:`children_in_container_space`)."""
        return children_in_container_space(self.lv_version)

    def tab_index(self, uid: str) -> int | None:
        """The position of the control ``uid`` in the panel's tabbing order (its
        place in ``dco_order``), None when the panel records no order or does not
        list it."""
        try:
            return self.dco_order.index(uid)
        except ValueError:
            return None

    def control_uid_at_param_idx(self, param_idx: int) -> str | None:
        """The fPDCO uid a local variable's ``paramIdx`` refers to, or None
        when out of range. Falls back to ``controls`` order only for a heap
        without a ``<ddoList>``."""
        order = self.dco_order or [ctrl.uid for ctrl in self.controls]
        if 0 <= param_idx < len(order):
            return order[param_idx]
        return None


@dataclass
class ParsedVIMetadata:
    """VI-level metadata extracted from XML.

    Contains identity and reference information about the VI.
    Does NOT contain block diagram content.
    """

    qualified_name: str | None = None  # e.g., "Library.lvlib:VI.vi"
    # The VI's OWNERSHIP CHAIN from its own ``<LIBN>`` block (owning .lvlib /
    # .lvclass, outermost first) — e.g. ``["NI …SDK.lvlib", "Foo.lvclass"]``. The
    # VI is self-describing, so this is present even for an isolated ``.vi`` (no
    # class load, no filesystem). The VI's qualified name is this chain plus its
    # file name (``graph.loading.file_qualified_name``).
    owning_libraries: list[str] = field(default_factory=list)
    source_path: str | None = None  # Path to original .vi file
    type_map: dict[int, LVType] = field(default_factory=dict)  # TypeID → LVType mapping
    subvi_qualified_names: list[str] = field(default_factory=list)  # From VIVI entries
    iuse_to_qualified_name: dict[str, str] = field(
        default_factory=dict,
    )  # iUse UID → qualified name
    # Heap uid of EVERY node that refers to another VI (a subVI call, a global
    # variable node) -> the VI it refers to, with its recorded path. Read from
    # the VI's block-diagram link table; ``iuse_to_qualified_name`` is this map's
    # qualified names.
    iuse_refs: dict[str, ParsedDependencyRef] = field(default_factory=dict)
    # ``dynLink`` uid of every dynamic-dispatch call -> the class method its
    # ``DyOM`` record names and the path it records.
    dyn_refs: dict[str, ParsedDependencyRef] = field(default_factory=dict)
    # Heap uid of every node that calls the VI itself (a recursive call), from the
    # link-table record that names no VI.
    self_call_uids: list[str] = field(default_factory=list)
    # Heap uid of every polymorphic call -> the polymorphic VI its ``PUPV`` record
    # names; ``iuse_refs`` holds, for the same uid, the variant it resolves to.
    poly_refs: dict[str, ParsedDependencyRef] = field(default_factory=dict)
    # Heap uid of every Shared Variable node -> the ``HpVL`` record of the
    # variable it reads or writes (library, kind, persistent ID), from the same
    # link table. A node whose variable has no record read here is absent.
    shared_variable_links: dict[str, SharedVariableLink] = field(default_factory=dict)
    # Every ``HpVL`` record that could not be decoded. A Shared Variable node
    # none of the decoded records lists has no library; these say why.
    shared_variable_failures: list[SharedVariableRecordFailure] = field(
        default_factory=list
    )
    # The .NET assemblies the VI's ``DNVA`` / ``DNDA`` link records name, sorted,
    # and the records that could not be decoded.
    dotnet_assemblies: list[DotNetAssembly] = field(default_factory=list)
    dotnet_assembly_failures: list[DotNetAssemblyRecordFailure] = field(
        default_factory=list
    )
    dependency_refs: list[ParsedDependencyRef] = field(
        default_factory=list,
    )  # Dependency path refs from LIvi LinkSavePathRef (all file types)
    # A leaf-filename -> recorded-path INDEX for every file the VI's link tables
    # (_LIvi/_LIbd/_LIfp PTH0 records) reference — classes, typedefs, VIs. The
    # loader consults it to give a type-derived class/typedef dep a recorded path
    # instead of a name-search (path-driven closure, web == desktop). SEPARATE
    # from ``dependency_refs`` so it never adds a dep, only supplies a path.
    link_path_refs: list[ParsedDependencyRef] = field(default_factory=list)
    # The sidecar files of the VI's ``VINS`` block, in section order: section 0
    # (the list of embedded instance names), then one file per embedded instance
    # (the private VI file LabVIEW saves for each call of a malleable VI). Empty
    # when the VI has no ``VINS`` block. See ``lvkit.embedded_instances``.
    instance_files: list[str] = field(default_factory=list)


@dataclass
class ParsedFreeLabel:
    """A free-standing block-diagram comment -- LabVIEW's "Free Label" (the
    text tool's decoration), a heap ``class="label"`` element sitting
    directly in a diagram's ``zPlaneList`` with its own ``textRec/text`` and
    ``bounds``. Distinct from a node's OWNED label/caption (also
    ``class="label"``, but nested inside that node's ``partsList`` -- see
    ``extract_label``/``extract_caption``), which this is never confused
    with (see ``parser/nodes/free_label.py``).
    """

    uid: str
    text: str
    bounds: tuple[int, int, int, int]  # top, left, bottom, right
    bg_color: str | None = None  # heap "00RRGGBB" hex, e.g. "00FFFFD7"
    # uid of the small "attachment" (pushpin) zPlaneList element this label
    # points at, if any -- see extract_free_labels.
    attach_uid: str | None = None


@dataclass
class ParsedGenericNode:
    """A block-diagram node of a class the parser has no handler for, kept as a
    plain box with its terminals; the nodes on its diagrams are shown beside it.
    Whether lvkit converts its class is the run's catalog's to say, when the VI is
    loaded: a class it does not convert is a Timed Loop, a Timed Sequence or one of
    its frames, or a data node of a Timed Loop (Input, Left Data, Right Data or
    Output)."""

    uid: str
    node_type: str


@dataclass
class ParsedBlockDiagram:
    """Parsed block diagram representation.

    Contains only block diagram content - metadata is in VIMetadata.
    """

    nodes: list[ParsedNode]
    constants: list[ParsedConstant]
    wires: list[ParsedWire]
    labels: list[ParsedFreeLabel] = field(default_factory=list)
    fp_terminals: list[ParsedFPTerminal] = field(default_factory=list)
    enum_labels: dict[str, list[str]] = field(default_factory=dict)
    terminal_info: dict[str, ParsedTerminalInfo] = field(default_factory=dict)
    loops: list[ParsedLoopStructure] = field(default_factory=list)
    case_structures: list[ParsedCaseStructure] = field(default_factory=list)
    flat_sequences: list[ParsedFlatSequenceStructure] = field(default_factory=list)
    decompose_structures: list[ParsedDecomposeRecomposeStructure] = field(
        default_factory=list,
    )
    disable_structures: list[ParsedDisableStructure] = field(default_factory=list)
    event_structures: list[ParsedEventStructure] = field(default_factory=list)
    generic_nodes: list[ParsedGenericNode] = field(default_factory=list)
    # Maps sRN UID → containing structure UID (for scoped terminal collection)
    srn_to_structure: dict[str, str] = field(default_factory=dict)

    def get_node(self, uid: str) -> ParsedNode | None:
        """Get a node by UID."""
        for node in self.nodes:
            if node.uid == uid:
                return node
        return None

    def get_parent_uid(self, terminal_uid: str) -> str | None:
        """Get parent node UID for a terminal."""
        info = self.terminal_info.get(terminal_uid)
        return info.parent_uid if info else None

    def get_loop(self, uid: str) -> ParsedLoopStructure | None:
        """Get a loop by UID."""
        for loop in self.loops:
            if loop.uid == uid:
                return loop
        return None

    def get_tunnel_mapping(self, terminal_uid: str) -> Tunnel | None:
        """Find tunnel mapping for a terminal (either outer or inner)."""
        for loop in self.loops:
            for tunnel in loop.tunnels:
                if tunnel.outer_terminal_uid == terminal_uid:
                    return tunnel
                if tunnel.inner_terminal_uid == terminal_uid:
                    return tunnel
        # Also check case structure tunnels
        for case_struct in self.case_structures:
            for tunnel in case_struct.tunnels:
                if tunnel.outer_terminal_uid == terminal_uid:
                    return tunnel
                if tunnel.inner_terminal_uid == terminal_uid:
                    return tunnel
        # Also check flat sequence tunnels
        for flat_seq in self.flat_sequences:
            for tunnel in flat_seq.tunnels:
                if tunnel.outer_terminal_uid == terminal_uid:
                    return tunnel
                if tunnel.inner_terminal_uid == terminal_uid:
                    return tunnel
        # Also check IPES tunnels
        for ds in self.decompose_structures:
            for tunnel in ds.tunnels:
                if tunnel.outer_terminal_uid == terminal_uid:
                    return tunnel
                if tunnel.inner_terminal_uid == terminal_uid:
                    return tunnel
        # Also check event structure tunnels
        for es in self.event_structures:
            for tunnel in es.tunnels:
                if tunnel.outer_terminal_uid == terminal_uid:
                    return tunnel
                if tunnel.inner_terminal_uid == terminal_uid:
                    return tunnel
        return None

    def get_case_structure(self, uid: str) -> ParsedCaseStructure | None:
        """Get a case structure by UID."""
        for case_struct in self.case_structures:
            if case_struct.uid == uid:
                return case_struct
        return None


@dataclass
class ParsedVI:
    """Complete parsed VI - everything needed for graph/codegen/docs.

    Single return type from parse_vi() containing all VI components.
    """

    metadata: ParsedVIMetadata
    block_diagram: ParsedBlockDiagram
    front_panel: ParsedFrontPanel
    connector_pane: ParsedConnectorPane | None = None
    # Block-diagram geometry (node/terminal/wire bounds), populated only when
    # parse_vi(..., layout=True) — the geometry half of the parse. None for
    # codegen, which needs no positions and pays nothing. See parser/layout.py.
    layout: Layout | None = None
    # Connector-pane slot index -> wiring rule (``ParsedWiringRule`` value),
    # read from the main XML; empty without a connected connector pane.
    wiring_rules: dict[int, int] = field(default_factory=dict)
    # ``parse_vi_metadata``'s result for the main XML (polymorphic info, library
    # membership, VI Properties); None when the VI has no main XML.
    file_metadata: dict[str, Any] | None = None
