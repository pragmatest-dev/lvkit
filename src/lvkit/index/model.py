"""Facts model — the persisted projection of a VI repo's graph.

Plain, string-only dataclasses (JSON/SQLite-serializable, no Pydantic, no
``LVType`` trees). Each ``VIFacts`` is the resolved facts of ONE VI, keyed by its
**resolved absolute path** — NOT its bare name — so same-named loose VIs
(``setUp.vi`` x17, …) don't silently collide the way the name-keyed in-memory
graph does (measured: 487 files -> 422 in ``list_vis()``). ``name`` /
``qualified_name`` are secondary, ambiguity-reporting indexes.

Almost every field is intrinsic to a VI's own bytes (own connector pane, own
constants, own ``subvi_qualified_names`` / ``type_map``), so ``VIFacts`` is a
(near-)pure function of the VI's content hash — which is what makes the index
soundly per-VI incremental via ``cache_paths.meta_fresh``.

The exception is ``ClassFact.parent`` and ``ClassFact.private_data``: these come
from the owning ``.lvclass`` (``get_class_parent`` / ``get_class_fields``), not
the member VI, so editing a class's parent or private data WITHOUT touching a
member VI leaves those two fields stale until that VI (or the whole index, on an
lvkit-code change — see ``store._facts_fingerprint``) is rebuilt. Keying member
freshness on the owning ``.lvclass`` hash too is the sound fix (TODO); today the
staleness window is a class-only edit between member-VI rebuilds.

``typedef_paths`` and ``typedef_versions`` are a second exception: they read the
``.ctl`` controls this VI depends on, not the VI's own bytes. Unlike the class
case, this one IS compensated for — each dependency's ``type_id`` is recorded in
``typedef_versions`` and ``sync_index`` (``build.py``) compares it against the
controls' CURRENT ``type_id`` at every sync, force-rebuilding the VI when a
control it (transitively) reads has changed shape.

Sources (see graph/queries.py, models.py):
- terminals  <- get_inputs/get_outputs (FPTerminal); type_descriptor +
               type_kind from Terminal (models.py).
- constants  <- get_all_constants + outgoing_edges/is_indicator for ``wired_to``.
- nodes      <- graph.iter_nodes (block-diagram node spine; the call graph is
               its ``kind='vi'`` slice via ``NodeFact.callee_path``).
- type_uses  <- type_map classnames/typedef_names.
- types, type_ids <- every terminal's / constant's ``LVType``
               (``index.types.TypeCatalog``): a structural id per type, its
               fields / items / element, and the closure each VI (or ``.ctl``)
               uses. Excludes a typedef dependency's own type unless a
               terminal/constant of this VI actually reaches it.
- typedef_paths, typedef_versions <- this VI's dep-graph edges to loaded
               typedef nodes (in-repo, under this project's root); see above.
- class_fact <- dep_graph class node (parent_class) + owns-edge (scope/accessor).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, StrEnum

from ..models import LVTypeKind

# Terminal direction values (mirror models.Terminal.direction).
INPUT = "input"
OUTPUT = "output"


class WiredTo(StrEnum):
    """What a block-diagram constant's output wire feeds — precomputed on
    ``ConstantFact.wired_to`` so "constants wired to indicators" is a filter, not
    a per-query wire trace. A ``StrEnum``, so a member IS its string: it lands
    verbatim in a SQLite ``TEXT`` column and compares equal to the plain
    string read back out."""

    INDICATOR = "indicator"
    CONTROL = "control"
    OTHER = "other"
    UNWIRED = "unwired"


class NodeKind(StrEnum):
    """The specific kind of one block-diagram node — the discriminator on
    ``NodeFact``. A ``StrEnum``, so a member IS its string in a SQLite ``TEXT``
    column and compares equal to the value read back, exactly like ``WiredTo``
    above.

    Structure members reuse the netlist scope vocabulary verbatim
    (graph/netlist.py ``_build_*_scope``: case/disabled/event/sequence, and
    while/for from ``loop_type``), plus ``inplace`` for the In Place Element
    Structure. ``other`` is the honest catch-all for any ``AnyGraphNode`` subtype
    not enumerated here — never guessed."""

    VI = "vi"  # a SubVI call site (VINode; iter_nodes excludes the VI-def node)
    PRIMITIVE = "primitive"  # any primitive, incl. property/invoke nodes
    CONSTANT = "constant"
    LOCAL_VARIABLE = "local_variable"
    GLOBAL_VARIABLE = "global_variable"  # reads/writes a control of a Global VI
    SHARED_VARIABLE = "shared_variable"  # reads/writes a variable of a library
    FORMULA = "formula"
    CASE = "case"
    WHILE = "while"
    FOR = "for"
    TIMED = "timed"
    SEQUENCE = "sequence"
    EVENT = "event"
    DISABLED = "disabled"
    INPLACE = "inplace"
    OTHER = "other"


@dataclass
class TypeFieldFact:
    """One cluster field of a ``TypeFact``: its name and the ``type_id`` of its
    type (``None`` when that type did not resolve)."""

    name: str
    type_id: str | None


@dataclass
class TypeItemFact:
    """One enum / ring item of a ``TypeFact``."""

    name: str
    value: int


@dataclass
class TypeFact:
    """One LabVIEW type, identified by its STRUCTURE (``type_id``, see
    ``index.types``): two types with the same kind, name, fields, items and element
    share an id wherever they occur; a same-named type with a different structure
    gets a different one. String-only, like the rest of this module -- no
    ``LVType`` trees. ``descriptor`` is ``LVType.type_descriptor()``; ``name`` is
    the type's class / typedef name, ``None`` for an anonymous type;
    ``element_type_id`` is an array's (or a parametrized refnum's) element."""

    type_id: str
    kind: LVTypeKind
    descriptor: str
    name: str | None = None
    dimensions: int | None = None
    element_type_id: str | None = None
    fields: list[TypeFieldFact] = field(default_factory=list)
    items: list[TypeItemFact] = field(default_factory=list)


@dataclass
class TypedefFieldFact:
    """One field of a ``.ctl`` control's cluster, flattened depth-first:
    ``seq`` is its order in the whole tree, ``parent_seq`` its containing
    field's (``None`` at the top), ``default_text`` the default its front panel
    records (a saved array as ``[a, b]``), ``type_id`` its type."""

    seq: int
    parent_seq: int | None
    depth: int
    name: str
    type_id: str | None
    default_text: str | None


class TypedefRel(Enum):
    """How a ``.ctl`` control relates to a file it names."""

    USES = "uses"
    OWNED_BY = "owned_by"  # a library, or the class whose private data it is


@dataclass
class TypedefRefFact:
    """A file a ``.ctl`` control uses or is owned by (``rel``). ``ref_path`` is
    None for a file that is not on disk; ``ref_kind`` is a ``NodeType`` value
    (vi | class | library | typedef)."""

    ref_path: str | None
    ref_name: str
    ref_kind: str
    rel: TypedefRel


@dataclass
class TypedefFacts:
    """The resolved facts of one ``.ctl`` control, keyed by its ``path`` and
    incremental on ``content_sha`` exactly like a ``VIFacts``. ``is_stub`` marks a
    control that could not be read (``stub_reason`` says why; kept so it is not
    retried until it changes). ``type_id`` / ``kind`` are the control's own type;
    ``types`` holds the control's own type and every type nested in it."""

    path: str
    name: str
    library: str | None = None
    is_stub: bool = False
    stub_reason: str | None = None
    content_sha: str = ""
    type_id: str | None = None
    kind: LVTypeKind | None = None
    default_text: str | None = None
    fields: list[TypedefFieldFact] = field(default_factory=list)
    refs: list[TypedefRefFact] = field(default_factory=list)
    types: list[TypeFact] = field(default_factory=list)  # own type + everything nested
    # The library folders the control's facts were built with, when they depend on
    # them (``VIFacts.libraries``), else None.
    libraries: str | None = None


@dataclass
class TypedefVersionFact:
    """One typedef-kind dependency of a VI, as resolved when the VI was last
    built: its path (in-repo, under the project root) and the control's
    structural ``type_id`` then (None when it was a stub or had no resolvable
    type). Not a query surface -- ``sync_index`` compares it against the
    control's CURRENT ``type_id`` to tell a VI needs rebuilding because a
    control it reads changed, even though the VI's own file did not."""

    typedef_path: str
    type_id: str | None


@dataclass
class TerminalFact:
    """One connector-pane terminal (an FP control or indicator).

    ``type_descriptor`` is the EXACT faithful type descriptor
    (``Terminal.type_descriptor()``), ``""`` when the type didn't resolve.
    ``type_kind`` is the type's KIND (``LVTypeKind``: primitive/enum/cluster/
    array/ring/typedef_ref/class), or ``None`` when genuinely unknown — the
    small, discoverable value set to filter by (error clusters are
    ``type_descriptor='Error'``). ``field_names`` are the cluster's field names
    (a cluster/typedef terminal), enough to classify by field set without the
    full ``LVType`` tree. ``enum_values`` are the enum/ring member names in
    ORDINAL order (empty for non-enum terminals).
    """

    name: str | None
    direction: str  # INPUT | OUTPUT (OUTPUT == indicator on a connector pane)
    is_indicator: bool
    is_public: bool
    control_type: str | None
    field_names: list[str] = field(default_factory=list)
    # The FP DCO uid — the durable BD<->FP bridge, stable across a rename
    # (same uid, changed name). Carried for correlation/diff parity.
    fp_dco_uid: str | None = None
    # Exact faithful type descriptor (Terminal.type_descriptor()); "" when the
    # type didn't resolve — type_kind still identifies the family.
    type_descriptor: str = ""
    # The type's KIND family (LVTypeKind), or None when genuinely unknown.
    type_kind: LVTypeKind | None = None
    # Enum/ring member names in ORDINAL order (by EnumValue.value); empty for
    # non-enum terminals.
    enum_values: list[str] = field(default_factory=list)
    # The structural id of this terminal's type (``types.type_id``); None when
    # the type did not resolve.
    type_id: str | None = None


@dataclass
class ConstantFact:
    """A block-diagram constant, plus what its output wire feeds.

    ``wired_to`` is precomputed (WiredTo.INDICATOR/CONTROL/OTHER/UNWIRED) so
    "constants wired to indicators" is a filter, not a per-query wire trace.
    """

    value: str  # stringified constant value (raw_value or str(value))
    label: str | None
    type_descriptor: str = ""  # exact faithful type descriptor; "" if unresolved
    type_kind: LVTypeKind | None = None  # type KIND (LVTypeKind), or None
    wired_to: WiredTo = WiredTo.UNWIRED
    type_id: str | None = None  # structural id of the constant's type, or None


class VariableAccess(StrEnum):
    READ = "read"
    WRITE = "write"


@dataclass
class EventSourceFact:
    """One event in a frame, in the order stored in the VI."""

    frame: str  # the same value as NodeFact.frame of a node in that frame
    event: str  # the event's part of the frame label, e.g. ``Timeout``
    type_code: int | None
    event_type: str | None  # name of a confirmed type code, else None
    source_terminal_id: str | None
    source_object_uid: str | None
    dynamic_index: int | None
    dynamic_name: str | None


@dataclass
class NodeFact:
    """One block-diagram node — the grep-not-read discovery spine.

    Stores per-node FACTS to FIND cross-VI patterns in SQL (producer/consumer
    discovery, per-call-site context, structure containment), NOT wire/dataflow
    topology — that stays in the ``read_vi`` netlist read. Emitted in
    ``graph.iter_nodes`` order and carried via the ``ord`` column, same
    determinism contract as terminals/constants.

    ``prim_id`` is the ROBUST filter for primitives (a stable numeric id);
    ``name`` is human-convenience only (localized/variant strings). For a SubVI
    call ``qualified_name`` is the callee's qualified name, ``callee_key`` the
    callee's identity as the caller recorded it, and ``callee_path`` its
    on-disk path (the ``callee_key`` when that file is under the project, set at
    projection; the merge keeps it only when the callee is an indexed VI of the
    project, else ``None``). A global variable
    node carries the Global VI the same way (``qualified_name`` /
    ``callee_path``) and the control it reads or writes as ``name``. ``object_name`` /
    ``method_name`` are the property/invoke target class + invoke method.
    ``parent_uid`` is the containing structure's uid — STRUCTURAL containment
    only (``graph.models.GraphNode.parent``), never a wire/net — and ``frame`` is
    the containing frame's selector value, so a structure's frame-contents are a
    filter, not a wire trace."""

    uid: str
    kind: NodeKind
    name: str | None = None
    prim_id: int | None = None
    qualified_name: str | None = None  # SubVI callee (unresolved key)
    # SubVI call only: the identity the caller recorded for the callee (its file
    # path, in or out of the project); ``callee_path`` below is this when the
    # callee is an indexed VI.
    callee_key: str | None = None
    callee_path: str | None = None  # SubVI callee path, in-project only
    object_name: str | None = None  # property/invoke target class
    method_name: str | None = None  # invoke method
    # Shared Variable only: the path a network-published variable is published at
    network_path: str | None = None
    # Shared Variable only: why its library link could not be read
    library_unreadable: str | None = None
    parent_uid: str | None = None  # containing structure uid, or None
    frame: str | None = None  # containing frame selector value, or None
    variable_access: VariableAccess | None = None
    variable_id: str | None = None
    event_sources: list[EventSourceFact] = field(default_factory=list)


@dataclass
class ClassFact:
    """Class facts for a VI that is a ``.lvclass`` method.

    ``parent`` is the owning class's parent (qualified, or None). ``scope`` /
    accessor / ``is_static``/``must_override``/``must_call_parent`` come from
    the class's ``rel="owns"`` edge (this specific method's own item
    properties). ``class_version``/``ancestors`` come from the owning class
    itself (like ``parent``), duplicated per method the same way ``parent``/
    ``private_data`` already are. None on ``VIFacts`` for non-method VIs.
    """

    owning_class: str
    parent: str | None = None
    scope: str | None = None
    # True for a VI the class lists in a property folder; ``accessor_field`` is
    # that property's name.
    is_accessor: bool = False
    accessor_field: str | None = None
    # That property's path in the class's project tree (folders and the
    # property, ``:``-separated): the name a class Property Node row gives it.
    accessor_path: str | None = None
    # The owning class's private-data fields (incl. inherited), each rendered
    # FAITHFULLY as "name: <type_descriptor>" — e.g. "testName: String". Empty for a
    # class with no resolvable private data.
    private_data: list[str] = field(default_factory=list)
    # NI.ClassItem.IsStaticMethod on THIS method's own Item — parsed by
    # structure.LVMethod but previously dropped here on the way into ClassFact
    # (a real gap: the index couldn't answer "which methods are static").
    is_static: bool = False
    # NI.ClassItem.MustOverride / MustCallParent on THIS method's own Item.
    must_override: bool = False
    must_call_parent: bool = False
    # The owning class's NI.Lib.Version (dotted-quad string), or None if
    # absent/unresolved.
    class_version: str | None = None
    # The owning class's FULL ancestor chain, nearest-first (see
    # structure.LVClass.ancestors) — may be a PREFIX of the true chain when an
    # ancestor's .lvclass isn't present in this checkout.
    ancestors: list[str] = field(default_factory=list)


@dataclass
class LVProjMemberFact:
    """One membership edge: a ``.lvproj`` declares a member (VI/class/library).

    A **project-level** fact, NOT a per-VI one — a repository holds many
    ``.lvproj`` and a VI can belong to several (or none), so membership is a
    separate many-to-many relation keyed by ``(lvproj_path, member)``, not a
    column on ``VIFacts``. lvkit indexes the whole REPOSITORY (every ``.vi`` on
    disk); the ``.lvproj`` is LabVIEW's own scoping unit within it.

    ``resolved_path`` is the on-disk file the member's ``URL`` points at, or
    None when it points outside the checkout (many ``.lvproj`` URLs encode a
    layout above the repo — installed vi.lib copies, developer-desktop paths).
    ``is_in_repo`` is True only when it resolves to a file UNDER the indexed
    root. ``is_dependency`` (auto-collected transitive ref, mostly vi.lib) and
    ``target`` (the build/execution target it sits under) come straight from
    the ``.lvproj`` tree — see ``structure.LVProjectMember``.
    """

    lvproj_path: str  # abs path to the .lvproj file
    lvproj_name: str  # .lvproj stem, e.g. 'VIUnit'
    member_name: str  # member item name as declared in the .lvproj
    member_url: str  # raw URL string from the .lvproj (pre-resolution)
    resolved_path: str | None  # abs on-disk path, or None if it doesn't resolve
    member_type: str  # VI | Control | LVClass | Library
    is_in_repo: bool  # resolves to a file under the indexed project root
    target: str  # target Item it lives under (e.g. 'My Computer')
    is_dependency: bool  # in the auto-collected Dependencies group


@dataclass
class VIFacts:
    """The resolved facts of one VI. Keyed by ``path`` (the stable identity).

    ``content_sha`` (from ``cache_paths.sha256_file``) is the incremental key:
    an index row is reused when the stored sha still matches the on-disk VI
    (plus a schema/version guard) — see ``cache_paths.meta_fresh``.

    ``type_uses`` holds type **keys** (LabVIEW qualified names, e.g.
    ``TestCase.lvclass``). The call graph lives on ``nodes`` — each ``kind='vi'``
    node's ``callee_path`` resolves the callee to an in-repo path at merge time.
    ``impact_score`` (transitive
    dependent count) is filled at merge time from the inverted call graph.
    """

    path: str  # resolved absolute path — THE key
    name: str  # bare filename
    qualified_name: str | None = None
    library: str | None = None
    is_stub: bool = False
    content_sha: str = ""
    # The project's ``.lvkit/`` catalog entries this VI's facts were built with
    # (``catalog_stamp.catalog_stamp``): the index rebuilds the VI once one of
    # them was edited, though the VI's bytes did not change.
    catalog_stamp: str = ""
    # VI Properties (Protection/Execution/Window/…) from the VI's own <LVSR>
    # block -- intrinsic to its bytes, like terminals/constants (never
    # coalesced across a partial re-save; see store.save()). Flattened from
    # graph.models.VIProperties's grouped sub-structs (including its
    # kind_* sub-struct, plus the sibling VIHealth facet's health_*
    # columns below) with a group-prefixed column per field -- a WIDE table
    # is intended, every flag queryable
    # (e.g. ``query vi WHERE kind_has_no_block_diagram=1``).
    # "Major.Minor.Bugfix", e.g. "21.0.0", or None if absent.
    lv_version: str | None = None
    vi_type: str | None = None  # VI kind: "VI", "Global VI", "Control", ...
    # One of graph.models.LockState's values ("unlocked" / "locked" /
    # "password_protected") -- kept a plain string here (this module is
    # deliberately Pydantic/LVType-free, see the module docstring).
    lock_state: str = "unlocked"
    # exec_* <- graph.models.ExecutionProps. ``exec_priority``/``reentrancy``/
    # ``exec_system`` are FAITHFUL enum .value strings (graph.models.Priority/
    # Reentrancy/ExecSystem) -- the legacy is_subroutine flag is redundant
    # with exec_priority == "subroutine" and is no longer stored.
    exec_priority: str = "normal"
    reentrancy: str = "non_reentrant"
    exec_system: str = "same_as_caller"
    exec_run_when_opened: bool = False
    exec_show_fp_when_loaded: bool = False
    exec_show_fp_when_called: bool = False
    exec_close_fp_after_call: bool = False
    exec_auto_preallocate_arrays: bool = False
    exec_inline: bool = False
    exec_inlinable: bool = False
    exec_auto_error_handling: bool = False
    exec_allow_debugging: bool = False
    exec_always_calls_parent: bool = False
    exec_print_after_exec: bool = False
    # window_* <- graph.models.WindowProps
    window_title: str | None = None
    window_show_title_bar: bool = False
    window_show_menu_bar: bool = False
    window_show_toolbar: bool = False
    window_show_scrollbar: int | None = None
    window_auto_center: bool = False
    window_size_to_screen: bool = False
    window_no_runtime_popup_menu: bool = False
    window_scale_with_window: bool = False
    window_mark_return_button: bool = False
    window_auto_handle_menus: bool = False
    window_can_close: bool = False
    window_can_resize: bool = False
    window_can_minimize: bool = False
    window_transparent: bool = False
    # toolbar_* <- graph.models.ToolbarProps
    toolbar_hide_run_button: bool = False
    toolbar_hide_abort_button: bool = False
    toolbar_hide_free_run_button: bool = False
    # instance_* <- graph.models.InstanceProps
    instance_is_system_vi: bool = False
    instance_show_poly_selector: bool = False
    instance_hide_instance_caption: bool = False
    instance_draw_instance_icon: bool = False
    instance_remote_panel: bool = False
    # kind_* <- graph.models.VIProperties.kind (KindProps -- what ROLE the
    # VI plays; a sub-struct of VIProperties, like exec_*/window_*/…).
    # ``kind_typedef_status`` is a FAITHFUL enum .value string
    # (graph.models.TypedefStatus).
    kind_typedef_status: str = "not_a_typedef"
    kind_dynamic_dispatch: bool = False
    kind_source_only: bool = False
    kind_has_no_block_diagram: bool = False
    kind_is_instance_vi: bool = False
    # health_* <- graph.models.VIHealth (compile-health -- a SIBLING facet
    # to VIProperties, never nested under it: emergent state, not a
    # user-settable property. See graph._vi_health.)
    health_bad_node: bool = False
    health_bad_subvi: bool = False
    health_bad_subvi_link: bool = False
    health_bad_compile: bool = False
    health_broken_poly: bool = False
    health_is_broken: bool = False  # VIHealth.is_broken, precomputed
    terminals: list[TerminalFact] = field(default_factory=list)
    constants: list[ConstantFact] = field(default_factory=list)
    # The block-diagram node spine (grep-not-read); see NodeFact. Intrinsic to
    # this VI's own bytes, in iter_nodes order — except each NodeFact.callee_path
    # is set at projection from its caller's own record, in-project only.
    nodes: list[NodeFact] = field(default_factory=list)
    type_uses: list[str] = field(default_factory=list)  # class/typedef keys
    # The ids of every type this VI uses: its terminals' and constants' types and
    # every type nested inside them (a cluster's fields, an array's element).
    type_ids: list[str] = field(default_factory=list)
    # Paths of the ``.ctl`` controls this VI depends on -- resolved, non-stub,
    # under this project's root (dep-graph edges to loaded typedef nodes).
    typedef_paths: list[str] = field(default_factory=list)
    # Every typedef-kind dependency under this project's root (stubs included),
    # each with the type_id it resolved to when this VI was built. See
    # TypedefVersionFact.
    typedef_versions: list[TypedefVersionFact] = field(default_factory=list)
    # Whether this VI's dependencies were walked when it was projected. False for
    # a VI a load pulled in only as a SubVI (connector pane, no dependency
    # edges): its empty ``typedef_paths``/``typedef_versions`` then mean "not
    # looked at", not "none". Not persisted.
    dependencies_walked: bool = True
    # The library folders and VI Search Path (``library_folders.library_key``)
    # this VI's facts were built with, when they depend on them -- a dependency
    # is recorded as ``<userlib>/...``, is found on the VI search path or is not
    # found (``index.folder_dependence``) -- else None: its facts are the same
    # under any folders.
    libraries: str | None = None
    # Whether ``impact_score`` / ``callers_count`` were computed across the whole
    # call graph (the merge does; a single-VI projection cannot). Only then do
    # they replace the stored scores. Not persisted.
    scores_computed: bool = False
    # The ``TypeFact`` bodies a fresh build produced. NOT persisted on the VI: a
    # type is stored once, shared by every owner (``types`` table). Empty on a VI
    # loaded from the store, whose ``type_ids`` already name rows that exist.
    types: list[TypeFact] = field(default_factory=list)
    class_fact: ClassFact | None = None
    impact_score: int = 0  # transitive dependents (filled at merge)
    # Direct in-repo callers of this VI (filled at merge from the inverted call
    # graph, same machinery as ``impact_score``). ``callers_count == 0`` is the
    # reliable no-static-caller signal (dead code / entry point / dynamic
    # launch): it is the in-degree of the node-spine call graph
    # (``build_call_graph`` over each ``kind='vi'`` node's ``callee_path``),
    # computed on PATH identity, so it is correct even for the many VIs whose
    # ``qualified_name`` is None.
    callers_count: int = 0
