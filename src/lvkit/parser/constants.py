"""Parser-internal constants for LabVIEW XML element class names and flags."""

from __future__ import annotations

from pathlib import Path

from ..models import MAP_ACCESS_NODE_TYPE

# === XML Element Class Names ===
# Node types on the block diagram
NODE_CLASS_PRIM = "prim"
NODE_CLASS_SUBVI = "iUse"
NODE_CLASS_POLY_SUBVI = "polyIUse"  # Polymorphic SubVI call
NODE_CLASS_DYN_SUBVI = "dynIUse"  # Dynamic dispatch VI call (class method)
NODE_CLASS_CALL_PARENT = "callParentDynIUse"  # Call Parent Method (super() call)
NODE_CLASS_CALL_BY_REF = "callByRefNode"  # Call By Reference node
NODE_CLASS_WHILE_LOOP = "whileLoop"
NODE_CLASS_FOR_LOOP = "forLoop"
NODE_CLASS_TIME_LOOP = "timeLoop"  # Timed Loop
NODE_CLASS_TIME_SEQUENCE = "timeSequence"  # Timed Sequence
# One of the four data nodes of a Timed Loop or Timed Sequence (Input, Left Data,
# Right Data, Output): an XNode whose own diagram is its private implementation.
NODE_CLASS_XDATA_NODE = "xDataNode"
NODE_CLASS_SELECT = "select"
NODE_CLASS_CASE_STRUCT = "caseStruct"
NODE_CLASS_SEQ = "seq"
NODE_CLASS_SEQUENCE = "sequence"  # Older LV versions use "sequence" instead of "seq"
NODE_CLASS_EVENT_STRUCT = "eventStruct"
# An Event Structure frame's data/filter node (inner-left "Event Data Node" /
# inner-right "Event Filter Node" — same heap class for both, see
# parser/nodes/event.py). Structurally identical to nMux (dcoAgg + named
# dcoList fields) — registered as an operation node (not a tunnel) so it
# parses via _EventDataNodeHandler instead of falling into the generic
# unknown-node capture (which drew it as an oversized, mis-positioned box —
# task #75).
NODE_CLASS_EVENT_DATA_NODE = "eventDataNode"
# Feedback Node master/read side (owns leftFeedback output + initFeedback init)
NODE_CLASS_FEEDBACK_MASTER = "hiddenFBNode"
# Feedback Node write side (owns rightFeedback input; linked to the master)
NODE_CLASS_FEEDBACK_SLAVE = "slaveFBInputNode"
NODE_CLASS_PROP_NODE = "propNode"
NODE_CLASS_INVOKE_NODE = "invokeNode"
NODE_CLASS_EVENT_REG = "eventRegNode"  # Register For Events (task #56)
NODE_CLASS_CPD_ARITH = "cpdArith"  # Compound arithmetic (e.g., Or of multiple booleans)
NODE_CLASS_ARRAY_BUILD = "aBuild"  # Array builder node
NODE_CLASS_ARRAY_INIT = "aInit"  # Initialize Array (element + sizes -> array)
NODE_CLASS_FLAT_SEQ = "flatSequence"  # Flat sequence structure
NODE_CLASS_PRINTF = "printf"  # Format String primitive
NODE_CLASS_SCANF = "scanf"  # Scan From String primitive (variable terminals)
NODE_CLASS_NMUX = "nMux"  # Node Multiplexer (selector)
NODE_CLASS_ARRAY_DELETE = "aDelete"  # Delete From Array
NODE_CLASS_ARRAY_INDEX = "aIndx"  # Index Array (expandable)
NODE_CLASS_ARRAY_REPLACE = "aReplace"  # Replace Array Subset
NODE_CLASS_ARRAY_INSERT = "aInsert"  # Insert Into Array
NODE_CLASS_ARRAY_RESHAPE = "aReshape"  # Reshape Array
NODE_CLASS_CONCAT = "concat"  # Concatenate (strings/arrays)
NODE_CLASS_SUBSET = "subset"  # Array/String Subset
NODE_CLASS_MERGE_ERRORS = "mergeErrors"  # Merge Errors
# LabVIEW ships "Merge Errors" as BOTH the raw builtin above (drawn directly on
# a diagram, class="mergeErrors") AND a thin vi.lib WRAPPER VI with the same
# semantics that some callers invoke via an ordinary SubVI call (class="iUse")
# instead of the primitive glyph. NI's own vi.lib copy of this wrapper is never
# present at a downstream user's recorded path (only the resolvable copy of a
# VI a user actually owns would be), so it can't be identified by loading its
# body -- only by this exact, canonical vi.lib name, the same way vilib.json
# entries and NODE_CLASS_MERGE_ERRORS itself identify other known builtins.
VI_NAME_MERGE_ERRORS = "Merge Errors.vi"
# The other vi.lib error VIs a call site handles, identified the same way
# (exact canonical name).
VI_NAME_CLEAR_ERRORS = "Clear Errors.vi"
VI_NAME_ERROR_CLUSTER_FROM_ERROR_CODE = "Error Cluster From Error Code.vi"
VI_NAME_SIMPLE_ERROR_HANDLER = "Simple Error Handler.vi"
VI_NAME_GENERAL_ERROR_HANDLER = "General Error Handler.vi"
NODE_CLASS_OH_EXT = "oHExt"  # Obtain/Release Semaphore
NODE_CLASS_MUX = "mux"  # Multiplexer (bundle at structure boundary)
NODE_CLASS_DEMUX = "demux"  # Demultiplexer (unbundle at structure boundary)
NODE_CLASS_CTL_REF_CONST = "ctlRefConst"  # Control reference constant
NODE_CLASS_GREF = "gRef"  # Local Variable reference
NODE_CLASS_STAT_VI_REF = "statVIRef"  # Static VI Reference constant
NODE_CLASS_SHARED_VARIABLE = "sharedVariable"  # Shared Variable node
NODE_CLASS_FORMULA = "fBox"  # Formula Node (embedded C-like script)
NODE_CLASS_EXPRESSION = "exprNode"  # Expression Node (one-variable formula)
NODE_CLASS_UNIT_CAST = "uCast"  # Convert Unit (VI Server class UnitCast)
# In Place Element Structure (IPES)
NODE_CLASS_DECOMPOSE_RECOMPOSE = "decomposeRecomposeStructure"

# Node classes whose ``list``-role terminals (see NMuxHandler-family parsing)
# are accessed BY NAME -- a real ``<i>`` field index into the aggregate
# cluster/class's field list -- rather than positionally: the nMux "Node
# Multiplexer" class itself, and ``decomposeClusterNode`` (the In Place
# Element Structure's cluster border node, same dcoAgg/dcoList/poser shape,
# see parser/node_types.py::DecomposeClusterHandler). Deliberately EXCLUDES
# ``mux``/``demux`` (loop/structure-boundary bundlers -- structurally
# identical SelectNode shape, but positional/sequential indices, never a
# genuine by-name field lookup -- see _MuxHandler/_DemuxHandler) and
# ``eventDataNode`` (drawn with its own EventDataGlyph, not the Bundle/
# Unbundle-By-Name glyph).
# Shared by render's Bundle/Unbundle-By-Name glyph selection.
NMUX_BY_NAME_NODE_CLASSES = frozenset({NODE_CLASS_NMUX, "decomposeClusterNode"})

# Node classes whose ``list`` terminals each carry their own stored ``<i>``
# field index into the aggregate's field list, so their field NAMES resolve
# the same way: every by-name class above, plus ``eventDataNode`` (an Event
# Structure's data/filter node -- each output is one field of the event
# data cluster, the field named by the terminal's ``<i>``, not by its
# position). Used by graph.op_walk's canonical lane-name resolver.
NMUX_NAMED_LANE_NODE_CLASSES = NMUX_BY_NAME_NODE_CLASSES | {NODE_CLASS_EVENT_DATA_NODE}

# Node classes made of rows the programmer adds, each named by what it carries: a
# field of a cluster or class, or a property. A row keeps its name when another is
# added above it, and not its position.
NAMED_ROW_NODE_CLASSES = NMUX_NAMED_LANE_NODE_CLASSES | {NODE_CLASS_PROP_NODE}

# Node classes whose terminals the file marks as the object the node acts on
# (``dcoAgg``) and as its rows (``dcoList``): Bundle / Unbundle By Name, the
# structure-boundary bundlers, Event Data and Event Filter Nodes, and the In Place
# Element Structure's cluster, array and map border nodes. Other classes store the
# same tags as plain lists of data-flow terminals, not as roles.
OBJECT_ROW_NODE_CLASSES = frozenset(
    {
        NODE_CLASS_NMUX,
        NODE_CLASS_MUX,
        NODE_CLASS_DEMUX,
        NODE_CLASS_EVENT_DATA_NODE,
        "decomposeClusterNode",
        "decomposeArrayNode",
        MAP_ACCESS_NODE_TYPE,
    }
)

# Node classes that are explicitly ignored during parsing.
# These are known LabVIEW elements with no Python equivalent and no dataflow
# output — they are intentionally not converted to graph nodes.
NODE_CLASS_COMMENT = "commentNode"  # Block diagram annotation / labeled wire section
SKIP_NODE_CLASSES: frozenset[str] = frozenset({NODE_CLASS_COMMENT})

# A free label (block-diagram comment) — LabVIEW's "Free Label" decoration, a
# zPlaneList element with its own text + bounds (modeled as a graph LabelNode;
# see parser/nodes/free_label.py). LabVIEW places one inside the diagram it
# belongs to, so a label in a structure FRAME's zPlaneList is owned by that
# frame (881 nested vs 691 root across the corpus) — hence it counts as a frame
# inner element for containment (see nodes/base.py::frame_inner_node_uids).
FREE_LABEL_CLASS = "label"

# All node classes that contain operations (and therefore have terminals)
OPERATION_NODE_CLASSES = (
    NODE_CLASS_PRIM,
    NODE_CLASS_SUBVI,
    NODE_CLASS_POLY_SUBVI,
    NODE_CLASS_DYN_SUBVI,
    NODE_CLASS_WHILE_LOOP,
    NODE_CLASS_FOR_LOOP,
    NODE_CLASS_TIME_LOOP,
    NODE_CLASS_TIME_SEQUENCE,
    NODE_CLASS_XDATA_NODE,
    NODE_CLASS_SELECT,
    NODE_CLASS_CASE_STRUCT,
    NODE_CLASS_SEQ,
    NODE_CLASS_SEQUENCE,
    NODE_CLASS_EVENT_STRUCT,
    NODE_CLASS_PROP_NODE,
    NODE_CLASS_INVOKE_NODE,
    NODE_CLASS_EVENT_REG,
    NODE_CLASS_CPD_ARITH,
    NODE_CLASS_ARRAY_BUILD,
    NODE_CLASS_ARRAY_INIT,
    NODE_CLASS_FLAT_SEQ,
    NODE_CLASS_PRINTF,
    NODE_CLASS_SCANF,
    NODE_CLASS_NMUX,
    NODE_CLASS_ARRAY_DELETE,
    NODE_CLASS_ARRAY_INDEX,
    NODE_CLASS_ARRAY_REPLACE,
    NODE_CLASS_ARRAY_INSERT,
    NODE_CLASS_ARRAY_RESHAPE,
    NODE_CLASS_CONCAT,
    NODE_CLASS_SUBSET,
    NODE_CLASS_MERGE_ERRORS,
    NODE_CLASS_OH_EXT,
    NODE_CLASS_MUX,
    NODE_CLASS_DEMUX,
    NODE_CLASS_CTL_REF_CONST,
    NODE_CLASS_GREF,
    NODE_CLASS_STAT_VI_REF,
    NODE_CLASS_SHARED_VARIABLE,
    NODE_CLASS_FORMULA,
    NODE_CLASS_EXPRESSION,
    NODE_CLASS_UNIT_CAST,
    NODE_CLASS_CALL_PARENT,
    NODE_CLASS_CALL_BY_REF,
    NODE_CLASS_DECOMPOSE_RECOMPOSE,
    NODE_CLASS_EVENT_DATA_NODE,
    # Feedback Node master/slave pair (z^-N state element) — previously reached
    # only via the generic-operation sweep; now typed by their own handlers, so
    # they must be whitelisted here (else _extract_nodes silently drops them).
    NODE_CLASS_FEEDBACK_MASTER,
    NODE_CLASS_FEEDBACK_SLAVE,
    # Inner decompose/recompose node types (inside IPES structures)
    "decomposeClusterNode",
    "decomposeArrayNode",
    "decomposeDataValRefNode",
    "decomposeMatchNode",
    MAP_ACCESS_NODE_TYPE,
)

# Loop node classes
LOOP_NODE_CLASSES = (NODE_CLASS_WHILE_LOOP, NODE_CLASS_FOR_LOOP, NODE_CLASS_TIME_LOOP)

# All structure classes that contain inner diagrams
STRUCTURE_NODE_CLASSES = frozenset(
    {
        NODE_CLASS_WHILE_LOOP,
        NODE_CLASS_FOR_LOOP,
        NODE_CLASS_TIME_LOOP,
        NODE_CLASS_TIME_SEQUENCE,
        NODE_CLASS_SELECT,
        NODE_CLASS_CASE_STRUCT,
        NODE_CLASS_FLAT_SEQ,
        NODE_CLASS_SEQ,
        NODE_CLASS_SEQUENCE,
        NODE_CLASS_EVENT_STRUCT,
        NODE_CLASS_DECOMPOSE_RECOMPOSE,
    }
)

# Conditional/case node classes
CONDITIONAL_NODE_CLASSES = (NODE_CLASS_SELECT, NODE_CLASS_CASE_STRUCT)

# Tunnel/shift register DCO classes (inside loop terminal dco elements)
TUNNEL_CLASS_LEFT_SR = "lSR"  # Left shift register (input)
TUNNEL_CLASS_RIGHT_SR = "rSR"  # Right shift register (output)
TUNNEL_CLASS_LOOP_TUNNEL = "lpTun"  # Loop tunnel (simple pass-through)
TUNNEL_CLASS_LMAX = "lMax"  # For-loop N (iteration-count) INPUT terminal (loopLimitDCO)
# A parallel For Loop's parallel-instances terminal P (termList [inner, outer])
TUNNEL_CLASS_PARALLEL = "parForWorkers"
TUNNEL_CLASS_SEQ_TUN = "seqTun"  # Sequence tunnel (pass-through between frames)
TUNNEL_CLASS_FLAT_SEQ_TUN = "flatSeqTun"  # Flat seq tunnel (with mate)
# IPES cluster/array/DVR tunnel
TUNNEL_CLASS_DECOMPOSE_RECOMPOSE = "decomposeRecomposeTunnel"
# A Feedback Node's initializer terminal moved onto a loop's border
TUNNEL_CLASS_INIT_FEEDBACK = "initFeedback"
# A Conditional loop output tunnel's condition terminal (its own border dco,
# named by the lpTun's <LpTunConditionDCO>; termList [inner, outer])
TUNNEL_CLASS_LOOP_TUNNEL_CONDITION = "lpTunConditionDCO"

# A Case structure's selector terminal (not a data tunnel)
TUNNEL_CLASS_CASE_SEL = "caseSel"
# An Event Structure's timeout input and its dynamic-registration pair
TUNNEL_CLASS_EVENT_TIMEOUT = "eventTimeOut"
TUNNEL_CLASS_EVENT_DYNAMIC = "eventDynDCO"
# Node classes that store the diagram implementing them, which is not part of the VI's
# diagram (``xnode_interior.drop_xnode_interiors``).
OPAQUE_NODE_CLASSES = frozenset({"xNode", NODE_CLASS_XDATA_NODE})

# A Timed Loop's or Timed Sequence's two hidden Timing terminals (termList
# [inner, outer]): the Input Node's Timing reaches the structure through one and
# the structure's reaches the Output Node through the other
TUNNEL_CLASS_TIMING = "lTiming"

# Shift register node (contains inner tunnel terminals)
NODE_CLASS_SHIFT_REG = "sRN"  # Shift register node - holds inner ends of tunnels

# All tunnel types that create outer↔inner terminal mappings
TUNNEL_DCO_CLASSES = (
    TUNNEL_CLASS_LEFT_SR,
    TUNNEL_CLASS_RIGHT_SR,
    TUNNEL_CLASS_LOOP_TUNNEL,
    TUNNEL_CLASS_LMAX,
    TUNNEL_CLASS_PARALLEL,
    TUNNEL_CLASS_SEQ_TUN,
    TUNNEL_CLASS_FLAT_SEQ_TUN,
    TUNNEL_CLASS_DECOMPOSE_RECOMPOSE,
    TUNNEL_CLASS_TIMING,
)

# Node classes that have terminals (for terminal extraction).
#
# Includes two structure-FRAME container classes whose own direct <termList>
# can carry a boundary tunnel's <term> (e.g. a flat/stacked sequence's seqTun/
# flatSeqTun outer-vs-frame pass-through, per sequence.py's
# `_extract_tunnels_from_termlist`) -- distinct from the STRUCTURE element
# itself (flatSequence/seq/sequence/eventStruct/caseStruct are already
# OPERATION_NODE_CLASSES members; a Disable structure's commentNode gets the
# same treatment via the `is_disable_elem` gate in `_walk_and_extract_terminals`,
# since a plain free-text comment must NOT be swept in):
#   - "sequenceFrame" -- a flat sequence's per-frame container (element found
#     directly under flatSequence/sequenceList). Confirmed LIVE in the corpus:
#     1607 sequenceFrame elements across the local sample corpus carry a
#     direct-child tunnel <term> (100% tunnel-typed dco, 0 non-tunnel) that
#     was previously invisible to `_extract_terminal_info` -- so
#     `_build_structure_terminals` fell back to the tunnel-TYPE default
#     (`_INPUT_TUNNEL_TYPES` hardcodes seqTun as always-input) instead of the
#     real wire-based direction, mistagging a flat sequence's genuine OUTPUT
#     tunnel as "input" (see tests/test_lvnet_identity.py, VI_Tester_Menu_Launch).
#   - "diag" -- a stacked-sequence/event/disable/case frame's own diagram
#     container. Added for the SAME principled reason (a frame boundary is a
#     frame boundary regardless of structure kind) but VERIFIED INERT on the
#     local corpus: 8397 "diag" elements, ZERO with a populated direct
#     <termList> -- every stacked-sequence/event/disable/case frame observed
#     routes its per-frame tunnel face through an inner sRN node instead
#     (NODE_CLASS_SHIFT_REG, already a member below), which is walked
#     regardless of container-class membership. Kept for corpus VIs not
#     locally sampled where a frame might carry a boundary term directly.
TERMINAL_CONTAINER_CLASSES = OPERATION_NODE_CLASSES + (
    NODE_CLASS_SHIFT_REG,
    "sequenceFrame",
    "diag",
)

# Terminal-related classes
TERMINAL_CLASS = "term"
FP_TERMINAL_CLASS = "fPTerm"
CONSTANT_DCO_CLASS = "bDConstDCO"
FP_DCO_CLASS = "fPDCO"
MULTI_LABEL_CLASS = "multiLabel"

# === Terminal Flags ===
# From pylabview LVparts.py OBJ_FLAGS:
# Bit 0 (isIndicator) = 0x1 - when set, terminal is an OUTPUT (indicator)
# When bit 0 is NOT set, terminal is an INPUT (control)
TERMINAL_OUTPUT_FLAG = 0x1  # Bit 0 - isIndicator - terminal outputs data


# === File Extensions and Patterns ===
VI_EXTENSION = ".vi"
LVLIB_EXTENSION = ".lvlib"
LVCLASS_EXTENSION = ".lvclass"
LVPROJ_EXTENSION = ".lvproj"

# XML file suffixes from pylabview
BD_XML_SUFFIX = "_BDHb.xml"  # Block diagram
FP_XML_SUFFIX = "_FPHb.xml"  # Front panel
MAIN_XML_SUFFIX = ".xml"  # Main VI metadata


# === Known LabVIEW System Directory Types ===
# Format: type_id -> (name, windows_env, unix_path)
SYSTEM_DIR_TYPES: dict[int, tuple[str, str, str]] = {
    0: ("User Home", "USERPROFILE", "HOME"),
    1: ("User Desktop", "USERPROFILE + '/Desktop'", "HOME + '/Desktop'"),
    2: ("User Documents", "USERPROFILE + '/Documents'", "HOME + '/Documents'"),
    3: ("User Application Data", "APPDATA", "HOME + '/.config'"),
    4: ("User Preferences", "APPDATA", "HOME + '/.config'"),
    5: ("User Temporary", "TEMP", "/tmp"),
    6: ("Public Documents", "PUBLIC + '/Documents'", "/usr/share"),
    7: ("Public Application Data", "PROGRAMDATA", "/usr/local/share"),
    8: ("Public Preferences", "PROGRAMDATA", "/etc"),
    9: ("System Core Libraries", "SYSTEMROOT + '/System32'", "/usr/lib"),
    10: ("System Installed Libraries", "PROGRAMFILES", "/usr/local/lib"),
    11: ("Application Files", "PROGRAMFILES", "/opt"),
    12: ("Boot Volume Root", "SYSTEMDRIVE", "/"),
}


# === Helper Functions ===


def derive_fp_xml_path(bd_xml_path: str) -> str:
    """Derive front panel XML path from block diagram XML path."""
    return bd_xml_path.replace(BD_XML_SUFFIX, FP_XML_SUFFIX)


def heap_xml_stem(heap_xml: Path) -> str | None:
    """The file stem of a VI's block-diagram or front-panel XML (``vi`` for
    ``vi_BDHb.xml``), or None for any other file."""
    for suffix in (BD_XML_SUFFIX, FP_XML_SUFFIX):
        if heap_xml.name.endswith(suffix):
            return heap_xml.name[: -len(suffix)]
    return None


def main_xml_of(heap_xml: Path) -> Path | None:
    """The main XML of the VI whose block-diagram or front-panel XML is
    ``heap_xml`` (it holds the VI's ``vers`` language), or None for any other
    file."""
    stem = heap_xml_stem(heap_xml)
    return None if stem is None else heap_xml.with_name(stem + MAIN_XML_SUFFIX)


# The ``Format`` attribute of a ``TypeDesc`` the extraction could not export in
# full: only what parsed before the failure is kept (see the type-pool export
# patch in ``_pylabview_patches``).
CORRUPT_STUB_FORMAT = "corrupt-stub"
