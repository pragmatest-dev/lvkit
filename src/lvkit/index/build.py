"""Build ``list[VIFacts]`` for a repo, keyed by file path.

The in-memory graph (``InMemoryVIGraph``) is keyed by VI file path, so every
VI file is its own entry. This module builds the index in four steps:

1. Load the whole repo once at ``LoadMode.MINIMAL``: every VI it produces
   comes out with full facts + the ``_dep_graph`` call/ownership edges.
2. Project each loaded VI to ``VIFacts``, keyed by its resolved source path.
3. Any ``.vi`` file under the repo that the whole-repo load did not produce is
   loaded and projected on its own, one fresh ``InMemoryVIGraph`` each, and
   counted as ``loaded_alone``; no file is dropped.
4. Merge: invert ``calls`` into a networkx call graph to compute
   ``impact_score`` (transitive dependent count) per VI.
"""

from __future__ import annotations

import logging
import sqlite3
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import networkx as nx

from .. import cache_paths
from ..build_options import BuildOptions
from ..catalog_keys import catalog_keys
from ..catalog_stamp import catalog_stamp, catalog_stamp_fresh
from ..graph import InMemoryVIGraph, LoadMode
from ..graph.models import (
    AnyGraphNode,
    CaseStructureNode,
    Constant,
    ConstantNode,
    DisableStructureNode,
    EventStructureNode,
    GlobalVariableNode,
    InPlaceNode,
    LocalVariableNode,
    LoopNode,
    SequenceNode,
    SharedVariableNode,
    VINode,
)
from ..graph.models import FormulaNode as GraphFormulaNode
from ..graph.models import PrimitiveNode as GraphPrimitiveNode
from ..graph.node_kinds import NodeType
from ..graph.operations import frame_key, shown_frame_value, structure_frames
from ..models import FPTerminal, LoopKind
from ..parser.constants import NODE_CLASS_CTL_REF_CONST
from ..parser.node_types import get_display_name
from ..parser.nodes.event import event_type_name
from ..run_report import (
    CacheWriteError,
    ProblemStage,
    RunProblems,
    home_relative,
    problem_for_exception,
)
from ..structure import get_project_members, parse_lvproj
from .folder_dependence import folder_sensitive
from .model import (
    ClassFact,
    ConstantFact,
    EventSourceFact,
    LVProjMemberFact,
    NodeFact,
    NodeKind,
    TerminalFact,
    TypedefVersionFact,
    VariableAccess,
    VIFacts,
    WiredTo,
)
from .query import build_call_graph, resolve_node_callee_paths
from .store import db_path as store_db_path
from .store import delete as store_delete
from .store import load as store_load
from .store import load_typedef_type_ids
from .store import save as store_save
from .store import save_lvproj_members as store_save_lvproj_members
from .typedefs import TypedefSyncResult, sync_typedefs, warm_typedefs
from .types import TypeCatalog

logger = logging.getLogger(__name__)


@dataclass
class BuildResult:
    """Result of a full index build: the facts + how many VIs were loaded alone.

    ``lvproj_members`` is the repo's ``.lvproj`` membership relation (project-
    level, many-to-many) — see :func:`build_lvproj_membership`. Persisted
    separately from ``facts`` (``store.save_lvproj_members``), since it's a
    property of the ``.lvproj`` files, not of any one VI's bytes.
    """

    facts: list[VIFacts]
    loaded_alone: int
    lvproj_members: list[LVProjMemberFact]


def build_index(
    project_root: Path,
    vi_paths: list[Path],
    run: RunProblems | None = None,
    build: BuildOptions | None = None,
) -> BuildResult:
    """Build path-keyed ``VIFacts`` for every ``.vi`` in ``vi_paths``, resolving
    dependency paths against the library folders of ``build`` (none when None).

    Both the whole-repo load and each individual single-VI load resolve every
    dependency by the path its caller records, so they resolve identically.

    .. important::
       On a directory of 50+ VIs this pre-parses across a ``spawn`` process
       pool (``graph.parallel_parse``). Python's ``spawn`` re-imports the
       calling program's ``__main__`` module in each worker, so a **script**
       that calls this at module level MUST guard the call::

           if __name__ == "__main__":
               build_index(root, vi_paths)

       Without the guard, workers re-execute the script, the pool aborts
       (``BrokenProcessPool``), and the build still completes via the serial
       fallback — but noisily and slowly. The CLI/MCP entry points already
       satisfy this; only ad-hoc API scripts need the guard.
    """
    all_paths = {p.resolve() for p in vi_paths}

    run = run or RunProblems()
    graph = run.new_graph(build=build)
    graph.load_directory(project_root, LoadMode.MINIMAL)
    _load_class_ownership(graph, project_root)
    _load_library_ownership(graph, project_root)

    facts: dict[str, VIFacts] = {}
    covered: set[Path] = set()
    for vi_name in graph.list_vis():
        src = graph.get_vi_source_path(vi_name)
        if src is None:
            continue
        resolved = src.resolve()
        # Only VIs that are actually repo files under project_root — a
        # dependency that resolved to an external vi.lib/userlib VI is not
        # part of THIS project's index.
        if resolved not in all_paths:
            continue
        covered.add(resolved)
        try:
            facts[str(resolved)] = project_vi_facts(
                graph, vi_name, resolved, project_root
            )
        except Exception as exc:
            graph.record_load_failure(resolved, exc, ProblemStage.INDEX)

    loaded_alone = 0
    unreadable = {cp for cp in all_paths if graph.problems([str(cp)])}
    for cp in sorted(all_paths - covered - unreadable):
        one = build_one_vi_recording(project_root, cp, run, build)
        if one is not None:
            facts[str(cp)] = one
            loaded_alone += 1

    resolve_node_callee_paths(facts.values())
    _recompute_impact(facts)
    return BuildResult(
        facts=list(facts.values()),
        loaded_alone=loaded_alone,
        lvproj_members=build_lvproj_membership(project_root),
    )


def build_lvproj_membership(project_root: Path) -> list[LVProjMemberFact]:
    """Build the ``.lvproj`` membership relation for every project under
    ``project_root`` — one row per (``.lvproj``, member).

    A repo holds MANY ``.lvproj`` and a VI can belong to several (or none), so
    this is a many-to-many relation, not a per-VI column. Purely a parse of the
    ``.lvproj`` XML (``structure.get_project_members`` — no VI load), so it's
    cheap to rebuild in full on every index build/refresh. Each raw member is
    resolved against disk here: ``resolved_path`` is the file it points at (or
    None — many URLs encode a layout above the checkout, e.g. installed vi.lib
    copies), and ``is_in_repo`` is True only when that file sits UNDER the
    indexed root. Unresolved members are recorded, never dropped.
    """
    root = project_root.resolve()
    rows: list[LVProjMemberFact] = []
    for lvproj_path in sorted(project_root.rglob("*.lvproj")):
        project = parse_lvproj(lvproj_path)
        for m in get_project_members(project):
            exists = m.path.exists()
            resolved = m.path.resolve() if exists else None
            is_in_repo = (
                exists and resolved is not None and resolved.is_relative_to(root)
            )
            rows.append(
                LVProjMemberFact(
                    lvproj_path=str(lvproj_path.resolve()),
                    lvproj_name=lvproj_path.stem,
                    member_name=m.name,
                    member_url=m.url,
                    resolved_path=str(resolved) if resolved is not None else None,
                    member_type=m.member_type,
                    is_in_repo=is_in_repo,
                    target=m.target,
                    is_dependency=m.is_dependency,
                )
            )
    return rows


def build_one_vi_recording(
    project_root: Path,
    vi_path: Path,
    run: RunProblems,
    build: BuildOptions | None = None,
) -> VIFacts | None:
    """``build_one_vi`` for one VI of many: a VI that cannot be read or projected
    is recorded on its node (and in ``run``) and gives None, so the others are
    still indexed."""
    cgraph = run.new_graph(tracked=False, build=build)
    try:
        return build_one_vi(project_root, vi_path, cgraph)
    except Exception as exc:
        cgraph.record_load_failure(vi_path, exc)
        return None
    finally:
        run.collect(cgraph)


def build_one_vi(
    project_root: Path, vi_path: Path, cgraph: InMemoryVIGraph | None = None
) -> VIFacts:
    """Project ONE ``.vi`` to ``VIFacts`` via a fresh single-VI graph.

    The single-VI path, shared by ``build_index`` (for VIs the whole-repo load
    did not produce) and
    ``refresh_index`` (for changed VIs): load just this VI at MINIMAL (which
    also leaf-loads its direct SubVIs), plus any ``.lvclass`` in its own
    directory so class-ownership facts resolve, then project. Every fact is
    intrinsic to the VI's own bytes (see ``model.py``), so a single-VI build
    equals what the whole-repo pass would have produced for it.
    """
    cp = vi_path.resolve()
    cgraph = cgraph or InMemoryVIGraph()
    cgraph.load_vi(cp, LoadMode.MINIMAL)
    vi_name = _vi_name_for_path(cgraph, cp)
    if vi_name is None:
        raise RuntimeError(
            f"index build: {cp} did not load into its own fresh graph "
            "(unexpected — every repo .vi should be individually loadable)"
        )
    # A class method's own directory holds its .lvclass (LabVIEW's convention);
    # scoped to this VI's directory since only ONE VI is projected here.
    for cls_path in sorted(cp.parent.glob("*.lvclass")):
        cgraph.load_lvclass(cls_path, LoadMode.NONE)
    return project_vi_facts(cgraph, vi_name, cp, project_root)


def _warming_failed(
    graph: InMemoryVIGraph,
    root: Path,
    first: Path,
    exc: Exception,
    node_type: NodeType = NodeType.VI,
) -> None:
    """Warming is best-effort, so a failure never stops the command, but it is not
    silent: it is a problem on a VI's node (``first``, the first file of the failed
    write: one problem per write, not one per VI). An index that cannot be written
    is the cache failing (``ENVIRONMENT``, stage ``cache``); anything else is an
    lvkit error."""
    if isinstance(exc, (OSError, sqlite3.Error)):
        exc = index_write_error(root, exc)
    problem = problem_for_exception(
        graph.vi_label(first), ProblemStage.INDEX, exc, str(Path(first).resolve())
    )
    graph.record_file_problem(first, problem, node_type, may_stop=False)


def warm_index_for_vi(
    graph: InMemoryVIGraph,
    vi_name: str,
    vi_path: Path,
) -> None:
    """Persist ONE already-loaded VI's facts into its project index.

    This is what makes the index build **progressively**: every ordinary
    single-VI load (a CLI ``render``/``describe``/``generate``, an MCP deep tool)
    upserts that VI's row, so the index accumulates as the repo is used instead
    of only from a whole-repo ``build_index``. The row is keyed by path with a
    ``content_sha`` (``store.save`` deletes+inserts), so a later query reuses it
    when unchanged; ``impact_score`` stays 0 until a full/refresh pass recomputes
    it across the whole call graph (it needs the global inverse).

    Best-effort by contract: warming never stops the command that triggered it
    (e.g. a read-only project dir), but a failure is a problem on the VI's node.
    """
    p = vi_path.resolve()
    root = cache_paths.store_root(p)
    try:
        store_save(root, [project_vi_facts(graph, vi_name, p, root)])
    except Exception as exc:
        _warming_failed(graph, root, p, exc)
        return
    _warm_typedefs(graph, [root])


def _warm_typedefs(graph: InMemoryVIGraph, roots: Iterable[Path]) -> None:
    """Index the ``.ctl`` controls the graph has loaded that lie under one of the
    project ``roots`` just warmed, so a VI's ``typedef_use`` rows have their
    ``typedef`` rows. A control outside every root belongs to another project's
    index and is left to it, and one the index does not track
    (:func:`_tracked_control`) is skipped. Best-effort like the VI warming."""
    roots = list(roots)
    by_root: dict[Path, list[Path]] = defaultdict(list)
    for key in graph.list_typedefs():
        if not _tracked_control(graph, key):
            continue
        p = Path(key).resolve()
        for root in roots:
            if p.is_relative_to(root):
                by_root[root].append(p)
    for root, paths in by_root.items():
        try:
            warm_typedefs(root, paths, graph.library_build())
        except Exception as exc:
            _warming_failed(graph, root, paths[0], exc, NodeType.TYPEDEF)


def _tracked_control(graph: InMemoryVIGraph, key: str) -> bool:
    """Whether the index tracks the control at ``key``: a file of its own, keyed
    by its content, or a placeholder whose file is missing (tracked once the
    file appears). The private-data control a class keeps inside its
    ``.lvclass`` has no file of its own: it changes with the class file."""
    return graph.is_stub(key) or Path(key).is_file()


def warm_all_loaded(graph: InMemoryVIGraph) -> None:
    """Warm the index for EVERY VI this graph parsed (not just the entry VI).

    The single wiring point for "every command that parses a VI builds the
    index": a render/generate/docs/visualize load parses the entry VI *and* its
    SubVIs into one graph, so this upserts each one that has a real source path
    on disk. Multi-VI aware — a whole-directory or full-hierarchy load warms all
    of them from the parse it already paid for. Facts are grouped by project root
    and saved per root in one batch. Best-effort: it never stops the caller, and
    a VI it could not warm is a problem on that VI's node. A caller collects the
    graph's problems after warming.
    """
    by_root: dict[Path, list[VIFacts]] = defaultdict(list)
    for vi_name in graph.list_vis():
        src = graph.get_vi_source_path(vi_name)
        if src is None:
            continue  # a JSON-only stub / vilib VI has no file to key on
        p = src.resolve()
        root = cache_paths.store_root(p)
        try:
            by_root[root].append(project_vi_facts(graph, vi_name, p, root))
        except Exception as exc:
            _warming_failed(graph, root, p, exc)  # one bad VI must not sink the rest
    for root, facts in by_root.items():
        try:
            store_save(root, facts)
        except Exception as exc:
            _warming_failed(graph, root, Path(facts[0].path), exc)
    _warm_typedefs(graph, by_root)


def _recompute_impact(facts: dict[str, VIFacts]) -> None:
    """Fill each VI's ``impact_score`` (transitive dependent count) AND
    ``callers_count`` (direct in-repo callers) from the inverted call graph —
    cheap (a graph walk, no re-parse).

    Both are computed on the SAME path-keyed call graph
    (:func:`build_call_graph`, which resolves each ``calls`` callee-key to a VI
    path via path / qualified-name / unambiguous-leaf-name tiers).
    ``callers_count`` is the in-degree — the honest dead-code signal
    (``callers_count == 0`` == nothing in the repo calls this VI), so a user
    never has to write a fragile name-matching anti-join. Accuracy DOES depend
    on ``qualified_name`` being populated: a lib-qualified callee-key
    (``Foo.lvlib:Bar.vi``) whose target has no ``qualified_name`` falls back to
    the bare leaf ``Bar.vi``, and if that leaf is ambiguous the resolver drops
    the edge rather than guess — under-counting callers, over-counting dead.
    """
    call_graph = build_call_graph(facts.values())
    for path, f in facts.items():
        if call_graph.has_node(path):
            f.impact_score = len(nx.ancestors(call_graph, path))
            f.callers_count = call_graph.in_degree(path)
        else:
            f.impact_score = 0
            f.callers_count = 0
        f.scores_computed = True


@dataclass
class RefreshResult:
    """Result of an incremental refresh: which VIs changed, and the new total."""

    rebuilt: list[str]  # paths rebuilt (content changed or newly added)
    deleted: list[str]  # paths dropped (the .vi is gone)
    total: int  # VIs in the index after the refresh
    unreadable: list[str]  # paths that could not be rebuilt: left out of the index


def refresh_index(
    project_root: Path,
    vi_paths: list[Path],
    stored: list[VIFacts],
    force: frozenset[str] = frozenset(),
    run: RunProblems | None = None,
    build: BuildOptions | None = None,
) -> tuple[RefreshResult, list[VIFacts]]:
    """Incrementally refresh ``stored`` against the on-disk repo by content hash.

    Content-hash — not git — so it works in any checkout (and matches how the
    model already keys incrementality, ``VIFacts.content_sha``): a VI whose
    ``sha256_file`` still equals its stored ``content_sha`` is reused untouched;
    changed/new VIs are rebuilt via :func:`build_one_vi`; VIs whose file is gone
    are dropped; the VIs named in ``force`` are rebuilt regardless (they read
    content the VI file does not hold). ``impact_score`` is recomputed across the
    whole set. Returns the
    result plus the merged facts for the caller to persist (``store.save`` the
    facts, ``store.delete`` the ``deleted`` paths).
    """
    facts = {f.path: f for f in stored}
    current = {str(p.resolve()): p for p in vi_paths}

    deleted = [path for path in facts if path not in current]
    for path in deleted:
        del facts[path]

    run = run or RunProblems()
    rebuilt: list[str] = []
    unreadable: list[str] = []
    for path, p in current.items():
        existing = facts.get(path)
        if (
            existing is not None
            and path not in force
            and existing.content_sha == cache_paths.sha256_file(p)
        ):
            continue
        one = build_one_vi_recording(project_root, p, run, build)
        if one is None:
            facts.pop(path, None)
            unreadable.append(path)
            continue
        facts[path] = one
        rebuilt.append(path)

    resolve_node_callee_paths(facts.values())
    _recompute_impact(facts)
    merged = list(facts.values())
    result = RefreshResult(
        rebuilt=rebuilt, deleted=deleted, total=len(merged), unreadable=unreadable
    )
    return result, merged


@dataclass
class SyncResult:
    """What :func:`sync_index` did: the merged VI facts, the incremental
    ``refresh`` result (None for a full build), the loaded-alone count of a full
    build, and the controls' sync."""

    facts: list[VIFacts]
    refresh: RefreshResult | None
    loaded_alone: int
    controls: TypedefSyncResult


def sync_index(
    project_root: Path,
    vi_paths: list[Path],
    ctl_paths: list[Path],
    *,
    rebuild: bool = False,
    run: RunProblems | None = None,
    build: BuildOptions | None = None,
) -> SyncResult:
    """Bring the persisted index in step with the files, and persist it -- the
    ONE cold-or-refresh policy every entry point shares.

    ``.ctl`` controls are synced first (rebuilding one that (transitively) uses
    a changed control too, since its own fields/type_id can be resolved through
    that dependency). Then a cold store (or ``rebuild``) gets one full build; a
    warm store gets an incremental refresh keyed by ``VIFacts.content_sha`` --
    rebuild content-changed/added VIs, drop deleted ones, AND rebuild any VI
    whose recorded ``typedef_versions`` no longer match the controls' current
    type ids (a control it reads changed shape although the VI's own file did
    not) -- and its ``.lvproj`` membership is recomputed wholesale (a cheap
    reparse that catches added/removed projects and moved members).

    ``build`` gives the library folders and VI Search Path every graph of the
    sync resolves dependency paths with (none when None). Each VI records the
    folders its facts depend on (``VIFacts.libraries``); a sync with other folders
    rebuilds only the VIs recorded under other folders.
    """
    try:
        return _sync_index(project_root, vi_paths, ctl_paths, rebuild, run, build)
    except (OSError, sqlite3.Error) as exc:
        raise index_write_error(project_root, exc) from exc


def index_write_error(root: Path, exc: Exception) -> CacheWriteError:
    """The error for an index that could not be written: the cache failing (the
    machine's problem, not a bug), naming the index file."""
    return CacheWriteError(
        f"could not update the index at {home_relative(store_db_path(root))}: "
        f"{getattr(exc, 'strerror', None) or exc}"
    )


def _sync_index(
    project_root: Path,
    vi_paths: list[Path],
    ctl_paths: list[Path],
    rebuild: bool,
    run: RunProblems | None,
    build: BuildOptions | None,
) -> SyncResult:
    run = run or RunProblems()
    library_key = (build or BuildOptions()).library_key()
    controls = sync_typedefs(
        project_root, ctl_paths, rebuild=rebuild, run=run, build=build
    )
    stored = store_load(project_root)
    if stored and not rebuild:
        # A VI reads the controls it uses (their fields, so their type ids), not
        # just their bytes -- so compare what each stored VI recorded against the
        # controls' CURRENT type ids (just synced above), not merely against what
        # this call's own sync touched: a control's row can have moved on since
        # (a progressive warm already wrote it, or an earlier interrupted sync).
        current_type_ids = load_typedef_type_ids(project_root)
        # ...and the VIs built with a catalog entry the project has edited since.
        store = run.settings.project_store
        force = frozenset(
            f.path
            for f in stored
            if any(
                current_type_ids.get(v.typedef_path) != v.type_id
                for v in f.typedef_versions
            )
            or (f.libraries is not None and f.libraries != library_key)
            or not catalog_stamp_fresh(store, f.catalog_stamp)
        )
        rr, facts = refresh_index(project_root, vi_paths, stored, force, run, build)
        store_delete(project_root, [*rr.deleted, *rr.unreadable])
        store_save(project_root, facts)
        store_save_lvproj_members(project_root, build_lvproj_membership(project_root))
        result = SyncResult(facts, rr, 0, controls)
    else:
        built = build_index(project_root, vi_paths, run, build)
        facts = built.facts
        kept = {f.path for f in facts}
        store_delete(project_root, [f.path for f in stored if f.path not in kept])
        store_save(project_root, facts)
        store_save_lvproj_members(project_root, built.lvproj_members)
        result = SyncResult(facts, None, built.loaded_alone, controls)
    for f in facts:
        f.types = []  # the bodies are stored; the in-memory facts keep only ids
    return result


def _load_class_ownership(graph: InMemoryVIGraph, project_root: Path) -> None:
    """Establish class-ownership ("owns") edges for every ``.lvclass`` under
    ``project_root``.

    ``load_directory`` only walks ``.vi``/``.llb`` — it never touches a
    ``.lvclass`` file directly, so a class's method VIs (loaded as plain loose
    VIs by the directory walk) never get the "owns" edge that carries the
    scope/accessor info ``ClassFact`` needs (``get_owning_class`` returns
    ``None`` for all of them). Explicitly loading each class at
    ``LoadMode.NONE`` fixes this cheaply: ``load_lvclass`` re-visits each
    method (a no-op — LabVIEW's one-qname-per-memory invariant means an
    already-loaded VI is never re-parsed) purely to add the ownership edge;
    ``NONE`` (not ``MINIMAL``, which explicitly skips every method — see
    ``load_lvclass``'s docstring) is what makes it load the method list at
    all, and costs nothing extra since the methods themselves are already
    loaded, richer, from the MINIMAL directory pass.
    """
    for cls_path in sorted(project_root.rglob("*.lvclass")):
        graph.load_lvclass(cls_path, LoadMode.NONE)


def _load_library_ownership(graph: InMemoryVIGraph, project_root: Path) -> None:
    """Establish library-ownership ("owns") edges for every ``.lvlib`` under
    ``project_root`` — the ``.lvlib`` mirror of ``_load_class_ownership``.

    ``load_directory`` only walks ``.vi``/``.llb`` — it never touches a
    ``.lvlib`` file directly, so an unqualified directory walk never gets the
    library node + "owns" edge ``get_owning_library`` needs. Explicitly
    loading each ``.lvlib`` at ``LoadMode.NONE`` fixes this cheaply:
    ``load_lvlib`` re-visits each member VI (a no-op re-parse — LabVIEW's
    one-qname-per-memory invariant, same as ``load_lvclass``) purely to add
    the library node + ownership edge. This is safe to run because a
    library-member VI's OWN embedded metadata (``ParsedVI.metadata.
    qualified_name``, read straight from the VI's ``LVIN``/``LVSR`` binary
    blocks) already carries the SAME ``Lib.lvlib:VI.vi`` qualified key
    ``load_lvlib`` independently computes from the ``.lvlib`` XML — verified
    empirically against the real JKI-VI-Tester corpus's ``VITesterUtilities.
    lvlib``: the directory-walk load and a subsequent ``load_lvlib`` call
    register the SAME ``_dep_graph`` node for every member VI, so this pass
    only ever ADDS the missing "owns" edge, never creates a duplicate/
    shadow VI node.
    """
    for lib_path in sorted(project_root.rglob("*.lvlib")):
        graph.load_lvlib(lib_path, LoadMode.NONE)


def _vi_name_for_path(graph: InMemoryVIGraph, vi_path: Path) -> str | None:
    """Find the ``vi_name`` in a freshly-loaded graph whose source path IS
    ``vi_path`` — a MINIMAL single-file load also leaf-loads direct SubVIs, so
    ``list_vis()`` may hold more than one entry."""
    for vi_name in graph.list_vis():
        src = graph.get_vi_source_path(vi_name)
        if src is not None and src.resolve() == vi_path:
            return vi_name
    return None


def _typedef_root_type_id(
    graph: InMemoryVIGraph, typedef_key: str, catalog: TypeCatalog
) -> str | None:
    """The structural ``type_id`` of the typedef at ``typedef_key`` as this
    graph resolves it, or None for a stub / one with no resolvable root type.
    ``type_id`` is a pure function of structure (see ``types.py``), so this
    matches whatever the control's own index build computes for the same
    bytes -- letting a VI's recorded version be compared against it later."""
    if graph.is_stub(typedef_key):
        return None
    try:
        root_type = graph.get_typedef(typedef_key).root_type
    except ValueError:
        return None
    return catalog.add(root_type)


def project_vi_facts(
    graph: InMemoryVIGraph,
    vi_name: str,
    vi_path: Path,
    project_root: Path,
) -> VIFacts:
    """Project one loaded VI's graph facts into a ``VIFacts`` row.

    Every field here is intrinsic to the VI's own bytes (own connector pane,
    own constants, own dep_graph edges, own terminal types) — see
    ``model.py``'s module docstring for why that makes this a pure function
    of the VI's content hash — EXCEPT ``typedef_paths``/``typedef_versions``,
    which read the ``.ctl`` controls this VI depends on, and each SubVI call's
    ``callee_path`` (``project_root`` scopes them to this project, matching what
    ``sync_typedefs`` can itself refresh).
    """
    vnode = graph.get_graph_node(vi_name)
    # The VI's library comes from the ownership edge (_load_class_ownership /
    # _load_library_ownership): for a class member, the owning .lvclass IS the
    # library; for a plain .lvlib member (not also a class method), the owning
    # .lvlib is.
    owning_class = graph.get_owning_class(vi_name)
    library = owning_class or graph.get_owning_library(vi_name)
    qualified_name = vnode.qualified_name if isinstance(vnode, VINode) else None

    # VI Properties (kind included) + VIHealth, straight from the graph's
    # own accessors (intrinsic to this VI's own bytes -- unlike ``library``/
    # ``owning_class`` above, which resolve via ownership edges to OTHER
    # files). Neither is a VIMetadata field -- see
    # graph.queries.get_vi_properties/get_vi_health.
    properties = graph.get_vi_properties(vi_name)
    health = graph.get_vi_health(vi_name)

    terminals: list[TerminalFact] = []
    type_use_keys: set[str] = set()
    catalog = TypeCatalog(lambda t: graph.get_type_fields(t))
    all_terminals = [
        *graph.get_inputs(vi_name, public_only=False),
        *graph.get_outputs(vi_name, public_only=False),
    ]
    for t in all_terminals:
        field_names: list[str] = []
        enum_values: list[str] = []
        if t.lv_type is not None:
            fields = graph.get_type_fields(t.lv_type)
            if fields:
                field_names = [f.name for f in fields]
            if t.lv_type.classname:
                type_use_keys.add(t.lv_type.classname)
            if t.lv_type.typedef_name:
                type_use_keys.add(t.lv_type.typedef_name)
            if t.lv_type.values:
                enum_values = [
                    name
                    for name in t.lv_type.values
                ]
        is_fp = isinstance(t, FPTerminal)
        terminals.append(
            TerminalFact(
                name=t.name,
                direction=t.direction,
                is_indicator=bool(is_fp and t.is_indicator),
                is_public=bool(is_fp and t.is_public),
                control_type=t.control_type if is_fp else None,
                field_names=field_names,
                fp_dco_uid=t.fp_dco_uid if is_fp else None,
                type_descriptor=t.type_descriptor(),
                type_kind=t.type_kind,
                enum_values=enum_values,
                type_id=catalog.add(t.lv_type),
            )
        )

    constants: list[ConstantFact] = [
        ConstantFact(
            value=(
                c.raw_value
                if c.raw_value is not None
                else (str(c.value) if c.value is not None else "")
            ),
            label=c.label,
            type_descriptor=c.lv_type.type_descriptor() if c.lv_type else "",
            type_kind=c.lv_type.kind if c.lv_type else None,
            wired_to=_constant_wired_to(graph, vi_name, c),
            type_id=catalog.add(c.lv_type),
        )
        for c in graph.get_constants(vi_name)
    ]

    # The grep-not-read node spine: one row per block-diagram node, in
    # deterministic iter_nodes order (the VI-def node is excluded there, so
    # every VINode below is a SubVI CALL site). No wires/dataflow — that stays
    # in the read_vi netlist. A SubVI call's ``callee_path`` is its recorded
    # ``callee_key`` when that file is under this project (the sync then drops
    # any that is not an indexed VI).
    real_root = project_root.resolve()
    nodes: list[NodeFact] = [
        NodeFact(
            uid=gn.id,
            kind=_node_kind(gn),
            name=(
                gn.name or (get_display_name(gn.node_type) if gn.node_type else None)
            ),
            prim_id=gn.prim_id if isinstance(gn, GraphPrimitiveNode) else None,
            qualified_name=_node_callee_key(gn),
            callee_key=_callee_key(graph, gn),
            callee_path=_in_project_callee_path(gn, str(vi_path), real_root),
            object_name=gn.object_name if isinstance(gn, GraphPrimitiveNode) else None,
            method_name=gn.method_name if isinstance(gn, GraphPrimitiveNode) else None,
            network_path=(
                gn.library.network_path
                if isinstance(gn, SharedVariableNode) and gn.library is not None
                else None
            ),
            library_unreadable=(
                gn.library_unreadable if isinstance(gn, SharedVariableNode) else None
            ),
            parent_uid=gn.parent,
            frame=_shown_frame(graph, gn),
            variable_access=_variable_access(gn),
            variable_id=_variable_id(gn),
            event_sources=(
                _event_sources(gn) if isinstance(gn, EventStructureNode) else []
            ),
        )
        for gn in graph.iter_nodes(vi_name)
    ]

    class_fact = _build_class_fact(graph, vi_name, owning_class)

    # The typedef-kind dependencies this VI has (its dep-graph edges to loaded
    # typedef nodes), scoped to controls under THIS project's root -- an
    # out-of-root one (vi.lib, another repo) belongs to another project's index
    # and this project's sync can never refresh it. Both sides are resolved, so
    # a project reached through a symlinked folder keeps its own controls.
    typedef_deps = sorted(
        dep
        for dep in graph.get_vi_dependencies(vi_name)
        if graph.is_typedef(dep)
        and _tracked_control(graph, dep)
        and Path(dep).resolve().is_relative_to(real_root)
    )
    typedef_paths = [dep for dep in typedef_deps if not graph.is_stub(dep)]
    # A dependency's own type_id is recorded for invalidation ONLY (compared
    # against the control's current type_id at the next sync) -- it must NOT
    # feed the VI's own `catalog`, or a dependency's root type (and everything
    # nested under it) would count as a type THIS VI uses even when no
    # terminal/constant of its own ever reaches it. type_id is a pure function
    # of structure, so a throwaway catalog computes the identical id.
    version_catalog = TypeCatalog(lambda t: graph.get_type_fields(t))
    typedef_versions = [
        TypedefVersionFact(dep, _typedef_root_type_id(graph, dep, version_catalog))
        for dep in typedef_deps
    ]

    # A VI whose dependencies were not walked cannot say which of them the folders
    # decide, so it is taken to depend on them.
    walked = graph.dependencies_walked(vi_name)
    libraries = (
        graph.library_build().library_key()
        if not walked or folder_sensitive(graph, vi_name)
        else None
    )

    return VIFacts(
        path=str(vi_path),
        name=vi_path.name,
        qualified_name=qualified_name,
        library=library,
        is_stub=graph.is_stub(vi_name),
        content_sha=cache_paths.sha256_file(vi_path),
        catalog_stamp=catalog_stamp(
            graph.run_settings.project_store, catalog_keys(graph, vi_name)
        ),
        terminals=terminals,
        constants=constants,
        nodes=nodes,
        type_uses=sorted(type_use_keys),
        type_ids=sorted(catalog.types),
        typedef_paths=typedef_paths,
        typedef_versions=typedef_versions,
        dependencies_walked=walked,
        libraries=libraries,
        types=list(catalog.types.values()),
        class_fact=class_fact,
        impact_score=0,  # filled at merge time
        lv_version=properties.lv_version,
        vi_type=properties.vi_type,
        lock_state=properties.lock_state.value,
        exec_priority=properties.execution.priority.value,
        reentrancy=properties.execution.reentrancy.value,
        exec_system=properties.execution.exec_system.value,
        exec_run_when_opened=properties.execution.run_when_opened,
        exec_show_fp_when_loaded=properties.execution.show_fp_when_loaded,
        exec_show_fp_when_called=properties.execution.show_fp_when_called,
        exec_close_fp_after_call=properties.execution.close_fp_after_call,
        exec_auto_preallocate_arrays=(properties.execution.auto_preallocate_arrays),
        exec_inline=properties.execution.inline,
        exec_inlinable=properties.execution.inlinable,
        exec_auto_error_handling=bool(properties.execution.auto_error_handling),
        exec_allow_debugging=properties.execution.allow_debugging,
        exec_always_calls_parent=properties.execution.always_calls_parent,
        exec_print_after_exec=properties.execution.print_after_exec,
        window_title=properties.window.window_title,
        window_show_title_bar=properties.window.show_title_bar,
        window_show_menu_bar=properties.window.show_menu_bar,
        window_show_toolbar=properties.window.show_toolbar,
        window_show_scrollbar=properties.window.show_scrollbar,
        window_auto_center=properties.window.auto_center,
        window_size_to_screen=properties.window.size_to_screen,
        window_no_runtime_popup_menu=properties.window.no_runtime_popup_menu,
        window_scale_with_window=properties.window.scale_with_window,
        window_mark_return_button=properties.window.mark_return_button,
        window_auto_handle_menus=properties.window.auto_handle_menus,
        window_can_close=properties.window.can_close,
        window_can_resize=properties.window.can_resize,
        window_can_minimize=properties.window.can_minimize,
        window_transparent=properties.window.transparent,
        toolbar_hide_run_button=properties.toolbar.hide_run_button,
        toolbar_hide_abort_button=properties.toolbar.hide_abort_button,
        toolbar_hide_free_run_button=properties.toolbar.hide_free_run_button,
        instance_is_system_vi=properties.instance.is_system_vi,
        instance_show_poly_selector=properties.instance.show_poly_selector,
        instance_hide_instance_caption=(properties.instance.hide_instance_caption),
        instance_draw_instance_icon=properties.instance.draw_instance_icon,
        instance_remote_panel=properties.instance.remote_panel,
        kind_typedef_status=properties.kind.typedef_status.value,
        kind_dynamic_dispatch=properties.kind.dynamic_dispatch,
        kind_source_only=properties.kind.source_only,
        kind_has_no_block_diagram=properties.kind.has_no_block_diagram,
        kind_is_instance_vi=properties.kind.is_instance_vi,
        health_bad_node=health.bad_node,
        health_bad_subvi=health.bad_subvi,
        health_bad_subvi_link=health.bad_subvi_link,
        health_bad_compile=health.bad_compile,
        health_broken_poly=health.broken_poly,
        health_is_broken=health.is_broken,
    )


def _variable_access(node: AnyGraphNode) -> VariableAccess | None:
    if isinstance(node, LocalVariableNode):
        if node.node_type == NODE_CLASS_CTL_REF_CONST:
            return None
        return VariableAccess.WRITE if node.is_write else VariableAccess.READ
    if isinstance(node, (GlobalVariableNode, SharedVariableNode)):
        return VariableAccess.WRITE if node.is_write else VariableAccess.READ
    return None


def _event_sources(node: EventStructureNode) -> list[EventSourceFact]:
    return [
        EventSourceFact(
            frame=str(shown_frame_value(node.frames, frame_key(frame, position))),
            event=event.label,
            type_code=event.type_code,
            event_type=event_type_name(event.type_code),
            source_terminal_id=event.source_terminal_id,
            source_object_uid=event.source_ddo_uid,
            dynamic_index=event.dyn_index,
            dynamic_name=event.dynamic_name,
        )
        for position, frame in enumerate(node.frames)
        for event in frame.events
    ]


def _variable_id(node: AnyGraphNode) -> str | None:
    """The identity within the variable's owning VI or library, never its label."""
    if isinstance(node, LocalVariableNode):
        return (
            node.control_terminal_id
            if node.node_type != NODE_CLASS_CTL_REF_CONST
            else None
        )
    if isinstance(node, GlobalVariableNode):
        return str(node.param_idx)
    if isinstance(node, SharedVariableNode) and node.library is not None:
        return node.library.persistent_id or None
    return None


def _shown_frame(graph: InMemoryVIGraph, node: AnyGraphNode) -> str | None:
    """The frame the index records a node in: the selector value of its case
    or disable frame, the key of its sequence or event frame
    (``shown_frame_value``); ``None`` outside any frame."""
    if node.frame is None:
        return None
    parent = graph.get_graph_node(node.parent) if node.parent else None
    return str(shown_frame_value(structure_frames(parent), node.frame))


def _constant_wired_to(
    graph: InMemoryVIGraph,
    vi_name: str,
    c: Constant,
) -> WiredTo:
    """Classify what a constant's single output wire feeds: an indicator on
    ``vi_name``'s own connector pane, a control input, something else on the
    diagram, or nothing at all."""
    dests = graph.outgoing_edges(c.id)
    if not dests:
        return WiredTo.UNWIRED
    for dest in dests:
        if dest.node_id != vi_name:
            continue
        term = graph.get_terminal(dest.terminal_id)
        if isinstance(term, FPTerminal):
            return WiredTo.INDICATOR if term.is_indicator else WiredTo.CONTROL
    return WiredTo.OTHER


def _in_project_callee_path(
    node: AnyGraphNode, caller_path: str, real_root: Path
) -> str | None:
    """A SubVI call's callee file when it is a VI of this project other than the
    caller itself: the call node's ``callee_key`` (the file its caller records)
    if it lies under ``real_root``. A callee outside the project, or a call with
    no recorded file, is ``None``."""
    if not isinstance(node, VINode) or node.callee_file_key is None:
        return None
    key = node.callee_file_key
    if key == caller_path or not Path(key).is_relative_to(real_root):
        return None
    return key


def _node_callee_key(node: AnyGraphNode) -> str | None:
    """The qualified name of the file a node refers to: the callee of a SubVI
    call, the Global VI of a global variable, the project library of a Shared
    Variable (when the VI records one); None for every other node."""
    if isinstance(node, VINode):
        return node.qualified_name
    if isinstance(node, GlobalVariableNode):
        return node.global_vi.qualified_name
    if isinstance(node, SharedVariableNode) and node.library is not None:
        return node.library.qualified_name
    return None


def _node_kind(node: AnyGraphNode) -> NodeKind:
    """Map a concrete graph node to its NodeKind by CLASS (not node_type
    string).

    Reuses the netlist scope vocabulary (graph/netlist.py ``_build_*_scope``:
    case/disabled/event/sequence, and while/for split on ``loop_type`` —
    mirrors ``netlist.py``'s loop rule). Class dispatch, not
    ``core._graph_node_to_op_kind`` (whose strings differ) and not node_type
    matching (brittle). The structure subclasses are siblings, so the only
    ordering constraint is that any unenumerated node falls through to
    ``OTHER``."""
    if isinstance(node, VINode):
        return NodeKind.VI
    if isinstance(node, GraphPrimitiveNode):
        return NodeKind.PRIMITIVE
    if isinstance(node, GraphFormulaNode):
        return NodeKind.FORMULA
    if isinstance(node, ConstantNode):
        return NodeKind.CONSTANT
    if isinstance(node, LocalVariableNode):
        return NodeKind.LOCAL_VARIABLE
    if isinstance(node, GlobalVariableNode):
        return NodeKind.GLOBAL_VARIABLE
    if isinstance(node, SharedVariableNode):
        return NodeKind.SHARED_VARIABLE
    if isinstance(node, DisableStructureNode):
        return NodeKind.DISABLED
    if isinstance(node, EventStructureNode):
        return NodeKind.EVENT
    if isinstance(node, LoopNode):
        return _LOOP_NODE_KIND[node.loop_type]
    if isinstance(node, CaseStructureNode):
        return NodeKind.CASE
    if isinstance(node, SequenceNode):
        return NodeKind.SEQUENCE
    if isinstance(node, InPlaceNode):
        return NodeKind.INPLACE
    return NodeKind.OTHER


_LOOP_NODE_KIND = {
    LoopKind.WHILE: NodeKind.WHILE,
    LoopKind.FOR: NodeKind.FOR,
    LoopKind.TIMED: NodeKind.TIMED,
}


def _callee_key(graph: InMemoryVIGraph, node: object) -> str | None:
    """The file a call node (its recorded callee) or a global variable node (its
    Global VI) refers to, else None."""
    if isinstance(node, VINode):
        return node.callee_file_key
    if isinstance(node, GlobalVariableNode):
        return graph.global_vi_key(node)
    return None


def _build_class_fact(
    graph: InMemoryVIGraph,
    vi_name: str,
    owning_class: str | None,
) -> ClassFact | None:
    if owning_class is None:
        return None
    access = graph.get_method_access(vi_name)
    # The class's attributes are read by its identity (the owns edge's path),
    # never by its name: a missing dependency recorded elsewhere under the same
    # name is a different node.
    class_key = graph.owning_class_key(vi_name)
    if class_key is None:
        return None
    # The owning class's private data, rendered FAITHFULLY (never to_python) —
    # None when the class/its data isn't resolvable (e.g. an external class).
    fields = graph.get_class_fields(class_key)
    private_data = [
        f"{f.name}: {f.type.type_descriptor()}" if f.type else f.name
        for f in (fields or [])
    ]
    # Authoritative parent (get_class_parent, NOT the load-gated
    # get_class_hierarchy): a single-VI graph never loads the parent, and
    # gating on that produced a spurious NULL parent beside the real value for
    # the same class (the WaitOnTestComplete duplicate). See get_class_parent.
    return ClassFact(
        owning_class=owning_class,
        parent=graph.get_class_parent(class_key),
        scope=access.scope if access else None,
        is_accessor=bool(access and access.is_accessor),
        accessor_field=access.accessor_field if access else None,
        accessor_path=access.accessor_path if access else None,
        private_data=private_data,
        is_static=bool(access and access.is_static),
        must_override=bool(access and access.must_override),
        must_call_parent=bool(access and access.must_call_parent),
        class_version=graph.get_class_version(class_key),
        ancestors=graph.get_class_ancestors(class_key),
    )
