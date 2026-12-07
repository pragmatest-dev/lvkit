"""Read-only SQL query surface over a project's facts index.

This is the relational half of the query architecture (design doc
``docs/_internal/design/lvkit-query-surface.md`` §3): the ONE ``query`` entry
point over the whole project's facts, answering a question like *"count the
names this project uses for error indicators"* as a single ``GROUP BY``
histogram rather than a row dump.

Callers get **read-only SQL over a small, curated VIEW layer**: ``vi``,
``terminal``, ``constant``, ``node``, ``type_use``, ``class_fact``, ``lvproj``,
the type catalog (``type``, ``type_field``, ``type_item``, ``vi_used_type``)
and the ``.ctl`` controls (``typedef``, ``typedef_field``, ``typedef_ref``,
``typedef_use``, ``typedef_type``) — see ``VIEWS`` for the exact, current list.
The physical tables (``store.py``) can churn underneath; the views are the
public contract.

Security is enforced **structurally**, not by string-matching the SQL (design
§3a — Anthropic's own Postgres MCP shipped a read-only-bypass injection because
it grepped):

1. the DB is opened ``mode=ro`` — writes are impossible at the file layer;
2. an ``authorizer`` denies every action except SELECT/READ/FUNCTION/RECURSIVE
   — so ``PRAGMA``/``ATTACH``/``DELETE`` are refused even inside a crafted
   statement, and even if (1) were bypassed;
3. ``execute`` runs exactly one statement (a second, stacked statement raises);
4. a wall-clock progress handler interrupts a runaway query;
5. results are row-capped.

Transitive reachability (blast-radius/callers) deliberately stays OUT of this
surface — it lives in :mod:`lvkit.index.query` as typed graph ops (design §4).
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import store

# The SQLite authorizer actions a read-only query may perform.
_ALLOWED_ACTIONS = frozenset(
    {
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_RECURSIVE,
    }
)

DEFAULT_ROW_CAP = 1000
DEFAULT_TIMEOUT_S = 2.0


class QueryError(Exception):
    """A query was rejected (not a SELECT, unindexed project) or timed out.

    Raised LOUD and specific so the caller/agent can correct itself, per the
    "fail loud, never silent-wrong" discipline in the design doc (§3b).
    """


# --- The curated view layer -------------------------------------------------
# One source of truth: each view's SELECT body AND a per-column description
# (used verbatim by :func:`describe_schema` so an agent grounds itself in real
# column names instead of guessing). Keep the surface SMALL and well-named —
# that is the regime where LLM-authored SQL is reliable (design §3b).


@dataclass(frozen=True)
class _View:
    body: str
    columns: dict[str, str]

    @property
    def select_list(self) -> str:
        return ", ".join(self.columns)


VIEWS: dict[str, _View] = {
    "vi": _View(
        body="FROM vis",
        columns={
            "path": "absolute path to the .vi file (the VI's identity key)",
            "name": "bare VI filename, e.g. 'run.vi'",
            "qualified_name": "class/lib-qualified name (e.g. 'Foo.lvclass:run.vi')",
            "library": "owning .lvclass/.lvlib, or NULL",
            "is_stub": "1 if the VI could not be fully loaded (placeholder facts)",
            "impact_score": "count of transitive dependents (0 until a full refresh)",
            "callers_count": "number of in-repo VIs that STATICALLY call this VI "
            "(the in-degree of the node-spine call graph: distinct callers via "
            "node.callee_path). 0 == no static caller — dead code OR a top-level "
            "entry point OR a VI reached only dynamically (Call-By-Reference / VI "
            "Server / async launch), which no static graph can link. Reliable for "
            "uncalled-VI detection; keyed on VI path, so it classifies even VIs "
            "whose qualified_name is NULL.",
            "lv_version": "LabVIEW version the VI was saved with, "
            "'Major.Minor.Bugfix' (e.g. '21.0.0'), or NULL if absent",
            "vi_type": "VI kind from the Instrument record: 'VI', 'Global VI', "
            "'Control', 'Polymorphic VI', or 'unknown (code N)'; NULL if absent",
            "lock_state": "VI Properties -> Protection: 'unlocked', 'locked', "
            "or 'password_protected'",
            # -- exec_* : VI Properties -> Execution -------------------------
            "exec_priority": "VI Properties -> Execution priority (LVSR "
            "Priority, faithfully decoded): 'background', 'normal', "
            "'above_normal', 'high', 'time_critical', or 'subroutine'",
            "reentrancy": "VI Properties -> Execution reentrant-execution "
            "mode (LVSR IsReentrant/SaveParallel + PooledReentrancy, "
            "faithfully decoded): 'non_reentrant', 'shared_clone', "
            "or 'preallocated_clone'",
            "exec_system": "VI Properties -> Execution preferred execution "
            "system (LVSR PrefExecSyst, faithfully decoded): "
            "'same_as_caller', 'user_interface', 'standard', "
            "'instrument_io', 'data_acquisition', 'other_1', or 'other_2'",
            "exec_run_when_opened": "1 if 'Run when opened' is enabled",
            "exec_show_fp_when_loaded": "1 if the front panel shows when the "
            "VI is loaded into memory",
            "exec_show_fp_when_called": "1 if the front panel shows when the "
            "VI is called as a subVI",
            "exec_close_fp_after_call": "1 if the front panel closes "
            "afterwards when called as a subVI",
            "exec_auto_preallocate_arrays": "1 if 'Auto handle array/string "
            "resizing at subVI boundary' is enabled",
            "exec_inline": "1 if the VI is set to inline into its callers",
            "exec_inlinable": "1 if the block diagram is eligible for inlining",
            "exec_auto_error_handling": "1 if automatic error handling is "
            "enabled for this VI",
            "exec_allow_debugging": "1 if 'Allow debugging' is enabled",
            "exec_always_calls_parent": "1 if a dynamic-dispatch override "
            "always calls its parent implementation first",
            "exec_print_after_exec": "1 if 'Print panel after execution' is enabled",
            # -- window_* : VI Properties -> Window Appearance ---------------
            "window_title": "the custom window title, or NULL when the window "
            "title is the VI name",
            "window_show_title_bar": "1 if the front panel window shows a title bar",
            "window_show_menu_bar": "1 if the front panel window shows a menu bar",
            "window_show_toolbar": "1 if the front panel window shows a toolbar",
            "window_show_scrollbar": "raw ShowScrollBar bitmask, verbatim, "
            "or NULL if unset",
            "window_auto_center": "1 if the front panel window auto-centers on screen",
            "window_size_to_screen": "1 if the front panel window auto-sizes "
            "to the screen",
            "window_no_runtime_popup_menu": "1 if the runtime shortcut menu "
            "is disabled",
            "window_scale_with_window": "1 if front-panel objects scale with "
            "the window",
            "window_mark_return_button": "1 if the default Enter/Return "
            "button is highlighted",
            "window_auto_handle_menus": "1 if the VI auto-handles its own "
            "menu selections",
            "window_can_close": "1 if the window's close button is enabled",
            "window_can_resize": "1 if the window is user-resizable",
            "window_can_minimize": "1 if the window's minimize button is enabled",
            "window_transparent": "1 if the window is drawn transparent",
            # -- toolbar_* : hidden toolbar buttons ---------------------------
            "toolbar_hide_run_button": "1 if the Run button is hidden",
            "toolbar_hide_abort_button": "1 if the Abort button is hidden",
            "toolbar_hide_free_run_button": "1 if the Run Continuously "
            "button is hidden",
            # -- instance_* : instance / poly-VI flags ------------------------
            "instance_is_system_vi": "1 if flagged as a LabVIEW system VI",
            "instance_show_poly_selector": "1 if a polymorphic VI shows its "
            "instance selector",
            "instance_hide_instance_caption": "1 if a poly-VI instance hides "
            "its caption",
            "instance_draw_instance_icon": "1 if a poly-VI instance draws its own icon",
            "instance_remote_panel": "1 if front-panel remote access is enabled",
            # -- kind_* : what ROLE the VI plays (VIProperties.kind -- a
            # sub-struct of VI Properties, like exec_*/window_*/…) ----------
            "kind_typedef_status": "VI type-definition kind "
            "(LVSR TypeDefVI + StrictTypeDefVI, faithfully decoded): "
            "'not_a_typedef', 'typedef', or 'strict_typedef'",
            "kind_dynamic_dispatch": "1 if this VI participates in "
            "dynamic dispatch (a class method override point)",
            "kind_source_only": "1 if the VI is source-only/separate "
            "compiled code (no cached object code saved)",
            "kind_has_no_block_diagram": "1 if the block diagram was "
            "stripped (a run-only distribution build)",
            "kind_is_instance_vi": "1 if this is a generated poly-VI "
            "instance, not the poly wrapper itself",
            # -- health_* : compile health (VIHealth -- a facet SIBLING to
            # VI Properties above, never nested under it) -------------------
            "health_bad_node": "1 if the VI has a broken node",
            "health_bad_subvi": "1 if the VI calls a broken subVI",
            "health_bad_subvi_link": "1 if a subVI call link is broken (unresolved)",
            "health_bad_compile": "1 if the VI failed to compile",
            "health_broken_poly": "1 if a polymorphic VI has a broken variant",
            "health_is_broken": "1 if ANY of health_bad_node/health_bad_subvi/"
            "health_bad_subvi_link/health_bad_compile/health_broken_poly is "
            "set (precomputed OR of the five). The health_* flags are the state "
            "saved in the VI file, not whether the VI is broken against its "
            "current dependencies",
        },
    ),
    "terminal": _View(
        body="FROM terminals",
        columns={
            "vi_path": "path of the VI this connector-pane terminal belongs to",
            "name": "terminal label, e.g. 'error out'",
            "direction": "'input' or 'output' ('output' == an indicator)",
            "is_indicator": "1 if an indicator (output side of the connector pane)",
            "is_public": "1 if on the public connector pane",
            "control_type": "front-panel control class, or NULL",
            "field_names": "JSON array of cluster field names (for cluster terminals)",
            "type_descriptor": "the exact LabVIEW type descriptor, e.g. 'DBL', "
            "'MethodEnum{setUp, testMethod, tearDown}', 'Error', "
            "'TestCase.lvclass'; '' when the type is unresolved. Open-ended (one "
            "per typedef/cluster shape/class) — enumerate this project's actual "
            "descriptors with SELECT DISTINCT type_descriptor; for kind-level "
            "filters (all clusters, all enums) use type_kind, which is a closed "
            "set",
            "type_kind": "kind of the type: primitive | enum | cluster | array | "
            "ring | typedef_ref | class; NULL when genuinely unknown",
            "enum_values": "JSON array of enum/ring member names in ordinal order "
            "(empty for non-enum terminals) — query for terminals whose enum "
            "carries a given member via e.g. "
            '"WHERE enum_values LIKE \'%"setUp"%\'"',
            "type_id": "structural id of this terminal's type — join to type / "
            "type_field / type_item; NULL when the type is unresolved",
        },
    ),
    "constant": _View(
        body="FROM constants",
        columns={
            "vi_path": "path of the VI the constant lives in",
            "value": "the constant's literal value, as text",
            "label": "the constant's label, or NULL",
            "type_descriptor": "the exact LabVIEW type descriptor, e.g. 'DBL', "
            "'Error', 'MethodEnum{setUp, tearDown}'; '' when unresolved. "
            "Open-ended — enumerate this project's actual descriptors with "
            "SELECT DISTINCT type_descriptor; for kind-level filters use "
            "type_kind, which is a closed set",
            "type_kind": "kind of the type: primitive | enum | cluster | array | "
            "ring | typedef_ref | class; NULL when genuinely unknown",
            "wired_to": "what the constant wires into, e.g. 'indicator'",
            "type_id": "structural id of the constant's type — join to type; "
            "NULL when unresolved",
        },
    ),
    "type": _View(
        body="FROM types",
        columns={
            "type_id": "structural id: the same shape gets the same id in every VI "
            "and .ctl; a same-NAMED type with a different structure gets a "
            "different id (a name is not identity)",
            "kind": "primitive | enum | cluster | array | ring | typedef_ref | class",
            "descriptor": "the LabVIEW type descriptor (LVType.type_descriptor())",
            "name": "the class or typedef name (e.g. 'Config.ctl'), NULL for an "
            "anonymous type",
            "dimensions": "array dimensions, or NULL",
            "element_type_id": "an array's (or parametrized refnum's) element "
            "type_id, or NULL",
        },
    ),
    "type_field": _View(
        body="FROM type_fields",
        columns={
            "type_id": "the cluster this field belongs to",
            "seq": "field order within the cluster, from 0",
            "name": "field name",
            "field_type_id": "the field's own type_id (join to type), or NULL when "
            "unresolved. Nesting: a type is 'inside' T when reached from T by "
            "field_type_id / element_type_id links",
        },
    ),
    "type_item": _View(
        body="FROM type_items",
        columns={
            "type_id": "the enum/ring this item belongs to",
            "seq": "item order (by value)",
            "name": "item name",
            "value": "the item's ordinal value",
        },
    ),
    "vi_used_type": _View(
        body="FROM vi_types",
        columns={
            "vi_path": "path of the VI",
            "type_id": "a type the VI uses: its terminals' and constants' types AND "
            "every type nested inside them (so 'VIs that use type T, directly or "
            "nested' is a plain filter on this view, no recursion)",
        },
    ),
    "node": _View(
        body="FROM nodes",
        columns={
            "vi_path": "path of the VI this block-diagram node lives in",
            "ord": "the node's position in deterministic block-diagram order "
            "within its VI (ORDER BY ord to preserve that order)",
            "uid": "the node's stable graph uid within its VI (the join target "
            "for parent_uid containment walks)",
            "kind": "the specific node kind, a CLOSED set: vi (a SubVI call site) "
            "| primitive | constant | local_variable | global_variable (reads or "
            "writes a control of a Global VI) | shared_variable (reads or writes "
            "a variable of a project library) | formula | case | while | for | "
            "sequence | event | disabled | inplace | other",
            "name": "resolved node label (primitive / SubVI / structure name). "
            "HUMAN-CONVENIENCE ONLY — localized and variant-dependent; for "
            "primitives filter on prim_id and for SubVI calls on qualified_name "
            "(the ROBUST identifiers). Use name only to eyeball results.",
            "prim_id": "the LabVIEW primitive id (stable integer) for "
            "kind='primitive'; NULL otherwise. THE robust primitive filter — "
            "prefer it over name.",
            "qualified_name": "for kind='vi', the callee SubVI's qualified name "
            "(the unresolved call key); for kind='global_variable', the Global "
            "VI's qualified name; for kind='shared_variable', the project library's "
            "qualified name (NULL when the VI records none), so 'VIs that use "
            "library X' = SELECT DISTINCT vi_path FROM node WHERE "
            "kind='shared_variable' AND qualified_name=X (name is the variable "
            "read or written; callee_path stays NULL: a library is not a VI); "
            "NULL otherwise. The robust filter for "
            "SubVI-based operations (e.g. vi.lib queue/event VIs).",
            "callee_key": "for kind='vi', the callee SubVI's identity as the "
            "calling VI recorded it: the callee's file path (or, when the file is "
            "absent, the path the caller recorded for it); NULL when the call "
            "records none. callee_path is this when it is an indexed VI.",
            "callee_path": "for kind='global_variable', the Global VI resolved to "
            "an in-repo VI path by its qualified name, so 'VIs that use Global VI X' "
            "= SELECT DISTINCT vi_path FROM node WHERE kind='global_variable' AND "
            "callee_path=X (a global variable is a use, not a call: it adds no "
            "edge to the call graph below, and name is the control read or "
            "written). For kind='vi', the callee SubVI's callee_key when it "
            "is an in-repo VI (NULL when the callee is external). THIS IS the "
            "call graph: "
            "direct callers of X = SELECT DISTINCT vi_path FROM node WHERE "
            "callee_path=X; transitive blast radius = a WITH RECURSIVE over "
            "callee_path; and vi.callers_count / vi.impact_score are the "
            "precomputed counts (in-degree / transitive-dependent count) built "
            "from this same edge. Dynamic-dispatch calls resolve to the runtime "
            "class method.",
            "object_name": "property/invoke target class (e.g. 'Bool'), or NULL",
            "method_name": "invoke-node method name, or NULL",
            "network_path": "for kind='shared_variable', the path a "
            "network-published variable is published at (e.g. "
            "'\\\\.\\SV Sample\\Value'); NULL for a single-process variable "
            "and every other kind",
            "library_unreadable": "for kind='shared_variable', why the VI's "
            "link table record for the node's library could not be decoded; "
            "NULL otherwise",
            "parent_uid": "uid of the CONTAINING structure node (STRUCTURAL "
            "nesting only, NOT a wire), or NULL at top level. Self-join child.node "
            "to parent.node ON child.parent_uid=parent.uid AND "
            "child.vi_path=parent.vi_path to find 'X inside structure Y'; walk it "
            "with WITH RECURSIVE for full containment.",
            "frame": "the selector value of the containing frame (which case/event "
            "frame this node sits in), or NULL. Filter with parent_uid to get a "
            "structure's per-frame contents.",
            "variable_access": "read or write for a local, global, or shared "
            "variable access; NULL for other nodes and control reference constants",
            "variable_id": "local: control terminal uid scoped by vi_path; global: "
            "the control's position in the global VI's controls as this caller "
            "saved it (it changes if the global's controls are reordered and the "
            "caller is re-saved), scoped by callee_key; shared: persistent id from "
            "the link record. NULL when the access or its identity is unavailable.",
        },
    ),
    "event_source": _View(
        body=(
            "FROM (SELECT n.vi_path, n.uid AS structure_uid, e.key AS ord, "
            "json_extract(e.value, '$.frame') AS frame, "
            "json_extract(e.value, '$.event') AS event, "
            "json_extract(e.value, '$.type_code') AS type_code, "
            "json_extract(e.value, '$.event_type') AS event_type, "
            "json_extract(e.value, '$.source_terminal_id') AS source_terminal_id, "
            "json_extract(e.value, '$.source_object_uid') AS source_object_uid, "
            "json_extract(e.value, '$.dynamic_index') AS dynamic_index, "
            "json_extract(e.value, '$.dynamic_name') AS dynamic_name "
            "FROM nodes AS n, json_each(n.event_sources) AS e WHERE n.kind = 'event')"
        ),
        columns={
            "vi_path": "path of the VI owning the Event Structure",
            "structure_uid": "Event Structure uid within vi_path",
            "ord": "event index across the structure in stored order",
            "frame": "the frame the event is handled in, the same value as "
            "node.frame of a node inside that frame (several events may select "
            "one frame)",
            "event": "the event's name as the frame label shows it, e.g. "
            '"Pane": Mouse Up or Timeout',
            "type_code": "LabVIEW event type code, or NULL when absent",
            "event_type": "name of the event type, or NULL when lvkit has no name "
            "for the type code",
            "source_terminal_id": "front-panel source terminal, or NULL if unresolved",
            "source_object_uid": "uid of the front-panel object the event "
            "comes from, as the file stores it, or NULL",
            "dynamic_index": "one-based registration row, or NULL for a static event",
            "dynamic_name": "decoded dynamic User Event name, or NULL",
        },
    ),
    "type_use": _View(
        body="FROM type_uses",
        columns={
            "vi_path": "path of the VI referencing the type",
            "type_key": "a class or typedef name the VI's terminals reference",
        },
    ),
    "typedef": _View(
        body="FROM typedefs",
        columns={
            "path": "path of the .ctl control file",
            "name": "its file name",
            "library": "the .lvlib that owns it, or NULL",
            "is_stub": "1 if the control could not be read (kept so it is not "
            "retried until the file changes)",
            "stub_reason": "why an unreadable control could not be read, else NULL",
            "type_id": "the control's own type — join to type / type_field / "
            "type_item",
            "kind": "the control's own type family: cluster | enum | ring | "
            "primitive | array | ...",
            "default_text": "a scalar / enum / ring / array control's own recorded "
            "default (an enum default is its item name; a saved array is [a, b]); "
            "NULL for a cluster, whose defaults are on typedef_field",
        },
    ),
    "typedef_field": _View(
        body="FROM typedef_fields",
        columns={
            "typedef_path": "path of the .ctl control the field belongs to",
            "seq": "the field's order in the whole tree (depth-first), from 0",
            "parent_seq": "seq of the containing field, NULL at the top level "
            "(walk nesting with parent_seq)",
            "depth": "nesting depth, 0 at the top level",
            "name": "field name",
            "type_id": "the field's type (join to type), NULL when unresolved",
            "default_text": "the default the control's front panel records for the "
            "field (a saved array as [a, b]), or NULL",
        },
    ),
    "typedef_ref": _View(
        body="FROM typedef_refs",
        columns={
            "typedef_path": "path of the .ctl control",
            "ref_path": "path of the referenced file, NULL when it is not on disk",
            "ref_name": "the referenced file's qualified name",
            "ref_kind": "vi | class | library | typedef",
            "rel": "'uses' (the control references it) or 'owned_by' (a library "
            "that owns it, or the class whose private data it is)",
        },
    ),
    "typedef_use": _View(
        body="FROM typedef_uses",
        columns={
            "vi_path": "path of the VI",
            "typedef_path": "path of a .ctl control the VI depends on (a graph "
            "edge, identified by PATH — not by name, so two same-named controls in "
            "different folders are distinct). Join to typedef for its facts",
        },
    ),
    "typedef_type": _View(
        body="FROM typedef_types",
        columns={
            "typedef_path": "path of the .ctl control",
            "type_id": "a type the control uses: its own type AND every type "
            "nested inside it (so 'controls containing type T' is a plain filter)",
        },
    ),
    "class_fact": _View(
        body="FROM class_facts",
        columns={
            "vi_path": "path of the class-member VI",
            "owning_class": "the .lvclass this VI is a method of",
            "parent": "the parent class, or NULL",
            "scope": "member scope (public/private/protected/community), or NULL",
            "is_accessor": "1 if the class lists this VI in a property folder",
            "accessor_field": "the property whose folder lists this VI, or NULL",
            "accessor_path": "that property's path in the class's project tree "
            "(folders and property, ':'-separated), the name a class Property "
            "Node row uses, or NULL",
            "private_data": "JSON array of the owning class's private-data fields "
            "(incl. inherited), each rendered 'name: <type_descriptor>', e.g. "
            '\'["testName: String", "result: TestResult.lvclass"]\'',
            "is_static": "1 if this method is a static (non-dynamic-dispatch) "
            "class method",
            "must_override": "1 if a child class MUST provide its own "
            "implementation of this dynamic-dispatch method",
            "must_call_parent": "1 if an override of this method MUST call its "
            "parent implementation",
            "class_version": "the owning class's NI.Lib.Version (dotted-quad "
            "string, e.g. '1.0.0.7'), or NULL if absent",
            "ancestors": "JSON array of the owning class's FULL ancestor chain, "
            "nearest-first (immediate parent first); may be a PREFIX of the true "
            "chain if an ancestor's .lvclass isn't present in this checkout",
        },
    ),
    "lvproj": _View(
        body="FROM lvproj_members",
        columns={
            "lvproj_path": "abs path to the .lvproj file (a LabVIEW project)",
            "lvproj_name": "the .lvproj stem, e.g. 'VIUnit'",
            "member_name": "member item name as declared in the .lvproj",
            "member_url": "raw member URL from the .lvproj (before path resolution)",
            "resolved_path": "abs on-disk path the URL resolves to, or NULL",
            "member_type": "member kind by extension: VI | Control | LVClass | Library",
            "is_in_repo": "1 if resolved_path is a file UNDER the indexed repo root",
            "target": "build/execution target it sits under, e.g. 'My Computer'",
            "is_dependency": "1 if in the auto-collected Dependencies group "
            "(transitive ref, mostly vi.lib); 0 if the project's own content",
        },
    ),
}


@dataclass
class ViewColumn:
    name: str
    description: str


@dataclass
class ViewInfo:
    name: str
    columns: list[ViewColumn]


@dataclass
class QueryResult:
    """A columnar result set (design §9.1 — compact for token economy)."""

    columns: list[str]
    rows: list[list[object]]
    truncated: bool = False
    row_count: int = field(default=0)

    def __post_init__(self) -> None:
        self.row_count = len(self.rows)


def describe_schema() -> list[ViewInfo]:
    """List the queryable views and their columns (schema introspection).

    An agent should call this first so it writes SQL against real column names
    instead of hallucinating them (design §3b)."""
    return [
        ViewInfo(
            name=name,
            columns=[ViewColumn(col, desc) for col, desc in view.columns.items()],
        )
        for name, view in VIEWS.items()
    ]


def _install_views(conn: sqlite3.Connection) -> None:
    """Define the public views as TEMP views on a read-only connection.

    TEMP views live in the connection's writable temp schema, so this works
    even though the main DB is opened read-only. Done BEFORE the authorizer is
    installed, so the CREATEs aren't denied.
    """
    for name, view in VIEWS.items():
        conn.execute(
            f"CREATE TEMP VIEW {name} AS SELECT {view.select_list} {view.body}"
        )


def _authorizer(
    action: int, _arg1: object, _arg2: object, _db_name: object, _trigger: object
) -> int:
    """Deny every action except reads — the structural read-only boundary.

    Blocks PRAGMA/ATTACH/DETACH and every write even inside a crafted single
    statement. Read-only file mode already stops writes; this is defence in
    depth AND the only thing that stops PRAGMA/ATTACH on a read-only handle.
    """
    if action in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


_LEADING_NOISE = re.compile(r"^\s*(?:--[^\n]*\n|/\*.*?\*/|\s+)", re.DOTALL)


def _first_keyword(sql: str) -> str:
    """The first SQL keyword, skipping leading whitespace and comments."""
    s = sql
    while True:
        m = _LEADING_NOISE.match(s)
        if not m or m.end() == 0:
            break
        s = s[m.end() :]
    m = re.match(r"[A-Za-z_]+", s)
    return m.group(0).upper() if m else ""


def run_query(
    project_root: Path,
    sql: str,
    *,
    row_cap: int = DEFAULT_ROW_CAP,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> QueryResult:
    """Run one read-only ``SELECT``/``WITH`` against the project's index views.

    Raises :class:`QueryError` if the project has no index yet, the statement
    is not a single SELECT/CTE, or the query exceeds ``timeout_s``.
    """
    kw = _first_keyword(sql)
    if kw not in ("SELECT", "WITH"):
        raise QueryError(
            "only read-only SELECT/WITH queries are allowed "
            f"(statement started with {kw or '<empty>'!r})"
        )

    db_file = store.db_path(project_root)
    if not db_file.exists():
        raise QueryError(
            f"no index for {project_root} — build it first (e.g. `lvkit index`)"
        )

    # mode=ro (NOT immutable): immutable would ignore the -wal file and miss
    # rows a writer left in the WAL that aren't checkpointed yet.
    conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
    try:
        _install_views(conn)

        deadline = time.monotonic() + timeout_s

        def _progress() -> int:
            return 1 if time.monotonic() > deadline else 0

        conn.set_progress_handler(_progress, 2000)
        conn.set_authorizer(_authorizer)

        try:
            cur = conn.execute(sql)
            fetched = cur.fetchmany(row_cap + 1)
        except sqlite3.OperationalError as e:
            # progress-handler abort surfaces as "interrupted"
            if "interrupt" in str(e).lower():
                raise QueryError(f"query exceeded the {timeout_s:g}s time limit") from e
            raise QueryError(str(e)) from e
        except sqlite3.Warning as e:
            # stacked statements ("SELECT 1; DROP TABLE vis") — sqlite3.Warning
            # is NOT a subclass of sqlite3.Error, so it needs its own clause.
            raise QueryError(f"one statement per query only ({e})") from e
        except sqlite3.Error as e:
            # includes "not authorized" from the authorizer (defence in depth)
            raise QueryError(str(e)) from e

        columns = [d[0] for d in cur.description] if cur.description else []
        truncated = len(fetched) > row_cap
        rows = [list(r) for r in fetched[:row_cap]]
        return QueryResult(columns=columns, rows=rows, truncated=truncated)
    finally:
        conn.close()


# --- Canned aggregates (hot paths — design §3b, §7.2) -----------------------

ERROR_INDICATOR_HISTOGRAM_SQL = (
    "SELECT name, COUNT(*) AS n FROM terminal "
    "WHERE type_descriptor = 'Error' AND direction = 'output' "
    "GROUP BY name ORDER BY n DESC, name"
)


def error_indicator_histogram(project_root: Path) -> QueryResult:
    """Count the names this project uses for error indicators (the driving
    question) — returns the small histogram, never the raw terminal rows."""
    return run_query(project_root, ERROR_INDICATOR_HISTOGRAM_SQL)


UNCALLED_VIS_SQL = (
    "SELECT path, name, library FROM vi WHERE callers_count = 0 ORDER BY name"
)


def uncalled_vis(project_root: Path) -> QueryResult:
    """The project's dead code: VIs that no in-repo VI STATICALLY calls (also
    top-level entry points and VIs reached only dynamically). A straight
    ``callers_count = 0`` filter on the ``vi`` view — the precomputed in-degree
    of the node-spine call graph, keyed on VI path so it classifies even VIs
    whose ``qualified_name`` is NULL."""
    return run_query(project_root, UNCALLED_VIS_SQL)
