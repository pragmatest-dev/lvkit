"""What happens to every field of the graph-side classes on the way into the lvnet
model (spec ``docs/_internal/design/netlist-language.md`` §18 item 2).

``GRAPH_FIELDS`` names, for the field a class DECLARES (an inherited field is one
row on the class that declares it, not one per subclass), one of:

- ``CARRIED``: ``graph/netlist_build.py`` (or a module it calls) copies it into a
  ``NetlistModule`` field. ``target`` is ``"<NetlistClass>.<field>"``; ``where`` is
  the ``file:line`` that copies it (paths are relative to ``src/lvkit``).
- ``DERIVED``: computed at load from other carried fields, or filled from another
  file (a class, typedef or callee) or from the caller. ``where`` is the
  ``file:line`` that computes or fills it.
- ``NOT_CARRIED``: one of spec §11.3's rows. ``note`` quotes the row.
- ``KNOWN_LOSS``: the fact is in the graph and does not reach the model. ``note``
  ends with the §18 bullet that names it, or ``not in §18``.

A field whose value is an object the builder copies whole into a model field
(an ``LVType``, ``VIProperties``) is ``CARRIED`` as that object; a fact §11.3 keeps
out of the text still reaches the model that way, and its note says so.

``GRAPH_DATA_ROOTS`` and ``NOT_GRAPH_DATA`` fix which classes are in scope: the
classes a graph node or ``VIContext`` holds (found from their annotations), plus
the roots listed here that are held at run time or by the graph per VI; every
other class declared in ``graph/models.py`` / ``models.py`` is listed in
``NOT_GRAPH_DATA`` with its reason.
"""

from __future__ import annotations

from dataclasses import dataclass

from lvkit import models as m
from lvkit.graph import models as gm
from lvkit.graph.netlist_compare import FieldKind


@dataclass(frozen=True)
class GraphFieldRule:
    kind: FieldKind
    target: str | None
    where: str
    note: str


# The first cell of the §11.3 rows a NOT_CARRIED note quotes.
ROW_PROPS = "VI properties, health, tags, class context"
ROW_TAB = "tabbing position, combo strings, other starting properties"
ROW_CASE = "the case LabVIEW last displayed"
ROW_BG = "structure / frame background colour, free label colour, constant shown"
ROW_ATTACH = "free label attachment"
ROW_LAYOUT = "layout: bounds, positions, sizes, wire routes"

_BUILD = "graph/netlist_build.py"
_OBJECT_COPY = "the object is copied whole"


def carried(target: str, where: str, note: str = "") -> GraphFieldRule:
    return GraphFieldRule(FieldKind.CARRIED, target, where, note)


def derived(where: str, note: str) -> GraphFieldRule:
    return GraphFieldRule(FieldKind.DERIVED, None, where, note)


def not_carried(row: str, where: str, note: str) -> GraphFieldRule:
    return GraphFieldRule(FieldKind.NOT_CARRIED, None, where, f"§11.3 '{row}': {note}")


def known_loss(where: str, note: str, s18: str | None = None) -> GraphFieldRule:
    tail = f"§18 bullet '{s18}'" if s18 else "not in §18"
    return GraphFieldRule(FieldKind.KNOWN_LOSS, None, where, f"{note} [{tail}]")


_PHASE_D = "phase D: not in the lvnet text yet"


def _rows(cls: type, **rules: GraphFieldRule) -> dict[tuple[type, str], GraphFieldRule]:
    return {(cls, name): rule for name, rule in rules.items()}


def _same(
    cls: type, names: list[str], rule: GraphFieldRule
) -> dict[tuple[type, str], GraphFieldRule]:
    return {(cls, name): rule for name in names}


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------

# Roots beside ``GraphNode`` and its subclasses and ``VIContext``: classes the
# annotations do not reach, each with why it is graph data.
GRAPH_DATA_ROOTS: dict[type, str] = {
    m.FPTerminal: "a Terminal subclass held in a VI node's terminals (run time)",
    m.TunnelTerminal: "a Terminal subclass held in a structure's terminals (run time)",
    m.VariantData: "the value of ConstantNode.structured_value for a Variant",
    m.SavedTag: f"graph.get_vi_tags, read into NetlistModule.tags ({_BUILD}:2826)",
    gm.VIDotNetAssemblies: f"graph.get_dotnet_assemblies, read at {_BUILD}:2595-2605",
    gm.VIMetadata: "the facet VIContext.library / qualified_name / description "
    "are read from (graph/queries.py:1484-1500)",
    gm.PolyInfo: "the facet VIContext.poly_variants is read from "
    "(graph/queries.py:1509)",
    gm.MethodAccessInfo: "the facet ClassContext is read from "
    "(graph/queries.py:1884-1893)",
}

# Declared in graph/models.py or models.py and not graph data: no graph node or
# VIContext holds it, and no module netlist_build.py calls reads it into the model.
NOT_GRAPH_DATA: dict[type, str] = {
    m.Tunnel: "a view rebuilt from a structure's TunnelTerminals "
    f"({_BUILD}:457-499); its fields are the TunnelTerminal rows",
    m.SequenceLocal: "parser-side record of a Stacked Sequence local; the graph "
    "holds SequenceLocalLink",
    gm.ClassFieldEntry: "class landing-page record (ClassHierarchyInfo.fields)",
    gm.ClassHierarchyInfo: "docs query result; no netlist read",
    gm.MethodOverrideInfo: "docs query result; no netlist read",
    gm.SourceInfo: "query result of an incoming edge",
    gm.DestinationInfo: "query result of an outgoing edge",
    gm.StubTerminalInfo: "query result describing a stub VI",
    gm.StubVIInfo: "query result describing a stub VI",
    m.ComplexValue: "a decoded value held in a constant's `structured_value: object`; "
    "its text is str(value)",
    m.EmptyArray: "a decoded value held in a constant's `structured_value: object`; "
    "its text is str(value)",
    m.UndecodedValue: "a part of a decoded value the model holds as its reason "
    "(NetlistConstant.value); the graph holds the unwritable class it came from",
    m.UntypedValue: "the lvnet text of a value read where no type is declared; "
    "only the reader makes it",
}


# ---------------------------------------------------------------------------
# Shared rules
# ---------------------------------------------------------------------------

_LV_TYPE = carried(
    "NetlistTerminalBinding.lv_type",
    f"{_BUILD}:1372",
    f"{_OBJECT_COPY} (also NetlistBoundaryInput.lv_type {_BUILD}:2759, "
    f"ConnectorPaneTerminal.lv_type :344, NetlistConstant.lv_type :1725, "
    "TunnelType.lv_type graph/netlist_structure_io.py:95)",
)
_PROPS = carried(
    "NetlistModule.properties",
    f"{_BUILD}:2824",
    f"{_OBJECT_COPY}; §11.3 '{ROW_PROPS}' keeps it out of the text",
)
_HEALTH = carried(
    "NetlistModule.health",
    f"{_BUILD}:2825",
    f"{_OBJECT_COPY}; §11.3 '{ROW_PROPS}' keeps it out of the text",
)
_FRAME_BG = not_carried(
    ROW_BG, "graph/models.py:306-321", "no model field holds a background colour"
)
_DISPLAYED = not_carried(
    ROW_CASE, "graph/models.py:331-335", "editor state; no model field holds it"
)
_NODE_TERM_UID = "a node terminal's own uid"  # row 8, quoted in not_carried notes below
_PLACEMENT = (
    f"{_BUILD}:1546-1551, :2188 (children are grouped into each frame's body by "
    "their frame key)"
)
_UNWRITABLE_TEXT = (
    "graph/models.py:499-501: the constant's value shows the part not kept as "
    "display text (models.py:75-76, :94-95, :112-113, :145-146)"
)


def _lv_type_rows() -> dict[tuple[type, str], GraphFieldRule]:
    plain = [
        "kind",
        "underlying_type",
        "ref_type",
        "classname",
        "server_class",
        "class_id",
        "user_event_name",
        "ref_ident",
        "ref_type_name",
        "tag_code",
        "tag_ident",
        "event_rows",
        "dotnet_type",
        "values",
        "fields",
        "element_type",
        "pane",
        "pane_pattern",
        "value_type",
        "dimensions",
        "dimension_sizes",
        "element_default",
        "fixed_point",
        "unit",
        "typedef_path",
        "typedef_name",
        "typedef_file",
        "class_file",
        "file_key",
        "strict_typedef",
        "unreadable",
        "measure_flavor",
        "wire_style",
        "class_levels",
    ]
    rows = _same(m.LVType, plain, _LV_TYPE)
    rows.update(
        _rows(
            m.LVType,
            type_id=carried(
                "NetlistTerminalBinding.lv_type",
                f"{_BUILD}:1372",
                f"{_OBJECT_COPY}; §11.3 'a type's position in the VI's type table' "
                "keeps it out of the text",
            ),
            refnum_tag=carried(
                "NetlistTerminalBinding.lv_type",
                f"{_BUILD}:1372",
                f"{_OBJECT_COPY}; the type's `tag=` part (§10.2)",
            ),
            description=carried(
                "NetlistTerminalBinding.lv_type",
                f"{_BUILD}:1372",
                f"{_OBJECT_COPY}; §11.3 'enum item descriptions, a type's "
                "description and descriptor label' keeps it out of the text",
            ),
            descriptor_label=carried(
                "NetlistTerminalBinding.lv_type",
                f"{_BUILD}:1372",
                f"{_OBJECT_COPY}; §11.3 'enum item descriptions, a type's "
                "description and descriptor label' keeps it out of the text",
            ),
        )
    )
    return rows


# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------

GRAPH_FIELDS: dict[tuple[type, str], GraphFieldRule] = {
    # ----- GraphNode ---------------------------------------------------------
    **_rows(
        gm.GraphNode,
        id=carried("NetlistInstance.uid", f"{_BUILD}:1357,1415", "trailing uid_of(id)"),
        vi_path=derived(
            f"{_BUILD}:2818",
            "every node of a module belongs to the VI the module is built for "
            "(NetlistModule.vi_name); it is the key of that VI",
        ),
        name=carried("NetlistInstance.name", f"{_BUILD}:1358,1414"),
        label=known_loss(
            f"{_BUILD}:1297,1366",
            "an instance's and a Feedback Node's label are NetlistInstance.label and "
            "FeedbackSettings.label, a constant's NetlistConstant.label; a "
            "structure's label is not in the model",
        ),
        label_visible=known_loss(
            f"{_BUILD}:1298,1367",
            "an instance's and a Feedback Node's shown flag are "
            "NetlistInstance.label_visible and FeedbackSettings.label_visible, a "
            "constant's NetlistConstant.label_visible (a constant with a shown label "
            "has a line of its own; an inline constant's label is always hidden); a "
            "structure's is not in the model",
        ),
        caption=known_loss(
            f"{_BUILD}:1299,1368",
            "an instance's and a Feedback Node's caption are NetlistInstance.caption "
            "and FeedbackSettings.caption, a front-panel terminal's "
            "ConnectorPaneTerminal.caption; a structure's caption is not in the model",
        ),
        node_type=known_loss(
            f"{_BUILD}:447,1318-1331",
            "the model keeps NetlistInstanceKind and the display name, not the "
            "stored node class (it is a display-name fallback only)",
        ),
        terminals=carried(
            "NetlistInstance.inputs",
            f"{_BUILD}:1360-1387",
            "an instance's terminals are its inputs and outputs; a structure's "
            "are NetlistScope.terminals / outputs",
        ),
        description=derived(
            "graph/construction.py:1446-1449",
            "a call's description is filled from the callee (and a primitive's "
            "from the catalog, :969-985); spec §11.2 never writes it. The VI's "
            "own description is VIContext.description",
        ),
        parent=carried("NetlistFrame.body", _PLACEMENT),
        frame=carried("NetlistFrame.body", _PLACEMENT),
        children=carried("NetlistFrame.body", _PLACEMENT),
    ),
    # ----- VINode ------------------------------------------------------------
    **_rows(
        gm.VINode,
        kind=carried("NetlistInstance.kind", f"{_BUILD}:1318-1319"),
        qualified_name=carried(
            "NetlistInstance.qualified_name",
            f"{_BUILD}:1408-1424",
            "the callee's own name when it is loaded (queries.py:191-204)",
        ),
        connector_pattern_id=carried(
            "ConnectorPane.pattern_id", f"{_BUILD}:2796", "the VI's own pattern"
        ),
        owning_libraries=derived(
            "graph/models.py:123-125",
            "with the file name it is the qualified name, which is carried "
            "(NetlistInstance.qualified_name); the chain is not a model field",
        ),
        poly_selector_disabled=known_loss(
            "graph/models.py:127-130",
            "the instance selector's disabled item numbers; " + _PHASE_D,
        ),
        poly_variant_name=known_loss(
            "graph/unwired_default.py:101-102",
            "read only to look up a catalog default; the variant a call runs "
            "shows through its qualified name",
        ),
        qualified_path=derived(
            f"{_BUILD}:2638-2650",
            "the path the caller records for the callee reaches "
            "NetlistDependency.path from the caller's link table "
            "(graph/dependency_path.py:39)",
        ),
        callee_key=carried(
            "NetlistInstance.qualified_name",
            "graph/queries.py:191-204",
            "the identity picks the callee's name; the key itself is "
            "NetlistDependency.path (not linked from the instance)",
        ),
        variant_key=carried(
            "NetlistInstance.qualified_name",
            "graph/queries.py:191-204",
            "named_key prefers the variant a polymorphic call runs",
        ),
        is_embedded_instance=known_loss(
            f"{_BUILD}:2632,2675-2690",
            "no field; spec §7a says nothing marks an entry as a saved copy",
        ),
        runs_saved_instance=carried(
            "NetlistDependency.interface",
            "graph/saved_copy_dependencies.py:43-47",
            "a call running its saved instance adds the copy's pane to its "
            "`.vim`'s uses entry (netlist_build.py:2675-2690)",
        ),
        instance_of_key=carried(
            "NetlistDependency.interface",
            "graph/saved_copy_dependencies.py:46-47",
            "the `.vim` the saved copy is of",
        ),
        instance_unreadable=known_loss(
            "graph/models.py:154-156",
            "no netlist read; the reason a saved instance could not be read",
        ),
        call_save_style=known_loss(
            "graph/models.py:157-159",
            "no netlist read; a Call By Reference node is not modelled (§17 'Not "
            "designed' lists it)",
        ),
        instance_defaults=carried(
            "NetlistTerminalBinding.default",
            "graph/unwired_default.py:57-63",
            "an unwired input of an Express VI copy shows the saved default",
        ),
        express_vi=carried(
            "NetlistInstance.settings",
            "graph/netlist_build.py:1232-1233",
            "an Express VI call's configuration is `ExpressViSettings.configuration`, "
            "the text of the values its saved copy's controls hold "
            "(graph/lvnet_express_configuration.py)",
        ),
        front_panel=known_loss(
            "graph/queries.py:730-732",
            "read only to find a control by parameter index; lvnet writes the "
            "connector-pane terminals, not the panel (§11.3 'layout' keeps bounds "
            "out; panel free labels and control descriptions are listed in §18)",
            "Front-panel free labels reach the front-panel renderer",
        ),
    ),
    # ----- PrimitiveNode -----------------------------------------------------
    **_rows(
        gm.PrimitiveNode,
        kind=carried("NetlistInstance.kind", f"{_BUILD}:1388-1413"),
        xnode_state_data=carried(
            "XDataNodeSettings.configuration",
            "graph/timed_structure.py:configuration_text",
        ),
        xnode_state_type=carried(
            "XDataNodeSettings.configuration",
            "graph/timed_structure.py:configuration_text",
        ),
        prim_id=known_loss(
            f"{_BUILD}:2414-2416",
            "used to group components, then dropped; the model keeps the name "
            "(spec §11.1 writes `primitive-id=`)",
        ),
        prim_index=known_loss("graph/queries.py:960", "describe only; no netlist read"),
        obj_flags=known_loss(
            "codegen/nodes/ops/search_and_replace.py:172",
            "the mode bits of Search and Replace String, Write To Text File and "
            "In Range And Coerce are read by codegen only; no model field",
            "A function's options that LabVIEW stores in the node's object flags",
        ),
        operation=carried("FunctionSettings.mode", f"{_BUILD}:1303-1306"),
        object_name=carried("NetlistInstance.object_name", f"{_BUILD}:1400,1406"),
        object_method_id=carried(
            "NetlistInstance.object_method_id", f"{_BUILD}:1328,1333"
        ),
        properties=carried(
            "NetlistInstance.properties",
            f"{_BUILD}:1329,1132-1182",
            "each row's segments, codes and class type; PropertySegment rows below",
        ),
        method_name=carried("NetlistInstance.method_name", f"{_BUILD}:1407"),
        method_code=carried("NetlistInstance.method_code", f"{_BUILD}:1335"),
        invoke_row_terminal_ids=not_carried(
            ROW_LAYOUT,
            "graph/models.py:232",
            "the glyph's row pairing (render/nodes.py); the terminals themselves "
            "are NetlistInstance.inputs / outputs",
        ),
        event_row_terminal_ids=not_carried(
            ROW_LAYOUT,
            "graph/models.py:239",
            "the glyph's row pairing (render/nodes.py)",
        ),
        event_row_codes=known_loss(
            "graph/models.py:242",
            "each registered row's stored code; " + _PHASE_D,
        ),
        xnode_terminal_names=known_loss(
            "graph/models.py:248", "render-only name fallback; no netlist read"
        ),
        xnode_resource_name=known_loss(
            "graph/models.py:254", "render-only header text; no netlist read"
        ),
        xnode_terminal_y_fracs=not_carried(
            ROW_LAYOUT, "graph/models.py:260", "each terminal row's vertical span"
        ),
        xnode_terminal_boxes=not_carried(
            ROW_LAYOUT, "graph/models.py:263", "each terminal's box in the node"
        ),
        xnode_library_path=known_loss(
            "graph/models.py:266",
            "the recorded XNode library path; no netlist read",
        ),
        unit=carried(
            "FunctionSettings.unit_label",
            f"{_BUILD}:1271-1272",
            "the unit string of Convert Unit, written as `unit-label=` (spec §7)",
        ),
        error_ring=known_loss(
            "graph/models.py:255-257", "an Error Ring's configuration; no netlist read"
        ),
        ext_func_rows=not_carried(
            ROW_LAYOUT, "graph/models.py:258-262", "each drawn row's top / bottom span"
        ),
        ext_func=known_loss(
            "graph/models.py:263-265",
            "the call a Call Library Function node makes; no netlist read",
        ),
        property_value_terminal_ids=carried(
            "NetlistInstance.properties",
            f"{_BUILD}:1204-1224",
            "correlates each row with its terminal, so each access has its net",
        ),
        bound_control_uid=known_loss(
            "graph/models.py:277-285",
            "the control an implicit Property / Invoke node is tied to; no "
            "netlist read (spec §7 writes `object=front-panel::'<label>'`)",
        ),
        bound_control_dco_uid=known_loss(
            "graph/models.py:286-287", "same as bound_control_uid"
        ),
        bound_control_type=known_loss(
            "graph/models.py:288-293", "same as bound_control_uid"
        ),
    ),
    # ----- structures --------------------------------------------------------
    **_rows(
        gm.StructureNode,
        kind=carried(
            "NetlistScope.kind",
            f"{_BUILD}:1866,1926,1966,2029,2178,2316",
            "DisableStructureNode re-declares it as the DisableStructureKind: "
            f"NetlistScope.disable_kind ({_BUILD}:1929)",
        ),
        bg_color=_FRAME_BG,
    ),
    **_rows(
        gm.CaseStructureNode,
        selector_terminal=carried("NetlistScope.terminals", f"{_BUILD}:1836"),
        frames=carried("NetlistScope.frames", f"{_BUILD}:1839-1857"),
        displayed_frame=_DISPLAYED,
        case_insensitive=carried("CaseSettings.case_insensitive", f"{_BUILD}:1870"),
    ),
    **_rows(
        gm.LoopNode,
        loop_type=carried("NetlistScope.kind", f"{_BUILD}:2178"),
        timing=carried(
            "XDataNodeSettings.role",
            "graph/timed_structure.py:timed_owners",
            "the structure's four data nodes; each one's role is read from here",
        ),
        stop_condition_terminal=carried(
            "NetlistScope.condition", f"{_BUILD}:2179-2181"
        ),
        iteration_terminal=carried(
            "ScopeTerminal.net",
            "graph/netlist_loop_terminals.py:79",
        ),
        stop_condition_inverted=carried(
            "WhileLoopSettings.stop", f"{_BUILD}:2121-2132"
        ),
        parallel=carried("ForLoopSettings.parallel", f"{_BUILD}:2135"),
        parallel_static_workers=carried(
            "ForLoopSettings.parallel_instances", f"{_BUILD}:2136"
        ),
        hidden_border_terminals=known_loss(
            "render/scene.py:818",
            "read by render only; no model field (spec §11.1 writes a hidden loop "
            "`N`, `condition` or `i` in verbose)",
            "A node terminal's hidden bit (objFlags 0x800000) is not read",
        ),
    ),
    **_rows(
        gm.SequenceLocalLink,
        frame_terminals=carried(
            "ScopeTerminal.declared",
            "graph/netlist_border_terminals.py:32-37",
            "the type of the local's terminals is the type of its Terminal line",
        ),
        write_terminal=carried("SequenceLocalDrive.value", f"{_BUILD}:2014-2025"),
        write_frame=carried("SequenceLocalDrive.frame", f"{_BUILD}:2014-2025"),
        read_terminals=carried(
            "StructureTerminal.ordinal",
            f"{_BUILD}:935-945",
            "a reading terminal resolves to the net sequence_<uid>.local<K>",
        ),
        unreadable=carried("SequenceLocalUnreadable.reason", f"{_BUILD}:2004-2012"),
        unreadable_frame=carried(
            "SequenceLocalUnreadable.frame", f"{_BUILD}:2004-2012"
        ),
    ),
    **_rows(
        gm.SequenceNode,
        frames=carried("NetlistScope.frames", f"{_BUILD}:1983-2000"),
        sequence_locals=carried("NetlistScope.outputs", f"{_BUILD}:2003-2032"),
        displayed_frame=_DISPLAYED,
        sequence_kind=carried("NetlistScope.sequence_kind", f"{_BUILD}:2033"),
        timing=carried(
            "XDataNodeSettings.role",
            "graph/timed_structure.py:timed_owners",
            "the structure's four data nodes; each one's role is read from here",
        ),
    ),
    **_rows(
        gm.DisableStructureNode,
        frames=carried("NetlistScope.frames", f"{_BUILD}:1905-1922"),
        default_frame=known_loss(
            "graph/models.py:440-443",
            "the stored default subdiagram (the frame with no condition in a "
            "Conditional Disable); " + _PHASE_D,
        ),
        active_frame=carried(
            "NetlistFrame.label",
            "graph/models.py:431-433",
            "it drives the frame labels at parse time; for a saved copy it is "
            "NetlistDependency.type_specializations (saved_copy_dependencies.py:67)",
        ),
        displayed_frame=_DISPLAYED,
    ),
    **_rows(
        gm.EventStructureNode,
        frames=carried("NetlistScope.frames", f"{_BUILD}:1945-1962"),
        displayed_frame=_DISPLAYED,
        filter_node_uids=known_loss(
            "graph/models.py:463-468",
            "which event nodes are Filter Nodes; read by render only",
            "Event Filter Node printed as Event Data Node",
        ),
    ),
    # ----- frames ------------------------------------------------------------
    **_rows(
        m.Frame,
        uid=known_loss(
            "graph/netlist_models.py:445-470",
            "NetlistFrame has no uid (the frame is addressed by position)",
        ),
        inner_node_uids=derived(
            _PLACEMENT, "the members of a frame are found from each child's frame key"
        ),
        bg_color=not_carried(
            ROW_BG, "models.py:1412-1417", "no model field holds a frame's colour"
        ),
    ),
    **_rows(
        m.CaseFrame,
        selector_value=carried("NetlistFrame.value", f"{_BUILD}:1842,1908"),
        is_default=carried(
            "NetlistFrame.is_default",
            f"{_BUILD}:1843,1909",
            "a Disable structure's frame carries it as NetlistFrame.active",
        ),
        condition=carried(
            "NetlistFrame.value",
            f"{_BUILD}:1790",
            "a Conditional Disable frame's condition; none is its default frame",
        ),
        selector_ranges=carried(
            "NetlistFrame.values",
            f"{_BUILD}:1841,1844",
            "formatted by op_walk.py:414-422",
        ),
        selector_strings=carried(
            "NetlistFrame.values", f"{_BUILD}:1841,1844", "formatted by op_walk.py:425"
        ),
        selector_string_ranges=carried(
            "NetlistFrame.values", f"{_BUILD}:1841,1844", "formatted by op_walk.py:426"
        ),
        boolean_value=carried(
            "NetlistFrame.values", f"{_BUILD}:1844", "op_walk.py:462-463"
        ),
        is_no_error=carried(
            "NetlistFrame.values", f"{_BUILD}:1844", "op_walk.py:433,452"
        ),
    ),
    **_rows(
        m.SelectorRange,
        start=carried("NetlistFrame.values", "graph/op_walk.py:352-373"),
        end=carried("NetlistFrame.values", "graph/op_walk.py:352-373"),
        open_start=carried("NetlistFrame.values", "graph/op_walk.py:361-364"),
        open_end=carried("NetlistFrame.values", "graph/op_walk.py:361-366"),
    ),
    **_rows(
        m.StringRange,
        start=carried("NetlistFrame.values", "graph/op_walk.py:426"),
        end=carried("NetlistFrame.values", "graph/op_walk.py:426"),
    ),
    **_rows(
        m.SequenceFrame,
        index=carried("NetlistFrame.label", f"{_BUILD}:1985-1986"),
    ),
    **_rows(
        m.EventFrame,
        index=carried(
            "NetlistFrame.value",
            f"{_BUILD}:1829",
            "the frame's position in the structure, written as its value",
        ),
        event_label=carried("NetlistFrame.label", f"{_BUILD}:1947-1948"),
        events=carried(
            "NetlistFrame.events",
            f"{_BUILD}:1830",
            "each event is a NetlistEvent (graph/netlist_events.py)",
        ),
    ),
    **_same(
        m.FrameEvent,
        [
            "type_code",
            "dyn_index",
            "dynamic_name",
            "source_code",
            "lock_panel",
            "reg_flags_other",
        ],
        carried(
            "NetlistFrame.events",
            "graph/netlist_events.py:90-125",
            "the event's source and settings",
        ),
    ),
    **_same(
        m.FrameEvent,
        ["source_ddo_uid", "source_terminal_id"],
        carried(
            "NetlistFrame.events",
            "graph/netlist_events.py:90-125",
            "a control by its terminal's uid, a pane by its own uid",
        ),
    ),
    **_rows(
        m.FrameEvent,
        label=derived(
            "graph/netlist_events.py:90-125",
            "the event's part of its frame's label is made from its source and type",
        ),
    ),
    # ----- other node kinds --------------------------------------------------
    **_rows(
        gm.FormulaNode,
        kind=carried("NetlistInstance.kind", f"{_BUILD}:1326-1329"),
        script=carried("NetlistInstance.script", f"{_BUILD}:1447"),
    ),
    **_rows(
        gm.ConstantNode,
        kind=derived(
            f"{_BUILD}:1124,1715",
            "a constant is a NetlistConstant item or a ConstantRef whose "
            "constant_uid is set",
        ),
        value=carried(
            "NetlistConstant.value",
            f"{_BUILD}:1707-1712,1118-1125",
            "the decoded value (ConstantRef.value for an unlabeled one)",
        ),
        lv_type=carried(
            "NetlistConstant.lv_type",
            f"{_BUILD}:1725",
            "labeled constants only; an unlabeled constant's type is not stored "
            "(its text is inlined, ConstantRef.default_type only for a named default)",
        ),
        raw_value=known_loss("graph/queries.py:978", "describe only; no netlist read"),
        referenced_vi_key=known_loss(
            "graph/models.py:490-492",
            "no use in netlist_build.py / render_lvnet.py",
            "Static VI Reference target is not in the netlist model",
        ),
        display_value=derived(
            "graph/construction.py:114,246-249",
            "the codepage-decoded text of the same bytes `value` holds",
        ),
        unwritable=derived("graph/construction.py:253-257", _UNWRITABLE_TEXT),
        empty_variant=derived(
            "graph/models.py:502-504",
            "`value` is the display text `Variant()` when it is set",
        ),
        structured_value=carried(
            "NetlistConstant.value",
            "graph/netlist_value.py",
            "the decoded value; the writer spells it (spec §10.3)",
        ),
        display_format=carried(
            "NetlistConstant.display_format",
            "graph/netlist_value.py",
            "the format the constant is shown with; written as a setting in "
            "verbose text",
        ),
        label_text=carried(
            "NetlistConstant.label",
            f"{_BUILD}:1496,998",
            "the label's text, shown or hidden (ConstantRef.label for a constant "
            "written inline)",
        ),
        unit_label=carried(
            "NetlistConstant.unit_label",
            f"{_BUILD}:1745 (ConstantRef.unit_label at 1074)",
            "the unit a number with units is shown with; a setting in verbose text",
        ),
        unit_label_visible=carried(
            "NetlistConstant.unit_label_visible",
            f"{_BUILD}:1746 (ConstantRef.unit_label_visible at 1075)",
            "whether that unit is shown",
        ),
        collapsed=not_carried(
            ROW_BG, "graph/models.py:516-519", "a constant shown as icon"
        ),
        default_matches_typedef=known_loss(
            "graph/models.py:529-531",
            "a type-defined constant's default matching its type definition; "
            + _PHASE_D,
        ),
        value_class=known_loss(
            "graph/models.py:532-535",
            "a class constant's class; " + _PHASE_D,
        ),
        value_class_version=known_loss(
            "graph/models.py:532-535",
            "the version text stored beside a class constant's class; " + _PHASE_D,
        ),
    ),
    **_rows(
        gm.LabelNode,
        kind=known_loss(
            f"{_BUILD}:2349-2386",
            'a free label is no model item (spec §7 writes `free-label#u "<text>"`)',
        ),
        text=known_loss(
            f"{_BUILD}:2349-2386",
            "no model field holds a free label's text (spec §7 writes it in both "
            "modes)",
        ),
        bg_color=not_carried(ROW_BG, "graph/models.py:532", "free label colour"),
        attached_to=not_carried(
            ROW_ATTACH, "graph/models.py:533-536", "until its link to a node is decoded"
        ),
    ),
    **_rows(
        gm.Label,
        id=known_loss(f"{_BUILD}:2349-2386", "see LabelNode.text"),
        text=known_loss(f"{_BUILD}:2349-2386", "see LabelNode.text"),
        bg_color=not_carried(ROW_BG, "graph/models.py:790", "free label colour"),
        attached_to=not_carried(
            ROW_ATTACH, "graph/models.py:791", "until its link to a node is decoded"
        ),
        parent=known_loss(
            f"{_BUILD}:2349-2386", "the subdiagram a label sits in; see LabelNode.text"
        ),
        frame=known_loss(
            f"{_BUILD}:2349-2386", "the subdiagram a label sits in; see LabelNode.text"
        ),
    ),
    **_rows(
        gm.LocalVariableNode,
        kind=carried("NetlistInstance.kind", f"{_BUILD}:1328-1331"),
        control_name=derived(
            "graph/builders/refs.py:107-117",
            "set equal to the node's name, carried as NetlistInstance.name",
        ),
        control_terminal_id=carried(
            "NetlistInstance.reference",
            "graph/reference_target.py:39-44",
            "for a Control Reference constant only (netlist_build.py:1444-1446); "
            "an ordinary local variable shows its control by name",
        ),
        is_write=carried("NetlistInstance.access", f"{_BUILD}:1431-1435"),
        object_method_id=known_loss(
            "graph/models.py:566-569",
            "a Control Reference constant's stored object-model class id; " + _PHASE_D,
        ),
    ),
    **_rows(
        gm.GlobalVIRef,
        qualified_name=carried("NetlistInstance.global_vi", f"{_BUILD}:1426-1430"),
        path_tokens=carried(
            "NetlistDependency.path",
            "graph/dependency_path.py:39",
            "the stored path of the Global VI uses entry (netlist_build.py:2618-2650)",
        ),
        key=derived(
            f"{_BUILD}:2618-2623",
            "the dependency key selects the uses entry; the entry carries "
            "path / missing / found",
        ),
    ),
    **_rows(
        gm.GlobalVariableNode,
        kind=carried("NetlistInstance.kind", f"{_BUILD}:1287"),
        global_vi=carried("NetlistInstance.global_vi", f"{_BUILD}:1426-1430"),
        control_name=derived(
            "graph/builders/refs.py:345-358",
            "set equal to the node's name, carried as NetlistInstance.name",
        ),
        param_idx=known_loss(
            "graph/queries.py:732", "no netlist read; the control is named, not indexed"
        ),
        lv_type=known_loss(
            "graph/builders/refs.py:345-364",
            "the variable's type as the global's connector cluster records it "
            "(refs.py:364); the model reads only the terminal's own type "
            "(refs.py:358), and nothing checks that the two are equal",
        ),
        is_write=carried("NetlistInstance.access", f"{_BUILD}:1431-1435"),
    ),
    **_rows(
        gm.SharedVariableLibrary,
        qualified_name=carried("NetlistInstance.library", f"{_BUILD}:1436-1440"),
        kind=derived(
            f"{_BUILD}:1298-1301",
            "spec §7: a single-process variable has no path, a network one has "
            "SharedVariableSettings.path",
        ),
        persistent_id=known_loss(
            "graph/models.py:596-600", "no netlist read; the id the `.lvproj` records"
        ),
        network_path=carried("SharedVariableSettings.path", f"{_BUILD}:1300"),
    ),
    **_rows(
        gm.SharedVariableNode,
        kind=carried("NetlistInstance.kind", f"{_BUILD}:1288"),
        variable_name=derived(
            "graph/builders/operations.py:163-171",
            "the node's name is the variable's name, carried as NetlistInstance.name",
        ),
        library=carried("NetlistInstance.library", f"{_BUILD}:1436-1440"),
        library_unreadable=carried(
            "NetlistInstance.library_unreadable", f"{_BUILD}:1441-1443"
        ),
        is_write=carried("NetlistInstance.access", f"{_BUILD}:1431-1435"),
    ),
    # ----- wires -------------------------------------------------------------
    **_rows(
        gm.Wire,
        source=carried("NetlistTerminalBinding.net", f"{_BUILD}:1016-1136"),
        dest=carried(
            "NetlistTerminalBinding.net",
            f"{_BUILD}:1368",
            "the sink is the binding the net is on",
        ),
        description=known_loss(
            "graph/models.py:691-692",
            "the wire's Description text; " + _PHASE_D,
            "Descriptions: multi-line VI description, control descriptions, wire "
            "descriptions",
        ),
    ),
    **_rows(
        gm.WireEnd,
        terminal_id=not_carried(
            _NODE_TERM_UID,
            f"{_BUILD}:1022-1034",
            "it picks the producing terminal, whose name is NodeTerminal.name",
        ),
        node_id=carried("NodeTerminal.node_uid", f"{_BUILD}:1066"),
        index=known_loss(
            f"{_BUILD}:1130",
            "kept only as UnresolvedRef.terminal text (a producer the module does "
            "not hold); a node terminal's index is NodeTerminal.index",
            "Repeated terminal names collapse in the netlist model",
        ),
        name=derived(
            f"{_BUILD}:1074-1075",
            "the producing node's display name, found from the node itself "
            "(computed from NodeTerminal.node_uid by netref_text.ref_node)",
        ),
        parent_kind=derived(
            f"{_BUILD}:1021",
            "found from the producing node, whose class is NetlistInstance.kind",
        ),
    ),
    # ----- Terminal and its subclasses ---------------------------------------
    **_rows(
        m.Terminal,
        id=not_carried(
            _NODE_TERM_UID,
            f"{_BUILD}:311-314",
            "a front-panel terminal's uid is carried (ConnectorPaneTerminal."
            "terminal_uid, :352)",
        ),
        index=carried(
            "NodeTerminal.index",
            f"{_BUILD}:236-248",
            "a node terminal's own index (None only for a variable or VI Server "
            "reference, which has no line; an input also in "
            "NetlistTerminalBinding.index); a "
            "front-panel terminal's index is ConnectorPaneTerminal.index (:341)",
        ),
        direction=carried(
            "NetlistInstance.inputs", f"{_BUILD}:1364-1387", "inputs / outputs lists"
        ),
        name=carried(
            "NetlistTerminalBinding.name",
            f"{_BUILD}:1187",
            "display_name wins when set (op_walk.py:384-391); a front-panel "
            "terminal's name is ConnectorPaneTerminal.name (:336)",
        ),
        display_name=carried(
            "NetlistTerminalBinding.name", f"{_BUILD}:1187", "wins over name"
        ),
        field_path=carried(
            "NetlistTerminalBinding.path",
            f"{_BUILD}:1194",
            "the cluster-level names down to a nested Bundle / Unbundle By Name "
            "element (an output's is NodeTerminal.path, :191)",
        ),
        lv_type=carried(
            "NetlistTerminalBinding.lv_type", f"{_BUILD}:1372", _OBJECT_COPY
        ),
        var_name=derived(
            "graph/core.py:658-668",
            "the Python name code generation gives the terminal; not a fact of the VI",
        ),
        nmux_role=carried(
            "NetlistInstance.object_terminals",
            f"{_BUILD}:1444",
            "the node's positions of the terminals it acts on and of its rows "
            "(NetlistInstance.row_terminals), from the roles of all its terminals; "
            "the role is also read to find border nodes and to name lanes "
            "(op_walk.py:258-272)",
        ),
        nmux_field_index=known_loss(
            "graph/op_walk.py:205-215",
            "resolved to the lane's name (display_name); the index is not stored",
        ),
        wiring_rule=carried(
            "ConnectorPaneTerminal.wiring_requirement",
            f"{_BUILD}:342",
            "a pane terminal; a call shows its callee's pane under `uses:`",
        ),
        default_value=carried(
            "ConnectorPaneTerminal.default",
            "graph/netlist_value.py:70-81",
            "the typed scalar (pane_default, unwired_default.py); None when it is the "
            "type's default; an unwired call input reads it too",
        ),
        default_structured=carried(
            "ConnectorPaneTerminal.default",
            "graph/netlist_value.py:70-81",
            "a cluster, array or class instance's decoded default, in the one "
            "`default` field; None when it is the type's default",
        ),
        default_is_type_default=carried(
            "ConnectorPaneTerminal.default",
            f"{_BUILD}:357-365",
            "a control whose saved bytes are its type's default holds that default "
            "in the one `default` field even when its value is not decoded",
        ),
        unwritable=known_loss(
            "graph/operations.py:226", "codegen flag; no netlist read"
        ),
        inverted=carried("NetlistTerminalBinding.inverted", f"{_BUILD}:1370"),
        xtunnel_id=derived(
            "graph/timed_structure.py:configured_default",
            "a data node terminal's Timing field; it only picks the stored value "
            "an unwired input takes as its default (NetlistTerminalBinding.default)",
        ),
        hidden=known_loss(
            "models.py:1073-1075",
            "a hidden node terminal (objFlags 0x800000); spec §3 writes it "
            "`(hidden=True)` in verbose and leaves it out of terse; " + _PHASE_D,
            "A node terminal's hidden bit (objFlags 0x800000) is not read",
        ),
        indexing_disabled=carried(
            "NetlistTerminalBinding.default",
            "graph/index_array_plan.py:99-100",
            "only as the unwired index's default text (unwired_default.py:265-290)",
        ),
        dco_uid=derived(
            "graph/border_nodes.py",
            "the data-flow id that links an In Place Element border node to the "
            "structure's port; read back as the port's drive, no netlist field",
        ),
        held_in=derived(
            "graph/held_values.py:47,65",
            "set at load from the Unbundle / Index Array input the output "
            "holds; no netlist read",
        ),
    ),
    **_rows(
        m.FPTerminal,
        kind=derived(
            f"{_BUILD}:2795-2801",
            "a front-panel terminal is an entry of ConnectorPane.terminals",
        ),
        is_indicator=carried(
            "ConnectorPaneTerminal.direction",
            f"{_BUILD}:2797-2800",
            "controls are inputs, indicators outputs",
        ),
        is_public=carried(
            "ConnectorPaneTerminal.index", f"{_BUILD}:341", "None for an off-pane one"
        ),
        caption=carried("ConnectorPaneTerminal.caption", f"{_BUILD}:317-322,346"),
        caption_visible=carried(
            "ConnectorPaneTerminal.caption_visible", f"{_BUILD}:317-322,347"
        ),
        unit_label=carried("ConnectorPaneTerminal.unit_label", f"{_BUILD}:372"),
        unit_label_visible=carried(
            "ConnectorPaneTerminal.unit_label_visible", f"{_BUILD}:373"
        ),
        starts_hidden=carried("ConnectorPaneTerminal.starts_hidden", f"{_BUILD}:347"),
        enable_state=carried("ConnectorPaneTerminal.enable_state", f"{_BUILD}:348"),
        mechanical_action=carried(
            "ConnectorPaneTerminal.mechanical_action", f"{_BUILD}:349-351"
        ),
        default_matches_typedef=known_loss(
            "models.py:1167-1169",
            "a type-defined control's default matching its type definition; "
            + _PHASE_D,
        ),
        key_bindings=known_loss(
            "models.py:1170-1171",
            "the keys bound to a control; " + _PHASE_D,
        ),
        control_type=known_loss(
            "graph/operations.py:223",
            "no netlist read (spec §11.1 writes `class=` / `stored-class=`)",
        ),
        element_control_type=known_loss(
            "models.py:1148-1152", "no netlist read (spec §2.2 writes `element-class=`)"
        ),
        element_mechanical_action=known_loss("models.py:1148-1152", "no netlist read"),
        fp_dco_uid=known_loss(
            "graph/queries.py:736",
            "read only to find a control by parameter index; the model keeps the "
            "terminal's uid, not the front-panel object's",
        ),
        tab_index=not_carried(
            ROW_TAB, "models.py:1161-1164", "no model field holds the tabbing position"
        ),
        enum_values=derived(
            "graph/construction.py:155,188",
            "the ring or enum items are in the control's lv_type.values "
            "(ConnectorPaneTerminal.lv_type)",
        ),
        undecoded_strings=not_carried(
            ROW_TAB, "models.py:1167-1169", "a Combo Box's strings, not decoded"
        ),
        description=known_loss(
            "models.py:1303-1305",
            "a control's description; spec §11.2 writes it verbose, nested under "
            "the front-panel Terminal line; " + _PHASE_D,
            "Descriptions: multi-line VI description, control descriptions, wire "
            "descriptions (§11.2)",
        ),
        starting_properties=not_carried(
            ROW_TAB,
            "models.py:1170-1172",
            "no model field holds the other starting properties",
        ),
        parent=carried(
            "NetlistFrame.body",
            "graph/netlist_fp_placement.py:57-65",
            "a control or indicator inside a structure is a line of its body",
        ),
        frame=carried(
            "NetlistFrame.body",
            "graph/netlist_fp_placement.py:57-65",
            "the frame the control or indicator sits in",
        ),
    ),
    **_rows(
        m.TunnelTerminal,
        kind=derived(
            f"{_BUILD}:457-499", "a structure's tunnels are its TunnelTerminals"
        ),
        tunnel_type=carried(
            "ScopeTerminal.declared",
            f"{_BUILD}:2200-2208",
            "loops; another structure's tunnel names its net by structure kind "
            "(:695-700)",
        ),
        boundary=carried(
            "NetlistScope.terminals",
            f"{_BUILD}:475-482,2203",
            "outer / inner decides a net's side (inputs, outputs, merges)",
        ),
        paired_id=carried(
            "NetlistScope.outputs",
            f"{_BUILD}:581-593,1016-1052",
            "the pairing is the merge that joins the two faces",
        ),
        frame=carried(
            "GammaCase.position", f"{_BUILD}:1775-1785", "the frame an inner face is in"
        ),
        mode=carried("ScopeTerminal.mode", f"{_BUILD}:2103"),
        conditional=carried("ScopeTerminal.conditional", f"{_BUILD}:2104"),
        condition_terminal=carried("EtaMerge.condition", f"{_BUILD}:2106-2108"),
        sr_initialized=carried("ScopeTerminal.source", f"{_BUILD}:2206"),
        sr_stack_depth=carried("ScopeTerminal.depth", f"{_BUILD}:2207"),
        frame_position=carried(
            "ScopeTerminal.frame",
            "graph/netlist_structure_io.py:190-203",
            "a Flat Sequence tunnel's frame; a Stacked Sequence's is "
            "FrameOutputDrive.position",
        ),
    ),
    # ----- VIContext and the facets it holds ----------------------------------
    **_rows(
        gm.VIContext,
        name=known_loss(
            "graph/render_lvnet.py:2361",
            "NetlistModule.vi_name is the VI's key; the printed name is an "
            "argument of the writer",
        ),
        library=known_loss("graph/queries.py:1498", "no netlist read"),
        qualified_name=known_loss("graph/queries.py:1499", "no netlist read"),
        inputs=carried("NetlistModule.inputs", f"{_BUILD}:2755-2765,2797"),
        outputs=carried("NetlistModule.outputs", f"{_BUILD}:2766,2798"),
        off_pane_inputs=carried(
            "ConnectorPane.terminals",
            f"{_BUILD}:2799",
            "NetlistModule has no list of its own for them",
        ),
        off_pane_outputs=carried(
            "NetlistModule.off_pane_outputs",
            f"{_BUILD}:2771-2779,2800",
            "wired ones; every one is in ConnectorPane.terminals",
        ),
        constants=carried(
            "NetlistModule.body",
            f"{_BUILD}:1729-1751",
            "a labeled constant is a NetlistConstant item; an unlabeled one is "
            "inlined in the ConstantRef of its wire",
        ),
        labels=known_loss(f"{_BUILD}:2349-2386", "see LabelNode.text"),
        terminals=derived(
            "graph/queries.py:1460-1476",
            "the legacy skeleton list is a copy of every node's terminals",
        ),
        data_flow=derived(
            f"{_BUILD}:1016-1136",
            "the model's nets are read from the graph's edges, the same wires "
            "get_wires lists",
        ),
        subvi_calls=derived(
            "graph/queries.py:1444-1455", "one entry per VINode call, by its name"
        ),
        poly_variants=known_loss(
            "graph/queries.py:1509", "no netlist read of a polymorphic VI's variants"
        ),
        properties=_PROPS,
        health=_HEALTH,
        connector_pattern_id=carried("ConnectorPane.pattern_id", f"{_BUILD}:2796"),
        description=carried("NetlistModule.description", f"{_BUILD}:2823"),
        language=carried("NetlistModule.language", f"{_BUILD}:2822"),
        panes=carried("NetlistModule.panes", f"{_BUILD}:2824"),
        front_panel_labels=carried(
            "NetlistModule.front_panel_labels", f"{_BUILD}:2825"
        ),
    ),
    **_rows(
        gm.TerminalRef,
        **{
            name: derived(
                "graph/queries.py:1460-1476",
                "a copy of a node terminal's own field, in the legacy skeleton list",
            )
            for name in ("id", "parent_id", "index", "type", "name", "direction")
        },
    ),
    **_rows(
        gm.SubVICall,
        call_name=derived("graph/queries.py:1448-1455", "the call's VINode name"),
        vi_name=derived("graph/queries.py:1448-1455", "the call's VINode name"),
    ),
    **_rows(
        gm.Constant,
        id=carried("NetlistConstant.uid", f"{_BUILD}:1715,1124"),
        value=carried("NetlistConstant.value", f"{_BUILD}:1707,1118"),
        static_vi_reference=carried(
            "NetlistInstance.kind",
            f"{_BUILD}:1828",
            "a Static VI Reference is a vi-server-reference node",
        ),
        lv_type=carried(
            "NetlistConstant.lv_type",
            f"{_BUILD}:1725",
            "labeled constants only (see ConstantNode.lv_type)",
        ),
        display_format=carried(
            "NetlistConstant.display_format", "graph/netlist_value.py"
        ),
        label_text=carried("NetlistConstant.label", f"{_BUILD}:998"),
        unit_label=carried("NetlistConstant.unit_label", f"{_BUILD}:1074"),
        unit_label_visible=carried(
            "NetlistConstant.unit_label_visible", f"{_BUILD}:1075"
        ),
        raw_value=known_loss("graph/queries.py:978", "describe only; no netlist read"),
        referenced_vi_key=known_loss(
            "graph/models.py:490-492",
            "no use in netlist_build.py / render_lvnet.py",
            "Static VI Reference target is not in the netlist model",
        ),
        unwritable=derived("graph/construction.py:253-257", _UNWRITABLE_TEXT),
        empty_variant=derived(
            "graph/models.py:502-504", "`value` is the display text `Variant()`"
        ),
        structured_value=known_loss(
            f"{_BUILD}:182", "see ConstantNode.structured_value"
        ),
        label=carried("NetlistConstant.label", f"{_BUILD}:1496"),
        default_matches_typedef=known_loss(
            "graph/models.py:793",
            "see ConstantNode.default_matches_typedef",
        ),
        value_class=known_loss("graph/models.py:797", "see ConstantNode.value_class"),
        value_class_version=known_loss(
            "graph/models.py:798", "see ConstantNode.value_class_version"
        ),
        parent=derived(
            _PLACEMENT, "placement is read from ConstantNode.parent / frame"
        ),
        frame=derived(_PLACEMENT, "placement is read from ConstantNode.parent / frame"),
    ),
    # ----- VI properties, health, tags, class context ------------------------
    **_same(
        gm.VIProperties,
        [
            "lv_version",
            "vi_type",
            "help_url",
            "lock_state",
            "execution",
            "window",
            "toolbar",
            "instance",
            "kind",
        ],
        _PROPS,
    ),
    **_same(
        gm.ExecutionProps,
        [
            "priority",
            "reentrancy",
            "exec_system",
            "run_when_opened",
            "show_fp_when_loaded",
            "show_fp_when_called",
            "close_fp_after_call",
            "auto_preallocate_arrays",
            "inline",
            "inlinable",
            "auto_error_handling",
            "allow_debugging",
            "always_calls_parent",
            "clear_indicators_when_called",
            "print_after_exec",
        ],
        _PROPS,
    ),
    **_same(
        gm.WindowProps,
        [
            "window_title",
            "window_bounds",
            "show_title_bar",
            "show_menu_bar",
            "show_toolbar",
            "show_scrollbar",
            "auto_center",
            "size_to_screen",
            "no_runtime_popup_menu",
            "scale_with_window",
            "mark_return_button",
            "auto_handle_menus",
            "can_close",
            "can_resize",
            "can_minimize",
            "transparent",
            "behavior",
        ],
        _PROPS,
    ),
    **_same(
        gm.ToolbarProps,
        ["hide_run_button", "hide_abort_button", "hide_free_run_button"],
        _PROPS,
    ),
    **_same(
        gm.InstanceProps,
        [
            "is_system_vi",
            "show_poly_selector",
            "hide_instance_caption",
            "draw_instance_icon",
            "remote_panel",
        ],
        _PROPS,
    ),
    **_same(
        gm.KindProps,
        [
            "typedef_status",
            "dynamic_dispatch",
            "source_only",
            "has_no_block_diagram",
            "is_instance_vi",
        ],
        _PROPS,
    ),
    **_same(
        gm.VIHealth,
        ["bad_node", "bad_subvi", "bad_subvi_link", "bad_compile", "broken_poly"],
        _HEALTH,
    ),
    **_same(
        m.SavedTag,
        ["name", "value", "undecoded"],
        carried(
            "NetlistModule.tags",
            f"{_BUILD}:2826",
            f"{_OBJECT_COPY}; §11.3 '{ROW_PROPS}' keeps it out of the text",
        ),
    ),
    **_same(
        gm.MethodAccessInfo,
        ["scope", "is_static", "must_override", "must_call_parent"],
        carried(
            "NetlistModule.class_context",
            "graph/queries.py:1890-1893",
            f"read into ClassContext; §11.3 '{ROW_PROPS}' keeps it out of the text",
        ),
    ),
    **_rows(
        gm.MethodAccessInfo,
        vi_name=derived(f"{_BUILD}:2827", "the method VI is the module's own VI"),
        is_accessor=known_loss(
            "graph/queries.py:1884-1893", "ClassContext has no accessor fields"
        ),
        accessor_type=known_loss(
            "graph/queries.py:1884-1893", "ClassContext has no accessor fields"
        ),
        accessor_field=known_loss(
            "graph/queries.py:1884-1893", "ClassContext has no accessor fields"
        ),
        accessor_path=known_loss(
            "graph/queries.py:1884-1893", "ClassContext has no accessor fields"
        ),
    ),
    **_same(
        gm.VIDotNetAssemblies,
        ["assemblies", "unreadable"],
        carried("NetlistModule.dependencies", f"{_BUILD}:2595-2605"),
    ),
    **_same(
        gm.VIMetadata,
        ["library", "qualified_name", "owning_libraries"],
        known_loss(
            "graph/queries.py:1484-1500",
            "read into VIContext, which no netlist read uses",
        ),
    ),
    **_rows(
        gm.VIMetadata,
        description=carried("NetlistModule.description", f"{_BUILD}:2823"),
        language=carried("NetlistModule.language", f"{_BUILD}:2822"),
    ),
    **_same(
        gm.FrontPanelPane,
        ["uid", "label"],
        carried("NetlistModule.panes", f"{_BUILD}:2824"),
    ),
    **_same(
        gm.FrontPanelFreeLabel,
        ["uid", "text"],
        carried("NetlistModule.front_panel_labels", f"{_BUILD}:2825"),
    ),
    **_same(
        gm.PolyInfo,
        ["is_polymorphic", "variants", "variant_keys", "selectors"],
        known_loss(
            "graph/queries.py:1509,1549-1575",
            "a polymorphic VI's variants are listed in VIContext.poly_variants, "
            "which no netlist read uses; a call shows the variant it resolves to "
            "through its qualified name",
        ),
    ),
    # ----- property rows and values ------------------------------------------
    **_rows(
        m.PropertyDef,
        segments=carried(
            "NetlistPropertyAccess.name", f"{_BUILD}:1212", "the names joined by `.`"
        ),
    ),
    **_rows(
        m.PropertySegment,
        name=carried("NetlistPropertyAccess.segments", f"{_BUILD}:1178"),
        code=carried("NetlistPropertyAccess.codes", f"{_BUILD}:1179"),
        data_type_desc=known_loss(f"{_BUILD}:1132-1182", "no netlist read"),
        omid_type_desc=derived(
            "parser/property_class_types.py:19-34",
            "read into class_type, the type the text carries",
        ),
        class_type=carried("NetlistPropertyAccess.class_type", f"{_BUILD}:1180"),
    ),
    **_lv_type_rows(),
    **_same(
        m.ClusterField,
        ["name", "type", "labelled"],
        carried(
            "NetlistTerminalBinding.lv_type",
            f"{_BUILD}:1372",
            f"inside LVType.fields; {_OBJECT_COPY}",
        ),
    ),
    **_rows(
        m.EnumValue,
        disabled=carried(
            "NetlistTerminalBinding.lv_type",
            f"{_BUILD}:1372",
            f"inside LVType.values; {_OBJECT_COPY}; the type's `disabled-items=` "
            "part (§10.2)",
        ),
    ),
    **_same(
        m.EnumValue,
        ["value", "description"],
        carried(
            "NetlistTerminalBinding.lv_type",
            f"{_BUILD}:1372",
            f"inside LVType.values; {_OBJECT_COPY}; §11.3 'enum item descriptions, "
            "a type's description and descriptor label' keeps the description out "
            "of the text",
        ),
    ),
    **_same(
        m.PaneSlot,
        [
            "index",
            "is_output",
            "type",
            "name",
            "dynamic_dispatch",
            "follows",
            "wiring_rule",
        ],
        carried(
            "NetlistTerminalBinding.lv_type",
            f"{_BUILD}:1372",
            f"inside LVType.pane; {_OBJECT_COPY}",
        ),
    ),
    **_same(
        m.EventRegRow,
        ["name", "event_type", "type"],
        carried(
            "NetlistTerminalBinding.lv_type",
            f"{_BUILD}:1372",
            f"inside LVType.event_rows; {_OBJECT_COPY}",
        ),
    ),
    **_same(
        m.WireStyle,
        ["color", "width", "line_style", "edge_color", "core_width", "fill_pattern"],
        carried(
            "NetlistTerminalBinding.lv_type",
            f"{_BUILD}:1372",
            f"inside LVType.wire_style; {_OBJECT_COPY}",
        ),
    ),
    **_rows(
        m.ValuesNotKept,
        element_count=derived(
            "models.py:75-76",
            "the constant's display text `<N elements, values not kept>`",
        ),
        dimension_sizes=known_loss(
            "models.py:75-76", "the display text names the count, not the sizes"
        ),
        element_bytes=known_loss("models.py:69-72", "no netlist read; `compare=False`"),
        element_type=known_loss("models.py:69-73", "no netlist read; `compare=False`"),
    ),
    **_rows(
        m.UndecodedPicture,
        byte_count=derived("models.py:94-95", "the display text names the byte count"),
    ),
    **_rows(
        m.UnreadPrivateData,
        class_name=derived("models.py:112-113", "the display text names the class"),
    ),
    **_rows(
        m.ValueNotStored,
        detail=known_loss("models.py:127-128", "the display text leaves it out"),
    ),
    **_rows(
        m.UnreadPath,
        path_type=derived("models.py:145-146", "the display text names the type code"),
    ),
    **_rows(
        m.UnreadFixedPoint,
        detail=derived("models.py:190-191", "the display text names the detail"),
    ),
    **_same(m.FixedPointFormat, ["signed", "word_bits", "integer_bits"], _LV_TYPE),
    **_rows(
        m.TimedParts,
        config_node=carried(
            "XDataNodeSettings.role", "graph/timed_structure.py:timed_owners"
        ),
        output_node=carried(
            "XDataNodeSettings.role", "graph/timed_structure.py:timed_owners"
        ),
        frames=carried(
            "XDataNodeSettings.role", "graph/timed_structure.py:timed_owners"
        ),
    ),
    **_rows(
        m.TimedFrameParts,
        left_node=carried(
            "XDataNodeSettings.role", "graph/timed_structure.py:timed_owners"
        ),
        right_node=carried(
            "XDataNodeSettings.role", "graph/timed_structure.py:timed_owners"
        ),
    ),
    **_rows(
        m.VariantData,
        value_type=known_loss(
            f"{_BUILD}:182",
            "a Variant constant's value reaches the model as display text, not as its "
            "type, value and attributes; phase B keeps the value and lets the writer "
            "spell it (spec §10.3)",
        ),
        value=known_loss(f"{_BUILD}:182", "see VariantData.value_type"),
        attributes=known_loss(f"{_BUILD}:182", "see VariantData.value_type"),
    ),
}
