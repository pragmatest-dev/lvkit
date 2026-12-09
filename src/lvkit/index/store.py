"""SQLite persistence for the facts index.

``~/.lvkit/cache/projects/<slug>/index/<fp>/index.db`` — one DB per project root,
``<slug>`` from ``cache_paths._slug(project_root)`` (the same readable,
path-derived slug the extraction cache uses for per-project namespaces).

Built directly from the resolved ``project_root`` (not
``cache_paths.classify()``): ``classify()`` intentionally makes a *vendored*
corpus with its own ``.git`` (e.g. a sample repo cloned under
``.lvkit/cache/samples/``) share its *outer* project's cache namespace, so
many VIs extracted from many corpora don't sprawl into many extraction cache
dirs. The index is different — a caller who runs ``lvkit index
<path-to-that-corpus>`` is deliberately scoping the index to that corpus, and
expects its own DB, not to be silently folded into the outer project's.

WAL mode. Tables: ``vis``, ``terminals``, ``constants``, ``nodes`` (the
block-diagram node spine; its ``kind='vi'`` rows carry the call graph via
``callee_path``), ``type_uses``, ``vi_types``, ``vi_typedef_versions``,
``class_facts``, and a ``meta(vi_path, content_sha)`` freshness row per VI.
Upsert by path: ``save()`` deletes then reinserts every row belonging to each
given ``VIFacts.path`` (safe for both a full rebuild and a partial refresh).
The shared type catalog (``types``/``type_fields``/``type_items``) lives in
``store_types.py``; the ``.ctl`` control tables (``typedefs`` and its children)
in ``store_typedefs.py`` — both included here via schema string concatenation
and reset by the same ``_ALL_TABLES``/fingerprint machinery.

**The whole DB is a CACHE of derived facts.** Per-VI freshness is keyed on VI
*bytes* (``meta.content_sha``); the DB as a whole is keyed on a fingerprint of
lvkit's own facts-producing source (``index_meta`` — see ``_facts_fingerprint``)
so it self-invalidates the instant that code or bundled data changes, with no
version bump to forget. See ``_ensure_facts_version``.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, cast

from .. import cache_paths
from ..models import LVTypeKind
from .model import (
    ClassFact,
    ConstantFact,
    EventSourceFact,
    LVProjMemberFact,
    NodeFact,
    NodeKind,
    TerminalFact,
    TypedefFacts,
    TypedefVersionFact,
    VariableAccess,
    VIFacts,
    WiredTo,
)
from .store_typedefs import (
    TYPEDEFS_SCHEMA,
    delete_typedef,
    read_typedef_dependents,
    read_typedef_libraries,
    read_typedef_shas,
    write_typedefs,
)
from .store_types import (
    TYPES_SCHEMA,
    drop_unused_types,
    record_types,
    require_types,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS vis (
    path TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    qualified_name TEXT,
    library TEXT,
    is_stub INTEGER NOT NULL DEFAULT 0,
    content_sha TEXT NOT NULL DEFAULT '',
    impact_score INTEGER NOT NULL DEFAULT 0,
    callers_count INTEGER NOT NULL DEFAULT 0,
    lv_version TEXT,
    vi_type TEXT,
    lock_state TEXT NOT NULL DEFAULT 'unlocked',
    exec_priority TEXT NOT NULL DEFAULT 'normal',
    reentrancy TEXT NOT NULL DEFAULT 'non_reentrant',
    exec_system TEXT NOT NULL DEFAULT 'same_as_caller',
    exec_run_when_opened INTEGER NOT NULL DEFAULT 0,
    exec_show_fp_when_loaded INTEGER NOT NULL DEFAULT 0,
    exec_show_fp_when_called INTEGER NOT NULL DEFAULT 0,
    exec_close_fp_after_call INTEGER NOT NULL DEFAULT 0,
    exec_auto_preallocate_arrays INTEGER NOT NULL DEFAULT 0,
    exec_inline INTEGER NOT NULL DEFAULT 0,
    exec_inlinable INTEGER NOT NULL DEFAULT 0,
    exec_auto_error_handling INTEGER NOT NULL DEFAULT 0,
    exec_allow_debugging INTEGER NOT NULL DEFAULT 0,
    exec_always_calls_parent INTEGER NOT NULL DEFAULT 0,
    exec_print_after_exec INTEGER NOT NULL DEFAULT 0,
    window_title TEXT,
    window_show_title_bar INTEGER NOT NULL DEFAULT 0,
    window_show_menu_bar INTEGER NOT NULL DEFAULT 0,
    window_show_toolbar INTEGER NOT NULL DEFAULT 0,
    window_show_scrollbar INTEGER,
    window_auto_center INTEGER NOT NULL DEFAULT 0,
    window_size_to_screen INTEGER NOT NULL DEFAULT 0,
    window_no_runtime_popup_menu INTEGER NOT NULL DEFAULT 0,
    window_scale_with_window INTEGER NOT NULL DEFAULT 0,
    window_mark_return_button INTEGER NOT NULL DEFAULT 0,
    window_auto_handle_menus INTEGER NOT NULL DEFAULT 0,
    window_can_close INTEGER NOT NULL DEFAULT 0,
    window_can_resize INTEGER NOT NULL DEFAULT 0,
    window_can_minimize INTEGER NOT NULL DEFAULT 0,
    window_transparent INTEGER NOT NULL DEFAULT 0,
    toolbar_hide_run_button INTEGER NOT NULL DEFAULT 0,
    toolbar_hide_abort_button INTEGER NOT NULL DEFAULT 0,
    toolbar_hide_free_run_button INTEGER NOT NULL DEFAULT 0,
    instance_is_system_vi INTEGER NOT NULL DEFAULT 0,
    instance_show_poly_selector INTEGER NOT NULL DEFAULT 0,
    instance_hide_instance_caption INTEGER NOT NULL DEFAULT 0,
    instance_draw_instance_icon INTEGER NOT NULL DEFAULT 0,
    instance_remote_panel INTEGER NOT NULL DEFAULT 0,
    kind_typedef_status TEXT NOT NULL DEFAULT 'not_a_typedef',
    kind_dynamic_dispatch INTEGER NOT NULL DEFAULT 0,
    kind_source_only INTEGER NOT NULL DEFAULT 0,
    kind_has_no_block_diagram INTEGER NOT NULL DEFAULT 0,
    kind_is_instance_vi INTEGER NOT NULL DEFAULT 0,
    health_bad_node INTEGER NOT NULL DEFAULT 0,
    health_bad_subvi INTEGER NOT NULL DEFAULT 0,
    health_bad_subvi_link INTEGER NOT NULL DEFAULT 0,
    health_bad_compile INTEGER NOT NULL DEFAULT 0,
    health_broken_poly INTEGER NOT NULL DEFAULT 0,
    health_is_broken INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_vis_name ON vis(name);
CREATE INDEX IF NOT EXISTS idx_vis_qualified_name ON vis(qualified_name);

CREATE TABLE IF NOT EXISTS terminals (
    vi_path TEXT NOT NULL,
    ord INTEGER NOT NULL,
    name TEXT,
    direction TEXT NOT NULL,
    is_indicator INTEGER NOT NULL,
    is_public INTEGER NOT NULL,
    control_type TEXT,
    field_names TEXT NOT NULL DEFAULT '[]',
    fp_dco_uid TEXT,
    type_descriptor TEXT NOT NULL DEFAULT '',
    type_kind TEXT,
    enum_values TEXT NOT NULL DEFAULT '[]',
    type_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_terminals_vi ON terminals(vi_path);
CREATE INDEX IF NOT EXISTS idx_terminals_name ON terminals(name);
CREATE INDEX IF NOT EXISTS idx_terminals_direction ON terminals(direction);

CREATE TABLE IF NOT EXISTS constants (
    vi_path TEXT NOT NULL,
    ord INTEGER NOT NULL,
    value TEXT NOT NULL,
    label TEXT,
    type_descriptor TEXT NOT NULL DEFAULT '',
    type_kind TEXT,
    wired_to TEXT NOT NULL,
    type_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_constants_vi ON constants(vi_path);
CREATE INDEX IF NOT EXISTS idx_constants_wired ON constants(wired_to);

CREATE TABLE IF NOT EXISTS nodes (
    vi_path TEXT NOT NULL,
    ord INTEGER NOT NULL,
    uid TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT,
    prim_id INTEGER,
    qualified_name TEXT,
    callee_key TEXT,
    callee_path TEXT,
    object_name TEXT,
    method_name TEXT,
    network_path TEXT,
    library_unreadable TEXT,
    parent_uid TEXT,
    frame TEXT,
    variable_access TEXT,
    variable_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_nodes_vi ON nodes(vi_path);
CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
CREATE INDEX IF NOT EXISTS idx_nodes_prim_id ON nodes(prim_id);
CREATE INDEX IF NOT EXISTS idx_nodes_qualified_name ON nodes(qualified_name);
CREATE INDEX IF NOT EXISTS idx_nodes_callee_path ON nodes(callee_path);
CREATE INDEX IF NOT EXISTS idx_nodes_parent_uid ON nodes(parent_uid);

CREATE TABLE IF NOT EXISTS event_sources (
    vi_path TEXT NOT NULL,
    structure_uid TEXT NOT NULL,
    seq INTEGER NOT NULL,
    frame TEXT NOT NULL,
    event TEXT NOT NULL,
    type_code INTEGER,
    event_type TEXT,
    source_terminal_id TEXT,
    source_object_uid TEXT,
    dynamic_index INTEGER,
    dynamic_name TEXT
);
CREATE INDEX IF NOT EXISTS idx_event_sources_vi ON event_sources(vi_path);

-- The closure of types each VI uses: its terminals' and constants' types and
-- every type nested inside them.
CREATE TABLE IF NOT EXISTS vi_types (
    vi_path TEXT NOT NULL,
    type_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_vi_types_vi ON vi_types(vi_path);
CREATE INDEX IF NOT EXISTS idx_vi_types_type ON vi_types(type_id);

CREATE TABLE IF NOT EXISTS typedef_uses (
    vi_path TEXT NOT NULL,
    typedef_path TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_typedef_uses_vi ON typedef_uses(vi_path);
CREATE INDEX IF NOT EXISTS idx_typedef_uses_typedef ON typedef_uses(typedef_path);

-- Every typedef-kind dependency of a VI (stubs included), with the control's
-- type_id as this VI last saw it -- NOT a query surface; sync_index compares it
-- against the control's CURRENT type_id to force-rebuild a VI whose control
-- changed although the VI's own file did not.
CREATE TABLE IF NOT EXISTS vi_typedef_versions (
    vi_path TEXT NOT NULL,
    typedef_path TEXT NOT NULL,
    type_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_vi_typedef_versions_vi ON vi_typedef_versions(vi_path);

CREATE TABLE IF NOT EXISTS type_uses (
    vi_path TEXT NOT NULL,
    type_key TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_type_uses_vi ON type_uses(vi_path);
CREATE INDEX IF NOT EXISTS idx_type_uses_key ON type_uses(type_key);

CREATE TABLE IF NOT EXISTS class_facts (
    vi_path TEXT PRIMARY KEY,
    owning_class TEXT NOT NULL,
    parent TEXT,
    scope TEXT,
    is_accessor INTEGER NOT NULL DEFAULT 0,
    accessor_field TEXT,
    accessor_path TEXT,
    private_data TEXT NOT NULL DEFAULT '[]',
    is_static INTEGER NOT NULL DEFAULT 0,
    must_override INTEGER NOT NULL DEFAULT 0,
    must_call_parent INTEGER NOT NULL DEFAULT 0,
    class_version TEXT,
    ancestors TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS lvproj_members (
    lvproj_path TEXT NOT NULL,
    lvproj_name TEXT NOT NULL,
    member_name TEXT NOT NULL,
    member_url TEXT NOT NULL,
    resolved_path TEXT,
    member_type TEXT NOT NULL,
    is_in_repo INTEGER NOT NULL,
    target TEXT NOT NULL,
    is_dependency INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lvproj_members_proj
    ON lvproj_members(lvproj_path);
CREATE INDEX IF NOT EXISTS idx_lvproj_members_resolved
    ON lvproj_members(resolved_path);

CREATE TABLE IF NOT EXISTS meta (
    vi_path TEXT PRIMARY KEY,
    content_sha TEXT NOT NULL,
    facts_digest TEXT NOT NULL DEFAULT '',
    libraries TEXT,
    catalog_stamp TEXT NOT NULL DEFAULT ''
);
""" + TYPES_SCHEMA + TYPEDEFS_SCHEMA

_CHILD_TABLES = (
    "terminals",
    "constants",
    "nodes",
    "event_sources",
    "type_uses",
    "vi_types",
    "typedef_uses",
    "vi_typedef_versions",
)

# Every table that holds DERIVED facts — a pure cache of what lvkit's parser
# produces from the VIs. Dropped wholesale when the facts fingerprint changes
# (``_ensure_facts_version``). ``index_meta`` (the fingerprint itself) is NOT
# here — it survives the wipe so the new fingerprint can be stamped onto it.
_ALL_TABLES = (
    "vis",
    "terminals",
    "constants",
    "nodes",
    "event_sources",
    "type_uses",
    "types",
    "type_fields",
    "type_items",
    "vi_types",
    "typedef_uses",
    "vi_typedef_versions",
    "typedefs",
    "typedef_fields",
    "typedef_refs",
    "typedef_types",
    "class_facts",
    "lvproj_members",
    "meta",
)

# VIProperties + VIHealth flattened columns on ``vis``: (column_name,
# is_bool). ``column_name`` is always identical to the matching ``VIFacts``
# attribute name (see index/model.py) so save()/load() round-trip all 50
# columns from this single ordered list instead of hand-aligning that many
# positional slots across the DDL/INSERT/SELECT. The first 5 of the last 11
# (``kind_*``) are VIProperties.kind's (a sub-struct, like exec_*/window_*/
# …); the final 6 (``health_*``) are VIHealth's -- a facet SIBLING to
# VIProperties, flattened into the same wide ``vis`` row for
# one-query-per-VI convenience.
_FLAT_PROPERTY_COLUMNS: tuple[tuple[str, bool], ...] = (
    ("lv_version", False),
    ("vi_type", False),
    ("lock_state", False),
    ("exec_priority", False),
    ("reentrancy", False),
    ("exec_system", False),
    ("exec_run_when_opened", True),
    ("exec_show_fp_when_loaded", True),
    ("exec_show_fp_when_called", True),
    ("exec_close_fp_after_call", True),
    ("exec_auto_preallocate_arrays", True),
    ("exec_inline", True),
    ("exec_inlinable", True),
    ("exec_auto_error_handling", True),
    ("exec_allow_debugging", True),
    ("exec_always_calls_parent", True),
    ("exec_print_after_exec", True),
    ("window_title", False),
    ("window_show_title_bar", True),
    ("window_show_menu_bar", True),
    ("window_show_toolbar", True),
    ("window_show_scrollbar", False),
    ("window_auto_center", True),
    ("window_size_to_screen", True),
    ("window_no_runtime_popup_menu", True),
    ("window_scale_with_window", True),
    ("window_mark_return_button", True),
    ("window_auto_handle_menus", True),
    ("window_can_close", True),
    ("window_can_resize", True),
    ("window_can_minimize", True),
    ("window_transparent", True),
    ("toolbar_hide_run_button", True),
    ("toolbar_hide_abort_button", True),
    ("toolbar_hide_free_run_button", True),
    ("instance_is_system_vi", True),
    ("instance_show_poly_selector", True),
    ("instance_hide_instance_caption", True),
    ("instance_draw_instance_icon", True),
    ("instance_remote_panel", True),
    ("kind_typedef_status", False),
    ("kind_dynamic_dispatch", True),
    ("kind_source_only", True),
    ("kind_has_no_block_diagram", True),
    ("kind_is_instance_vi", True),
    ("health_bad_node", True),
    ("health_bad_subvi", True),
    ("health_bad_subvi_link", True),
    ("health_bad_compile", True),
    ("health_broken_poly", True),
    ("health_is_broken", True),
)


# The source fingerprint that invalidates the index is ``cache_paths``'s (the
# light, dependency-free module), so EVERY cache — this SQLite index and the
# render/diff output cache — shares the exact SAME invalidation. See
# ``cache_paths.source_fingerprint`` / ``_FINGERPRINT_SKIP_DIRS``.
_FINGERPRINT_SKIP_DIRS = cache_paths._FINGERPRINT_SKIP_DIRS
_facts_fingerprint = cache_paths.source_fingerprint


def _db_file(project_root: Path) -> Path:
    """Where ``project_root``'s index DB lives; nothing is created."""
    slug = cache_paths._slug(project_root.resolve())
    return (
        cache_paths.global_cache_root()
        / "projects"
        / slug
        / "index"
        / cache_paths.kind_fingerprint("index")
        / "index.db"
    )


def db_path(project_root: Path) -> Path:
    """The SQLite file for ``project_root``'s index (parent dir created).

    Path-partitioned by the source fingerprint (``kind_fingerprint("index")`` —
    the same ``<fp>`` level every other cache kind uses) so two incompatible lvkit
    builds keep SEPARATE index dbs and never drop/rebuild each other's tables. The
    stored-fingerprint self-invalidation in ``_ensure_facts_version`` is now a
    backstop (a matching path already implies a matching fingerprint), kept
    because its guard test and any pre-<fp> db still rely on it.
    """
    path = _db_file(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


# How long a write waits for another process's write to the same index before it
# fails. Several lvkit processes (agents, editor windows) can index one project at
# once, and a save of a large project can hold the database for seconds on a busy
# machine; SQLite's 5 s default made the second writer fail with "database is
# locked".
_LOCK_WAIT_S = 60.0


def _connect(project_root: Path) -> sqlite3.Connection:
    path = db_path(project_root)
    conn = sqlite3.connect(path, timeout=_LOCK_WAIT_S)
    conn.execute("PRAGMA journal_mode=WAL")
    _ensure_facts_version(conn)
    conn.executescript(_SCHEMA)
    # Bump the slice's mtime so the access-TTL sweep keeps an index in active use
    # warm and only retires the ones for builds the user has upgraded away from.
    cache_paths.touch_if_stale(path)
    return conn


def _ensure_facts_version(conn: sqlite3.Connection) -> None:
    """Invalidate the whole index when lvkit's facts-producing code changed.

    Runs at the single point every caller funnels through (``_connect``), before
    the schema is (re)created. Compares the fingerprint stored in this DB against
    the running code's :func:`_facts_fingerprint`. On a match, nothing to do. On
    a mismatch — or a DB that carries no fingerprint (written by an older lvkit) —
    every derived-facts table is
    dropped so the next build is a full, cold rebuild from the VIs. This is what
    makes a parser change (identical VI bytes) actually re-derive facts instead
    of silently reusing the stale ones; NO migrate-in-place, because a derived
    cache with defaulted columns that never recompute IS the staleness bug.

    Deliberately additive-safe: intentionally drops and lets the caller rebuild
    rather than trying to preserve rows — the rows are all rederivable from VIs.
    """
    conn.execute(
        "CREATE TABLE IF NOT EXISTS index_meta ("
        "id INTEGER PRIMARY KEY CHECK (id = 0), fingerprint TEXT NOT NULL)"
    )
    current = _facts_fingerprint()
    row = conn.execute("SELECT fingerprint FROM index_meta WHERE id = 0").fetchone()
    if row is not None and row[0] == current:
        return
    for table in _ALL_TABLES:
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.execute(
        "INSERT INTO index_meta(id, fingerprint) VALUES (0, ?) "
        "ON CONFLICT(id) DO UPDATE SET fingerprint = excluded.fingerprint",
        (current,),
    )
    conn.commit()


@dataclass(frozen=True)
class _Prior:
    """What the index already holds for one VI path."""

    content_sha: str
    facts_digest: str
    is_stub: bool
    library: str | None
    impact_score: int
    callers_count: int
    class_fact: ClassFact | None
    typedef_paths: list[str]
    typedef_versions: list[TypedefVersionFact]
    libraries: str | None


def facts_digest(f: VIFacts) -> str:
    """A stable digest of everything ``save()`` persists for ``f``, EXCEPT the two
    scores computed across the whole call graph at merge time (``impact_score``,
    ``callers_count``). Two facts with the same digest write the same rows."""
    payload = asdict(f)
    del payload["impact_score"]
    del payload["callers_count"]
    del payload["dependencies_walked"]
    del payload["scores_computed"]
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _prior(conn: sqlite3.Connection, path: str) -> _Prior | None:
    """The stored row for ``path`` (``None`` if never saved)."""
    row = conn.execute(
        "SELECT v.content_sha, m.facts_digest, v.is_stub, v.library, "
        "v.impact_score, v.callers_count, m.libraries "
        "FROM vis v JOIN meta m ON m.vi_path = v.path WHERE v.path = ?",
        (path,),
    ).fetchone()
    if row is None:
        return None
    cf_row = conn.execute(
        "SELECT owning_class, parent, scope, is_accessor, accessor_field, "
        "private_data, is_static, must_override, must_call_parent, "
        "class_version, ancestors, accessor_path FROM class_facts "
        "WHERE vi_path = ?",
        (path,),
    ).fetchone()
    class_fact = (
        ClassFact(
            owning_class=cf_row[0],
            parent=cf_row[1],
            scope=cf_row[2],
            is_accessor=bool(cf_row[3]),
            accessor_field=cf_row[4],
            accessor_path=cf_row[11],
            private_data=json.loads(cf_row[5]),
            is_static=bool(cf_row[6]),
            must_override=bool(cf_row[7]),
            must_call_parent=bool(cf_row[8]),
            class_version=cf_row[9],
            ancestors=json.loads(cf_row[10]),
        )
        if cf_row is not None
        else None
    )
    typedef_paths = [
        r[0]
        for r in conn.execute(
            "SELECT typedef_path FROM typedef_uses WHERE vi_path = ? "
            "ORDER BY typedef_path",
            (path,),
        )
    ]
    typedef_versions = [
        TypedefVersionFact(r[0], r[1])
        for r in conn.execute(
            "SELECT typedef_path, type_id FROM vi_typedef_versions "
            "WHERE vi_path = ? ORDER BY typedef_path",
            (path,),
        )
    ]
    return _Prior(
        content_sha=row[0],
        facts_digest=row[1],
        is_stub=bool(row[2]),
        library=row[3],
        impact_score=row[4],
        callers_count=row[5],
        class_fact=class_fact,
        typedef_paths=typedef_paths,
        typedef_versions=typedef_versions,
        libraries=row[6],
    )


def _coalesce_class_fact(
    prior: ClassFact | None, cfc: ClassFact | None
) -> ClassFact | None:
    """Merge an incoming ``ClassFact`` onto the stored one for the SAME VI bytes:
    an incoming NULL is ignorance from a partial load, not truth."""
    if cfc is None:
        # No class facts at all from this (partial) load -- preserve the entire
        # prior row wholesale.
        return prior
    if prior is None:
        return cfc
    # Coalesce the accessor facts atomically: is_accessor, accessor_field and
    # accessor_path are one fact from the owns edge, so a partial load with no
    # accessor info must not leave is_accessor=False beside a preserved
    # accessor_field (a self-contradictory row).
    if cfc.is_accessor or cfc.accessor_field is not None:
        is_accessor = cfc.is_accessor
        accessor_field = cfc.accessor_field
        accessor_path = cfc.accessor_path
    else:
        is_accessor = prior.is_accessor
        accessor_field = prior.accessor_field
        accessor_path = prior.accessor_path
    # scope/is_static/must_override/must_call_parent all come from the SAME
    # "owns" edge lookup (get_method_access) -- gate the whole group on scope
    # (like the accessor pair above) so a partial load with no access info at
    # all doesn't clobber a previously-resolved method's flags with defaulted
    # False.
    if cfc.scope is not None:
        scope = cfc.scope
        is_static = cfc.is_static
        must_override = cfc.must_override
        must_call_parent = cfc.must_call_parent
    else:
        scope = prior.scope
        is_static = prior.is_static
        must_override = prior.must_override
        must_call_parent = prior.must_call_parent
    return ClassFact(
        owning_class=(
            cfc.owning_class if cfc.owning_class is not None else prior.owning_class
        ),
        parent=cfc.parent if cfc.parent is not None else prior.parent,
        scope=scope,
        is_accessor=is_accessor,
        accessor_field=accessor_field,
        accessor_path=accessor_path,
        private_data=cfc.private_data if cfc.private_data else prior.private_data,
        is_static=is_static,
        must_override=must_override,
        must_call_parent=must_call_parent,
        class_version=(
            cfc.class_version if cfc.class_version is not None else prior.class_version
        ),
        ancestors=cfc.ancestors if cfc.ancestors else prior.ancestors,
    )


def _facts_to_write(conn: sqlite3.Connection, f: VIFacts) -> VIFacts | None:
    """The facts ``save()`` must persist for ``f`` given what ``conn`` already
    holds, or ``None`` when the stored row is already current.

    Different VI bytes (or no stored row): trust ``f`` fully. The SAME bytes: the
    stored row is the fuller of the two wherever a partial load (a single-VI
    load that never loaded the class hierarchy, the controls, or the VI itself)
    leaves a gap, so ``f`` only ADDS to it -- a fuller load upgrades a partial
    row, a partial load never downgrades a fuller one:

    * ``library`` / ``class_fact``: an incoming NULL keeps the stored value.
    * ``typedef_paths`` / ``typedef_versions`` record which controls the VI could
      read at its last save, and ``sync_index`` compares them with the controls'
      current shape to decide a rebuild, so the latest load that walked the VI's
      dependencies replaces them. A load that did not walk them
      (``dependencies_walked`` False) knows nothing about them, so the stored
      lists stay, and so does ``libraries`` (the library folders a VI's facts
      depend on come from the dependencies walked).
    * a stub never replaces a loaded VI.
    * ``impact_score`` / ``callers_count`` are whole-call-graph results: the
      stored ones stay unless ``f`` carries scores computed across the whole
      graph (``scores_computed``), which replace them and make a changed score
      count as a change.

    The result is compared by :func:`facts_digest`; equal means nothing to write.
    """
    prior = _prior(conn, f.path)
    effective = f
    if prior is not None and prior.content_sha == f.content_sha:
        if f.is_stub and not prior.is_stub:
            return None
        effective = replace(
            f,
            library=f.library if f.library is not None else prior.library,
            class_fact=_coalesce_class_fact(prior.class_fact, f.class_fact),
            typedef_paths=(
                f.typedef_paths if f.dependencies_walked else prior.typedef_paths
            ),
            typedef_versions=(
                f.typedef_versions if f.dependencies_walked else prior.typedef_versions
            ),
            libraries=f.libraries if f.dependencies_walked else prior.libraries,
            impact_score=f.impact_score if f.scores_computed else prior.impact_score,
            callers_count=(
                f.callers_count if f.scores_computed else prior.callers_count
            ),
        )
        if prior.facts_digest == facts_digest(effective) and (
            prior.impact_score,
            prior.callers_count,
        ) == (effective.impact_score, effective.callers_count):
            return None
    return effective


def _probe(project_root: Path) -> sqlite3.Connection | None:
    """A read-only, lock-free view of the project's current index DB, or ``None``
    when there is none to read. ``immutable`` opens the main file alone, so a
    probe creates no ``-wal``/``-shm`` files and writes nothing; a concurrent
    writer's uncheckpointed rows are not seen, which at worst costs one redundant
    save."""
    path = _db_file(project_root)
    if not path.exists():
        return None
    try:
        conn = sqlite3.connect(f"{path.as_uri()}?immutable=1", uri=True)
        row = conn.execute(
            "SELECT fingerprint FROM index_meta WHERE id = 0"
        ).fetchone()
    except sqlite3.Error:
        return None
    if row is None or row[0] != _facts_fingerprint():
        conn.close()
        return None
    return conn


def _probe_is_current(project_root: Path, vis: list[VIFacts]) -> bool:
    """True when every one of ``vis`` is already stored as-is: a save would
    write nothing, so it need not open the DB for writing at all."""
    conn = _probe(project_root)
    if conn is None:
        return False
    try:
        return all(_facts_to_write(conn, f) is None for f in vis)
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def save(project_root: Path, vis: Iterable[VIFacts]) -> None:
    """Upsert the given ``VIFacts`` rows into the project's index DB.

    A VI whose stored row is already current is not touched (see
    :func:`_facts_to_write`), and when none needs writing the DB is not opened
    for writing, so a repeat load of an unchanged project leaves ``index.db``
    and its WAL files exactly as they were. The terminals/constants/nodes/
    type_uses child tables are intrinsic to a single-VI load and are always
    rewritten together with their VI's row.
    """
    pending = list(vis)
    if not pending or _probe_is_current(project_root, pending):
        return
    conn = _connect(project_root)
    try:
        with conn:
            for incoming in pending:
                f = _facts_to_write(conn, incoming)
                if f is not None:
                    _write_vi(conn, f)
            drop_unused_types(conn)
    finally:
        conn.close()


def facts_in_memory(vis: Iterable[VIFacts]) -> sqlite3.Connection:
    """Build a transient index for explicit VI facts. The caller closes it."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(_SCHEMA)
        for facts in vis:
            _write_vi(conn, facts)
        conn.commit()
        return conn
    except BaseException:
        conn.close()
        raise


def _write_vi(conn: sqlite3.Connection, f: VIFacts) -> None:
    """Replace every row belonging to ``f.path`` with ``f``'s."""
    _delete_vi(conn, f.path)
    prop_cols = [c for c, _ in _FLAT_PROPERTY_COLUMNS]
    prop_values = tuple(
        int(getattr(f, c)) if is_bool else getattr(f, c)
        for c, is_bool in _FLAT_PROPERTY_COLUMNS
    )
    base_cols = (
        "path",
        "name",
        "qualified_name",
        "library",
        "is_stub",
        "content_sha",
        "impact_score",
        "callers_count",
    )
    conn.execute(
        f"INSERT INTO vis({', '.join(base_cols + tuple(prop_cols))}) "
        f"VALUES ({', '.join('?' * (len(base_cols) + len(prop_cols)))})",
        (
            f.path,
            f.name,
            f.qualified_name,
            f.library,
            int(f.is_stub),
            f.content_sha,
            f.impact_score,
            f.callers_count,
            *prop_values,
        ),
    )
    conn.executemany(
        "INSERT INTO terminals(vi_path, ord, name, direction, "
        "is_indicator, is_public, control_type, "
        "field_names, fp_dco_uid, type_descriptor, type_kind, "
        "enum_values, type_id) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                f.path,
                i,
                t.name,
                t.direction,
                int(t.is_indicator),
                int(t.is_public),
                t.control_type,
                json.dumps(t.field_names),
                t.fp_dco_uid,
                t.type_descriptor,
                t.type_kind.value if t.type_kind else None,
                json.dumps(t.enum_values),
                t.type_id,
            )
            for i, t in enumerate(f.terminals)
        ],
    )
    conn.executemany(
        "INSERT INTO constants(vi_path, ord, value, label, "
        "type_descriptor, type_kind, wired_to, type_id) "
        "VALUES (?,?,?,?,?,?,?,?)",
        [
            (
                f.path,
                i,
                c.value,
                c.label,
                c.type_descriptor,
                c.type_kind.value if c.type_kind else None,
                c.wired_to.value,
                c.type_id,
            )
            for i, c in enumerate(f.constants)
        ],
    )
    conn.executemany(
        "INSERT INTO nodes(vi_path, ord, uid, kind, name, prim_id, "
        "qualified_name, callee_key, callee_path, object_name, method_name, "
        "network_path, library_unreadable, parent_uid, frame, variable_access, "
        "variable_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                f.path,
                i,
                n.uid,
                n.kind.value,
                n.name,
                n.prim_id,
                n.qualified_name,
                n.callee_key,
                n.callee_path,
                n.object_name,
                n.method_name,
                n.network_path,
                n.library_unreadable,
                n.parent_uid,
                n.frame,
                n.variable_access,
                n.variable_id,
            )
            for i, n in enumerate(f.nodes)
        ],
    )
    conn.executemany(
        "INSERT INTO event_sources(vi_path, structure_uid, seq, frame, event, "
        "type_code, event_type, source_terminal_id, source_object_uid, "
        "dynamic_index, dynamic_name) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                f.path,
                n.uid,
                seq,
                e.frame,
                e.event,
                e.type_code,
                e.event_type,
                e.source_terminal_id,
                e.source_object_uid,
                e.dynamic_index,
                e.dynamic_name,
            )
            for n in f.nodes
            for seq, e in enumerate(n.event_sources)
        ],
    )
    conn.executemany(
        "INSERT INTO type_uses(vi_path, type_key) VALUES (?,?)",
        [(f.path, type_key) for type_key in f.type_uses],
    )
    record_types(conn, f.types)
    vi_type_ids = sorted(set(f.type_ids))
    require_types(conn, f.path, vi_type_ids)
    conn.executemany(
        "INSERT INTO vi_types(vi_path, type_id) VALUES (?,?)",
        [(f.path, type_id) for type_id in vi_type_ids],
    )
    conn.executemany(
        "INSERT INTO typedef_uses(vi_path, typedef_path) VALUES (?,?)",
        [(f.path, p) for p in sorted(set(f.typedef_paths))],
    )
    conn.executemany(
        "INSERT INTO vi_typedef_versions(vi_path, typedef_path, type_id) "
        "VALUES (?,?,?)",
        [(f.path, v.typedef_path, v.type_id) for v in f.typedef_versions],
    )
    if f.class_fact is not None:
        cf = f.class_fact
        conn.execute(
            "INSERT INTO class_facts(vi_path, owning_class, parent, "
            "scope, is_accessor, accessor_field, accessor_path, private_data, "
            "is_static, must_override, must_call_parent, "
            "class_version, ancestors) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f.path,
                cf.owning_class,
                cf.parent,
                cf.scope,
                int(cf.is_accessor),
                cf.accessor_field,
                cf.accessor_path,
                json.dumps(cf.private_data),
                int(cf.is_static),
                int(cf.must_override),
                int(cf.must_call_parent),
                cf.class_version,
                json.dumps(cf.ancestors),
            ),
        )
    conn.execute(
        "INSERT INTO meta(vi_path, content_sha, facts_digest, libraries, "
        "catalog_stamp) VALUES (?,?,?,?,?)",
        (f.path, f.content_sha, facts_digest(f), f.libraries, f.catalog_stamp),
    )


def delete(project_root: Path, paths: Iterable[str]) -> None:
    """Delete every row belonging to each given VI path from the index DB.

    Used by an incremental refresh to drop VIs whose ``.vi`` file is gone.
    """
    conn = _connect(project_root)
    try:
        with conn:
            for path in paths:
                _delete_vi(conn, path)
            drop_unused_types(conn)
    finally:
        conn.close()


def load_typedef_type_ids(project_root: Path) -> dict[str, str | None]:
    """``{path: type_id}`` of every indexed ``.ctl`` control's OWN type (``{}``
    when none were indexed) -- what a VI's recorded :class:`TypedefVersionFact`
    is compared against to detect a control it reads has changed."""
    conn = _connect(project_root)
    try:
        return dict(conn.execute("SELECT path, type_id FROM typedefs"))
    finally:
        conn.close()


def load_typedef_dependents(project_root: Path) -> dict[str, set[str]]:
    """``{control path: paths of the controls that USE it}`` -- see
    :func:`store_typedefs.read_typedef_dependents`."""
    conn = _connect(project_root)
    try:
        return read_typedef_dependents(conn)
    finally:
        conn.close()


def load_typedef_shas(project_root: Path) -> dict[str, str]:
    """``{path: content_sha}`` of every indexed ``.ctl`` control (``{}`` when none
    were indexed)."""
    conn = _connect(project_root)
    try:
        return read_typedef_shas(conn)
    finally:
        conn.close()


def load_typedef_libraries(project_root: Path) -> dict[str, str | None]:
    """``{path: library folders its facts depend on, or None}`` of every indexed
    ``.ctl`` control."""
    conn = _connect(project_root)
    try:
        return read_typedef_libraries(conn)
    finally:
        conn.close()


def apply_typedefs(
    project_root: Path, changed: Iterable[TypedefFacts], deleted: Iterable[str]
) -> None:
    """Replace the ``changed`` controls' rows and drop the ``deleted`` ones, in one
    transaction with one collection of the types nothing uses any more."""
    conn = _connect(project_root)
    try:
        with conn:
            for path in deleted:
                delete_typedef(conn, path)
            write_typedefs(conn, changed)
            drop_unused_types(conn)
    finally:
        conn.close()


def save_lvproj_members(
    project_root: Path,
    members: Iterable[LVProjMemberFact],
) -> None:
    """Replace the project's ``.lvproj`` membership rows wholesale.

    Membership is a **project-level** fact derived purely from the repo's
    ``.lvproj`` XML (no VI content, no ``content_sha``) — cheap to recompute in
    full — so unlike the per-VI ``save()`` this just clears the table and
    reinserts, keeping it consistent with the current set of ``.lvproj`` files
    (added/removed projects, moved members) on every build/refresh.
    """
    conn = _connect(project_root)
    try:
        with conn:
            conn.execute("DELETE FROM lvproj_members")
            conn.executemany(
                "INSERT INTO lvproj_members(lvproj_path, lvproj_name, "
                "member_name, member_url, resolved_path, member_type, "
                "is_in_repo, target, is_dependency) VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (
                        m.lvproj_path,
                        m.lvproj_name,
                        m.member_name,
                        m.member_url,
                        m.resolved_path,
                        m.member_type,
                        int(m.is_in_repo),
                        m.target,
                        int(m.is_dependency),
                    )
                    for m in members
                ],
            )
    finally:
        conn.close()


def load_lvproj_members(project_root: Path) -> list[LVProjMemberFact]:
    """Load every ``.lvproj`` membership row for ``project_root`` (``[]`` if
    unindexed)."""
    conn = _connect(project_root)
    try:
        rows = conn.execute(
            "SELECT lvproj_path, lvproj_name, member_name, member_url, "
            "resolved_path, member_type, is_in_repo, target, is_dependency "
            "FROM lvproj_members"
        ).fetchall()
        return [
            LVProjMemberFact(
                lvproj_path=r[0],
                lvproj_name=r[1],
                member_name=r[2],
                member_url=r[3],
                resolved_path=r[4],
                member_type=r[5],
                is_in_repo=bool(r[6]),
                target=r[7],
                is_dependency=bool(r[8]),
            )
            for r in rows
        ]
    finally:
        conn.close()


def _delete_vi(conn: sqlite3.Connection, path: str) -> None:
    conn.execute("DELETE FROM vis WHERE path = ?", (path,))
    for table in _CHILD_TABLES:
        conn.execute(f"DELETE FROM {table} WHERE vi_path = ?", (path,))
    conn.execute("DELETE FROM class_facts WHERE vi_path = ?", (path,))
    conn.execute("DELETE FROM meta WHERE vi_path = ?", (path,))


def load(project_root: Path) -> list[VIFacts]:
    """Load every ``VIFacts`` row for ``project_root`` from its index DB.

    Returns ``[]`` if the project has never been indexed (no DB / empty
    ``vis`` table) rather than raising.
    """
    conn = _connect(project_root)
    try:
        prop_cols = [c for c, _ in _FLAT_PROPERTY_COLUMNS]
        vi_rows = conn.execute(
            "SELECT path, name, qualified_name, library, is_stub, "
            "content_sha, impact_score, callers_count, "
            f"{', '.join(prop_cols)} FROM vis"
        ).fetchall()

        terminals_by_vi: dict[str, list[TerminalFact]] = {}
        for row in conn.execute(
            "SELECT vi_path, name, direction, is_indicator, is_public, "
            "control_type, field_names, "
            "fp_dco_uid, type_descriptor, type_kind, enum_values, type_id "
            "FROM terminals ORDER BY vi_path, ord"
        ):
            (
                vi_path,
                name,
                direction,
                is_indicator,
                is_public,
                control_type,
                field_names_json,
                fp_dco_uid,
                type_descriptor,
                type_kind,
                enum_values_json,
                terminal_type_id,
            ) = row
            terminals_by_vi.setdefault(vi_path, []).append(
                TerminalFact(
                    name=name,
                    direction=direction,
                    is_indicator=bool(is_indicator),
                    is_public=bool(is_public),
                    control_type=control_type,
                    field_names=json.loads(field_names_json),
                    fp_dco_uid=fp_dco_uid,
                    type_descriptor=type_descriptor,
                    type_kind=LVTypeKind(type_kind) if type_kind else None,
                    enum_values=json.loads(enum_values_json),
                    type_id=terminal_type_id,
                )
            )

        constants_by_vi: dict[str, list[ConstantFact]] = {}
        for (
            vi_path,
            value,
            label,
            type_descriptor,
            type_kind,
            wired_to,
            constant_type_id,
        ) in conn.execute(
            "SELECT vi_path, value, label, type_descriptor, type_kind, wired_to, "
            "type_id FROM constants ORDER BY vi_path, ord"
        ):
            constants_by_vi.setdefault(vi_path, []).append(
                ConstantFact(
                    value=value,
                    label=label,
                    type_descriptor=type_descriptor,
                    type_kind=LVTypeKind(type_kind) if type_kind else None,
                    wired_to=WiredTo(wired_to),
                    type_id=constant_type_id,
                )
            )

        events_by_structure: dict[tuple[str, str], list[EventSourceFact]] = {}
        for (
            vi_path,
            structure_uid,
            frame,
            event,
            type_code,
            event_type,
            source_terminal_id,
            source_object_uid,
            dynamic_index,
            dynamic_name,
        ) in conn.execute(
            "SELECT vi_path, structure_uid, frame, event, type_code, event_type, "
            "source_terminal_id, source_object_uid, dynamic_index, dynamic_name "
            "FROM event_sources ORDER BY vi_path, structure_uid, seq"
        ):
            events_by_structure.setdefault((vi_path, structure_uid), []).append(
                EventSourceFact(
                    frame=frame,
                    event=event,
                    type_code=type_code,
                    event_type=event_type,
                    source_terminal_id=source_terminal_id,
                    source_object_uid=source_object_uid,
                    dynamic_index=dynamic_index,
                    dynamic_name=dynamic_name,
                )
            )

        nodes_by_vi: dict[str, list[NodeFact]] = {}
        for row in conn.execute(
            "SELECT vi_path, uid, kind, name, prim_id, qualified_name, "
            "callee_key, callee_path, object_name, method_name, network_path, "
            "library_unreadable, parent_uid, frame, variable_access, variable_id "
            "FROM nodes ORDER BY vi_path, ord"
        ):
            (
                vi_path,
                uid,
                kind,
                name,
                prim_id,
                qualified_name,
                callee_key,
                callee_path,
                object_name,
                method_name,
                network_path,
                library_unreadable,
                parent_uid,
                frame,
                variable_access,
                variable_id,
            ) = row
            nodes_by_vi.setdefault(vi_path, []).append(
                NodeFact(
                    uid=uid,
                    kind=NodeKind(kind),
                    name=name,
                    prim_id=prim_id,
                    qualified_name=qualified_name,
                    callee_key=callee_key,
                    callee_path=callee_path,
                    object_name=object_name,
                    method_name=method_name,
                    network_path=network_path,
                    library_unreadable=library_unreadable,
                    parent_uid=parent_uid,
                    frame=frame,
                    variable_access=(
                        VariableAccess(variable_access)
                        if variable_access is not None
                        else None
                    ),
                    variable_id=variable_id,
                    event_sources=events_by_structure.get((vi_path, uid), []),
                )
            )

        type_uses_by_vi: dict[str, list[str]] = {}
        for vi_path, type_key in conn.execute(
            "SELECT vi_path, type_key FROM type_uses ORDER BY vi_path"
        ):
            type_uses_by_vi.setdefault(vi_path, []).append(type_key)

        type_ids_by_owner: dict[str, list[str]] = {}
        for vi_path, type_id in conn.execute(
            "SELECT vi_path, type_id FROM vi_types ORDER BY vi_path, type_id"
        ):
            type_ids_by_owner.setdefault(vi_path, []).append(type_id)

        typedef_paths_by_vi: dict[str, list[str]] = {}
        for vi_path, typedef_path in conn.execute(
            "SELECT vi_path, typedef_path FROM typedef_uses "
            "ORDER BY vi_path, typedef_path"
        ):
            typedef_paths_by_vi.setdefault(vi_path, []).append(typedef_path)

        typedef_versions_by_vi: dict[str, list[TypedefVersionFact]] = {}
        for vi_path, typedef_path, type_id in conn.execute(
            "SELECT vi_path, typedef_path, type_id FROM vi_typedef_versions "
            "ORDER BY vi_path, typedef_path"
        ):
            typedef_versions_by_vi.setdefault(vi_path, []).append(
                TypedefVersionFact(typedef_path, type_id)
            )

        class_fact_by_vi: dict[str, ClassFact] = {}
        for row in conn.execute(
            "SELECT vi_path, owning_class, parent, scope, is_accessor, "
            "accessor_field, accessor_path, private_data, is_static, "
            "must_override, must_call_parent, class_version, ancestors "
            "FROM class_facts"
        ):
            (
                vi_path,
                owning_class,
                parent,
                scope,
                is_accessor,
                accessor_field,
                accessor_path,
                private_data,
                is_static,
                must_override,
                must_call_parent,
                class_version,
                ancestors,
            ) = row
            class_fact_by_vi[vi_path] = ClassFact(
                owning_class=owning_class,
                parent=parent,
                scope=scope,
                is_accessor=bool(is_accessor),
                accessor_field=accessor_field,
                accessor_path=accessor_path,
                private_data=json.loads(private_data),
                is_static=bool(is_static),
                must_override=bool(must_override),
                must_call_parent=bool(must_call_parent),
                class_version=class_version,
                ancestors=json.loads(ancestors),
            )

        libraries_by_vi: dict[str, str | None] = dict(
            conn.execute("SELECT vi_path, libraries FROM meta")
        )
        catalog_stamps = dict(
            conn.execute("SELECT vi_path, catalog_stamp FROM meta").fetchall()
        )

        results: list[VIFacts] = []
        for row in vi_rows:
            base = row[:8]
            (
                path,
                name,
                qualified_name,
                library,
                is_stub,
                content_sha,
                impact_score,
                callers_count,
            ) = base
            prop_kwargs = cast(
                "dict[str, Any]",
                {
                    col: (bool(value) if is_bool else value)
                    for (col, is_bool), value in zip(
                        _FLAT_PROPERTY_COLUMNS, row[8:], strict=True
                    )
                },
            )
            results.append(
                VIFacts(
                    path=path,
                    name=name,
                    qualified_name=qualified_name,
                    library=library,
                    is_stub=bool(is_stub),
                    content_sha=content_sha,
                    catalog_stamp=catalog_stamps.get(path, ""),
                    terminals=terminals_by_vi.get(path, []),
                    constants=constants_by_vi.get(path, []),
                    nodes=nodes_by_vi.get(path, []),
                    type_uses=type_uses_by_vi.get(path, []),
                    type_ids=type_ids_by_owner.get(path, []),
                    typedef_paths=typedef_paths_by_vi.get(path, []),
                    typedef_versions=typedef_versions_by_vi.get(path, []),
                    class_fact=class_fact_by_vi.get(path),
                    libraries=libraries_by_vi.get(path),
                    impact_score=impact_score,
                    callers_count=callers_count,
                    **prop_kwargs,
                )
            )
        return results
    finally:
        conn.close()
