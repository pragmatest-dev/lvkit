"""``.ctl`` controls in the index: build each control's facts from the graph read
model (``InMemoryVIGraph.get_typedef``), refresh them incrementally on content
hash, and keep the store in step. The control counterpart of ``build.py``'s VI
build/refresh; both feed the same shared ``types`` catalog."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .. import cache_paths
from ..build_options import BuildOptions
from ..graph import load_ctl_by_path
from ..graph.node_kinds import NodeType
from ..graph.typedef import (
    TypedefInfo,
    default_literal,
    field_default_literal,
    info_default,
    info_elements,
    walk_typedef_fields,
)
from ..run_report import RunProblems
from .folder_dependence import folder_sensitive
from .model import TypedefFacts, TypedefFieldFact, TypedefRefFact, TypedefRel
from .store import (
    apply_typedefs,
    load_typedef_dependents,
    load_typedef_libraries,
    load_typedef_shas,
)
from .types import TypeCatalog


def _facts_from_info(
    info: TypedefInfo,
    catalog: TypeCatalog,
    sha: str,
    path: str,
    libraries: str | None,
) -> TypedefFacts:
    root_id = catalog.add(info.root_type)
    rows = [
        TypedefFieldFact(
            seq=w.seq,
            parent_seq=w.parent_seq,
            depth=w.depth,
            name=w.field.name,
            type_id=catalog.add(w.field.lv_type),
            default_text=field_default_literal(w.field),
        )
        for w in walk_typedef_fields(info.fields)
    ]
    refs = [
        TypedefRefFact(r.path, r.qualified, r.node_type.value, rel)
        for rel, group in (
            (TypedefRel.USES, info.uses),
            (TypedefRel.OWNED_BY, info.owned_by),
        )
        for r in group
    ]
    library = next(
        (r.qualified for r in info.owned_by if r.node_type is NodeType.LIBRARY), None
    )
    return TypedefFacts(
        path=path,
        name=Path(path).name,
        library=library,
        content_sha=sha,
        type_id=root_id,
        kind=info.root_type.kind,
        default_text=default_literal(
            info_default(info), info.root_type, info_elements(info)
        ),
        fields=rows,
        refs=refs,
        types=list(catalog.types.values()),
        libraries=libraries,
    )


def build_typedef_facts(
    ctl_path: Path,
    sha: str | None = None,
    run: RunProblems | None = None,
    build: BuildOptions | None = None,
) -> TypedefFacts | None:
    """The facts of one control, or None when it cannot be read: the problem is
    recorded on the control's node (and in ``run``) and nothing is stored for it,
    so it is tried and reported again on every sync. ``sha`` is the file's content
    hash when the caller has it; ``build`` gives the library folders the control's
    dependencies resolve against."""
    resolved = ctl_path.resolve()
    sha = sha or cache_paths.sha256_file(resolved)
    run = run or RunProblems()
    graph = run.new_graph(tracked=False, build=build)
    try:
        _, key = load_ctl_by_path(resolved, graph=graph)
        info = graph.get_typedef(key)
        catalog = TypeCatalog(lambda t: graph.get_type_fields(t))
        libraries = (
            graph.library_build().library_key()
            if folder_sensitive(graph, key)
            else None
        )
        return _facts_from_info(info, catalog, sha, str(resolved), libraries)
    except Exception as e:  # noqa: BLE001 -- one unreadable control must not stop a sync
        graph.record_load_failure(resolved, e, node_type=NodeType.TYPEDEF)
        return None
    finally:
        run.collect(graph)


@dataclass
class TypedefSyncResult:
    """What a sync did: how many controls are now indexed, and the paths of the
    controls it rebuilt or dropped."""

    controls: int
    rebuilt: list[str]
    deleted: list[str]


def _with_dependents(
    seeds: set[str], current: dict[str, Path], dependents: dict[str, set[str]]
) -> set[str]:
    """``seeds`` (controls that changed or were deleted) plus every IN-CURRENT
    control that (transitively) uses one of them. A control's own fields and
    type_id can be resolved through a typedef reference it uses, so it must be
    rebuilt when that dependency changes even though its own bytes did not."""
    seen = set(seeds)
    frontier = set(seeds)
    while frontier:
        grown = {d for ref in frontier for d in dependents.get(ref, ())} - seen
        seen |= grown
        frontier = grown
    return {p for p in seen if p in current}


def _rebuild_facts(
    to_rebuild: set[str],
    current: dict[str, Path],
    shas: dict[str, str],
    run: RunProblems | None = None,
    build: BuildOptions | None = None,
) -> tuple[list[TypedefFacts], list[str]]:
    """The facts of the controls in ``to_rebuild`` and the paths of those that could
    not be read (nothing is stored for them)."""
    built: list[TypedefFacts] = []
    unreadable: list[str] = []
    for path in sorted(to_rebuild):
        facts = build_typedef_facts(current[path], shas[path], run, build)
        if facts is None:
            unreadable.append(path)
        else:
            built.append(facts)
    return built, unreadable


def sync_typedefs(
    project_root: Path,
    ctl_paths: list[Path],
    *,
    rebuild: bool = False,
    run: RunProblems | None = None,
    build: BuildOptions | None = None,
) -> TypedefSyncResult:
    """Make the stored control facts match the files: rebuild new / changed
    controls, every control that (transitively) uses one of them -- its own
    fields/type_id are read through that dependency (or every control, when
    ``rebuild``) -- drop the ones whose file is gone (always), keep the rest,
    and persist. ``build`` gives the library folders the controls are read with;
    a control whose facts depend on the folders (``TypedefFacts.libraries``) and
    was built with other ones is rebuilt too."""
    library_key = (build or BuildOptions()).library_key()
    stored = load_typedef_shas(project_root)
    stored_libraries = load_typedef_libraries(project_root)
    current = {str(p.resolve()): p for p in ctl_paths}
    shas = {path: cache_paths.sha256_file(p) for path, p in current.items()}
    deleted = [path for path in stored if path not in current]
    if rebuild:
        to_rebuild = set(current)
    else:
        dirty = {
            path
            for path in current
            if stored.get(path) != shas[path]
            or stored_libraries.get(path) not in (None, library_key)
        }
        to_rebuild = _with_dependents(
            dirty | set(deleted), current, load_typedef_dependents(project_root)
        )
    changed, unreadable = _rebuild_facts(to_rebuild, current, shas, run, build)
    apply_typedefs(project_root, changed, [*deleted, *unreadable])
    return TypedefSyncResult(
        controls=len(current) - len(unreadable),
        rebuilt=[t.path for t in changed],
        deleted=deleted,
    )


def warm_typedefs(
    project_root: Path, ctl_paths: list[Path], build: BuildOptions | None = None
) -> None:
    """Index the given controls that are new or changed, leaving every other stored
    control alone (a load that saw only some of the project's controls). Does not
    chase dependents -- a full :func:`sync_typedefs` catches those; this is a
    best-effort top-up from a load that already has the fresh graph in hand, with
    the library folders (``build``) that load used."""
    current = {str(p.resolve()): p for p in ctl_paths}
    stored = load_typedef_shas(project_root)
    shas = {path: cache_paths.sha256_file(p) for path, p in current.items()}
    changed_paths = {path for path in current if stored.get(path) != shas[path]}
    changed, unreadable = _rebuild_facts(changed_paths, current, shas, None, build)
    if changed or unreadable:
        apply_typedefs(project_root, changed, unreadable)
