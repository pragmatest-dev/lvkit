"""HTML documentation generation for LabVIEW VIs.

Re-exports ``generate_documents`` so that ``lvkit docs`` can import it
without reaching into ``scripts/``.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable
from pathlib import Path

from lvkit.cache_paths import LibraryRoots
from lvkit.dependency_errors import DependencyFileError
from lvkit.docs.html_generator import HTMLDocGenerator
from lvkit.docs.html_generator.naming import library_group
from lvkit.docs.page_names import page_names
from lvkit.docs.utils import generate_dependency_description
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.loading import LoadMode
from lvkit.graph.models import VINode
from lvkit.graph.node_kinds import NodeType
from lvkit.graph.typedef import TypedefInfo
from lvkit.library_folders import Folders, SearchEntries, folder_list
from lvkit.llb_origin import vi_file_path
from lvkit.project_folders import (
    EXTERNAL_PACKAGE,
    own_project_folder,
    project_root,
)
from lvkit.render import render_vi_with_subvis
from lvkit.render.front_panel import render_ctl_front_panel, render_vi_front_panel
from lvkit.render.icons import resolve_icon_png
from lvkit.run_report import (
    Problem,
    ProblemKind,
    ProblemStage,
    RunProblems,
    problem_for_exception,
)
from lvkit.structure import parse_lvclass, parse_lvlib
from lvkit.vi_files import is_vi_file, rglob_vi_files

# ---------------------------------------------------------------------------
# Collection helpers
# ---------------------------------------------------------------------------


def _member_file(
    locator: InMemoryVIGraph, container: Path, url: str, run: RunProblems
) -> Path | None:
    """The file of a library or class member at the URL its container records
    (``member_file``). None when there is none, or it cannot be determined: that
    is a problem in ``run``, labelled by the container."""
    try:
        found = locator.member_file(container, url)
    except DependencyFileError as exc:
        reason = f"member {url!r}: {exc.summary()}"
    else:
        if found is not None:
            return found
        reason = f"member {url!r} was not found at its recorded path"
    run.add(
        Problem(
            vi=run.settings.label(container),
            key=str(Path(container).resolve()),
            stage=ProblemStage.DOCUMENT,
            kind=ProblemKind.UNREADABLE,
            reason=reason,
        )
    )
    return None


def _collect_library_vis(library_path: Path, run: RunProblems) -> list[Path]:
    """Collect the file paths of a .lvlib's VI members -- its controls (.ctl) are
    listed as VI members too; ``_split_controls`` separates them. A member that is
    not at its recorded path is a problem in ``run``."""
    library = parse_lvlib(library_path)
    locator = InMemoryVIGraph()

    vi_paths: list[Path] = []
    for member in library.members:
        if member.member_type != "VI" or not member.url:
            continue
        vi_path = _member_file(locator, library_path, member.url, run)
        if vi_path is not None:
            vi_paths.append(vi_path)

    return vi_paths


def _collect_class_vis(
    class_path: Path, run: RunProblems, roots: LibraryRoots
) -> list[Path]:
    """Collect all method VIs from a .lvclass class. A method that is not at its
    recorded path is a problem in ``run``."""
    lvclass = parse_lvclass(class_path, roots)
    locator = InMemoryVIGraph()

    vi_paths: list[Path] = []
    for method in lvclass.methods:
        if not method.vi_path:
            continue
        vi_path = _member_file(locator, class_path, method.vi_path, run)
        if vi_path is not None:
            vi_paths.append(vi_path)

    return vi_paths


def _collect_directory_vis(dir_path: Path) -> list[Path]:
    """Collect all VI files recursively from a directory."""
    if not dir_path.is_dir():
        raise ValueError(f"Not a directory: {dir_path}")

    return [p.resolve() for p in rglob_vi_files(dir_path) if p.is_file()]


def _render_panel(
    graph: InMemoryVIGraph,
    key: str,
    label: str,
    render: Callable[[], str | None],
) -> tuple[str | None, str | None]:
    """A front-panel drawing and, when rendering it failed, the note that takes
    its place. The failure is recorded as a document problem."""
    try:
        return render(), None
    except Exception as exc:
        graph.record_problem(
            key, problem_for_exception(label, ProblemStage.DOCUMENT, exc, key)
        )
        return None, "Front panel unavailable: it could not be rendered."


def _generate_typedef_pages(
    graph: InMemoryVIGraph,
    generator: HTMLDocGenerator,
    typedef_infos: list[TypedefInfo],
) -> None:
    """Write one page per typedef, its front panel drawn inline. A panel that
    can't be rendered leaves a note on the page (and is logged) rather than a
    silently missing section."""
    for info in typedef_infos:
        svg, note = _render_panel(
            graph,
            info.key,
            graph.vi_label(info.key),
            lambda: render_ctl_front_panel(graph, info.key),
        )
        generator.generate_typedef_page(info, svg, note)


def _collect_directory_ctls(dir_path: Path) -> list[Path]:
    """Collect all ``.ctl`` controls recursively from a directory."""
    if not dir_path.is_dir():
        raise ValueError(f"Not a directory: {dir_path}")
    return sorted(p.resolve() for p in dir_path.rglob("*.ctl") if p.is_file())


def _split_controls(paths: list[Path]) -> tuple[list[Path], list[Path]]:
    """``paths`` split into ``(VIs, .ctl controls)``. A library lists its
    controls beside its VIs, but a control loads as a typedef, not a VI."""
    controls = [p for p in paths if p.suffix.lower() == ".ctl"]
    return [p for p in paths if p.suffix.lower() != ".ctl"], controls


def _index_sections(
    graph: InMemoryVIGraph, vi_names: list[str], project: Path
) -> dict[str, str]:
    """The section the index page lists each VI under (``library_group``): its
    owning class or library; else the installation folder of its library path
    (``library_location``: ``vi.lib``, ``user.lib``, ...); else its folder in the
    project; else, for a file outside the project, its own project folder's name
    (``own_project_folder``), or ``external`` for a drive's root. The section
    never names a page."""
    sections: dict[str, str] = {}
    for name in vi_names:
        owner = graph.get_owning_class(name) or graph.get_owning_library(name)
        source = graph.get_vi_source_path(name)
        own = vi_file_path(source) if source is not None else None
        library = graph.library_location(own, graph.recorded_path(name))
        if owner is not None or library is not None:
            sections[name] = library_group(owner, list(library or ())[:-1])
        elif own is not None and own.is_relative_to(project.resolve()):
            below = own.relative_to(project.resolve()).parent.parts
            sections[name] = library_group(None, below)
        elif own is not None:
            outside = own_project_folder(own).name
            sections[name] = outside or EXTERNAL_PACKAGE
    return sections


def _collect_icons(
    graph: InMemoryVIGraph,
    output_dir: Path,
    page_filename: Callable[[str], str],
) -> dict[str, str]:
    """Collect and copy VI icons to the output directory, each beside the name of
    its VI's page (``icons/<group>/<page>.png``)."""
    icons_dir = output_dir / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)

    icon_map: dict[str, str] = {}

    for vi_name in graph.list_file_vis():
        vi_path = graph.get_vi_source_path(vi_name)
        if not vi_path:
            continue

        vi_path = Path(vi_path)

        icon_source = resolve_icon_png(vi_path.parent, vi_path.stem)

        if icon_source is not None:
            icon_name = page_filename(vi_name).removesuffix(".html") + ".png"
            icon_dest = icons_dir / icon_name
            icon_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(icon_source, icon_dest)
            icon_map[vi_name] = f"../icons/{icon_name}"

    return icon_map


def _prepare_vi_documentation_data(
    vi_name: str,
    graph: InMemoryVIGraph,
    poly_groups: dict[str, list[str]],
    icon_map: dict[str, str] | None = None,
) -> dict:
    """Prepare all data needed for one VI documentation page. A part of the page
    that cannot be built is left out and recorded on the VI's node."""
    inputs_dc = graph.get_inputs(vi_name)
    outputs_dc = graph.get_outputs(vi_name)
    operations_dc = graph.top_level_nodes(vi_name)
    constants_dc = graph.get_constants(vi_name)
    dataflow_dc = graph.get_wires(vi_name)

    def control_rows(terminals: list) -> list[dict]:
        rows = []
        for inp in terminals:
            default_val = inp.default_value
            if default_val is not None and inp.lv_type and inp.lv_type.values:
                default_val = inp.lv_type.item_for(default_val) or default_val
            rows.append(
                {
                    "name": inp.name or f"input_{inp.index}",
                    "type": inp.lv_type.type_descriptor() if inp.lv_type else "Any",
                    "default_value": default_val,
                }
            )
        return rows

    def indicator_rows(terminals: list) -> list[dict]:
        return [
            {
                "name": out.name or f"output_{out.index}",
                "type": out.lv_type.type_descriptor() if out.lv_type else "Any",
            }
            for out in terminals
        ]

    controls = control_rows(inputs_dc)
    indicators = indicator_rows(outputs_dc)
    off_pane_controls = control_rows(graph.get_off_pane_inputs(vi_name))
    off_pane_indicators = indicator_rows(graph.get_off_pane_outputs(vi_name))

    graph_data = {
        "inputs": inputs_dc,
        "outputs": outputs_dc,
        "operations": operations_dc,
        "constants": constants_dc,
        "data_flow": dataflow_dc,
    }

    qualified_deps = set(graph.get_vi_dependencies(vi_name))
    # Type definitions (.ctl) are not SubVI calls: they are listed apart, linked
    # to their own page.
    type_definitions = {
        dep: graph.typedef_name(dep) for dep in qualified_deps if graph.is_typedef(dep)
    }
    qualified_deps -= type_definitions.keys()

    def _callee_keys(nodes: list) -> list[str]:
        keys: list[str] = []
        for node in nodes:
            if isinstance(node, VINode):
                key = graph.loaded_named_key(node)
                if key is not None:
                    keys.append(key)
            keys.extend(_callee_keys(graph.child_nodes(node.id, vi_name)))
        return keys

    qualified_deps.update(_callee_keys(operations_dc))
    qualified_deps.discard(vi_name)

    dependencies = {
        dep_name: generate_dependency_description(dep_name, graph)
        for dep_name in sorted(qualified_deps)
    }

    callers = graph.get_vi_dependents(vi_name)

    is_poly = vi_name in poly_groups
    poly_variants = poly_groups.get(vi_name, []) if is_poly else []

    variant_params = []
    if is_poly and poly_variants:
        for variant_name in poly_variants:
            try:
                variant_inputs = graph.get_inputs(variant_name)
                variant_outputs = graph.get_outputs(variant_name)
                variant_params.append(
                    {
                        "name": variant_name,
                        "inputs": [
                            {
                                "name": inp.name or f"input_{inp.index}",
                                "type": inp.lv_type.type_descriptor()
                                if inp.lv_type
                                else "Any",
                            }
                            for inp in variant_inputs
                        ],
                        "outputs": [
                            {
                                "name": out.name or f"output_{out.index}",
                                "type": out.lv_type.type_descriptor()
                                if out.lv_type
                                else "Any",
                            }
                            for out in variant_outputs
                        ],
                    }
                )
            except Exception:
                pass

    icon_path = None
    if icon_map and vi_name in icon_map:
        icon_path = str(icon_map[vi_name])

    try:
        diagram_svg, subvi_nodes = render_vi_with_subvis(graph, vi_name)
    except Exception as exc:
        graph.record_problem(
            vi_name,
            problem_for_exception(
                graph.key_label(vi_name), ProblemStage.DOCUMENT, exc, vi_name
            ),
        )
        diagram_svg, subvi_nodes = None, {}

    front_panel_svg, front_panel_note = _render_panel(
        graph,
        vi_name,
        graph.key_label(vi_name),
        lambda: render_vi_front_panel(graph, vi_name),
    )

    # Class hierarchy navigation: only set for class method VIs.
    owning_class = graph.get_owning_class(vi_name)
    method_access = graph.get_method_access(vi_name) if owning_class else None
    method_overrides = graph.get_method_overrides(vi_name) if owning_class else None

    return {
        "vi_name": vi_name,
        "controls": controls,
        "indicators": indicators,
        "off_pane_controls": off_pane_controls,
        "off_pane_indicators": off_pane_indicators,
        "graph": graph_data,
        "dependencies": dependencies,
        "type_definitions": type_definitions,
        "callers": callers,
        "is_polymorphic": is_poly,
        "poly_variants": poly_variants,
        "variant_params": variant_params,
        "icon_path": icon_path,
        "diagram_svg": diagram_svg,
        "front_panel_svg": front_panel_svg,
        "front_panel_note": front_panel_note,
        # {diagram data-node id -> target subVI key}; the page turns this into
        # click-to-navigate links (navigation lives in the doc layer).
        "subvi_nodes": subvi_nodes,
        "owning_class": owning_class,
        "method_access": method_access,
        "method_overrides": method_overrides,
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


class NothingDocumentedError(RuntimeError):
    """No VI or control of the input could be loaded; the reasons are the problems
    recorded on their nodes."""


def generate_documents(
    library_path: str,
    output_dir: str,
    mode: LoadMode = LoadMode.FULL,
    vilib_root: Folders = None,
    userlib_root: Folders = None,
    instrlib_root: Folders = None,
    search_path: SearchEntries = None,
    run: RunProblems | None = None,
) -> str:
    """Generate HTML docs for a LabVIEW library, class, directory, or VI.

    A VI or control that cannot be read, and a page that cannot be built, is
    recorded on its node and in ``run`` and the rest is documented. Raises
    ``NothingDocumentedError`` when no VI or control could be loaded."""
    run = run or RunProblems()
    start_time = time.time()
    library_path_obj = Path(library_path)
    output_dir_obj = Path(output_dir)

    if not library_path_obj.exists():
        raise FileNotFoundError(f"Path not found: {library_path}")

    # Determine input type and collect VI paths
    print("[TIMING] Starting VI discovery...")
    t0 = time.time()
    ctl_paths: list[Path] = []
    if is_vi_file(library_path_obj):
        doc_type = "vi"
        doc_title = library_path_obj.stem
        vi_paths = [library_path_obj]
    elif library_path_obj.suffix.lower() == ".ctl":
        doc_type = "typedef"
        doc_title = library_path_obj.stem
        vi_paths = []
        ctl_paths = [library_path_obj.resolve()]
    elif library_path_obj.suffix.lower() == ".lvlib":
        doc_type = "library"
        doc_title = library_path_obj.stem
        vi_paths, ctl_paths = _split_controls(
            _collect_library_vis(library_path_obj, run)
        )
    elif library_path_obj.suffix.lower() == ".lvclass":
        doc_type = "class"
        doc_title = library_path_obj.stem
        vi_paths = _collect_class_vis(
            library_path_obj,
            run,
            LibraryRoots.of(
                vilib_root=folder_list(vilib_root),
                userlib_root=folder_list(userlib_root),
                instrlib_root=folder_list(instrlib_root),
            ),
        )
    elif library_path_obj.is_dir():
        doc_type = "directory"
        doc_title = library_path_obj.name
        vi_paths = _collect_directory_vis(library_path_obj)
        ctl_paths = _collect_directory_ctls(library_path_obj)
    else:
        raise ValueError(
            f"Unsupported input type: {library_path}. "
            "Expected .lvlib, .lvclass, .vi, .ctl, or directory"
        )
    print(
        f"[TIMING] VI discovery: {time.time() - t0:.2f}s - Found {len(vi_paths)} VIs"
        f" and {len(ctl_paths)} controls"
    )

    if not vi_paths and not ctl_paths:
        return f"No VIs or controls found in {library_path}"

    # Load all VIs into graph
    print(f"[TIMING] Starting VI loading (mode={mode.value})...")
    t0 = time.time()
    graph = run.new_graph()
    if vilib_root or userlib_root or instrlib_root or search_path:
        graph.set_library_roots(
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
        )

    loaded_vis: list[str] = []

    for i, vi_path in enumerate(vi_paths, 1):
        print(
            f"[TIMING]   Starting VI {i}/{len(vi_paths)}: {vi_path.name}...",
            flush=True,
        )
        vi_start = time.time()
        before_count = len(graph.list_vis())
        try:
            graph.load_vi(
                vi_path,
                mode=mode,
                layout=True,  # docs renders every VI — carry geometry from the
                # same parse instead of a second heap read per VI.
            )
            after_count = len(graph.list_vis())
            new_vis = after_count - before_count
            loaded_vis.append(vi_path.name)
            print(
                f"[TIMING]   Loaded VI {i}/{len(vi_paths)}: {vi_path.name} "
                f"({time.time() - vi_start:.2f}s) - Graph: {before_count} -> "
                f"{after_count} (+{new_vis} new VIs)",
                flush=True,
            )
        except Exception as e:
            graph.record_load_failure(vi_path, e)
            print(
                f"[TIMING]   Failed VI {i}/{len(vi_paths)}: {vi_path.name}",
                flush=True,
            )

    total_loaded = len(graph.list_vis())
    print(
        f"[TIMING] VI loading complete: {time.time() - t0:.2f}s - "
        f"Loaded {len(loaded_vis)} VIs, expanded to {total_loaded} total"
    )

    # Type-definition controls load into the SAME graph as typedef nodes (a
    # class's private-data control and every control a VI uses are already there).
    loaded_ctls: list[str] = []
    for ctl_path in ctl_paths:
        try:
            key = graph.load_typedef(ctl_path)
        except Exception as e:
            graph.record_load_failure(ctl_path, e, node_type=NodeType.TYPEDEF)
            continue
        if not graph.is_stub(key):
            loaded_ctls.append(ctl_path.name)

    if not loaded_vis and not loaded_ctls:
        raise NothingDocumentedError(
            f"Failed to load any VIs or controls from {library_path_obj.name}"
        )
    typedef_keys = graph.list_typedefs()

    # Every command that parses a VI warms the index — docs parses the whole
    # set into `graph`, so upsert each loaded VI's facts (best-effort).
    from lvkit.index.build import warm_all_loaded

    warm_all_loaded(graph)

    # Get polymorphic VI info
    poly_groups = graph.get_polymorphic_groups()
    poly_variant_to_wrapper = graph.get_poly_variant_wrappers()

    # Create HTML generator
    generator = HTMLDocGenerator(output_dir_obj, doc_title, doc_type)
    typedef_infos = [graph.get_typedef(k) for k in typedef_keys]
    generator.register_typedefs([(i.key, i.name) for i in typedef_infos])

    all_vis = graph.list_file_vis()
    generator.all_vis = set(all_vis)
    project = project_root(library_path_obj)
    generator.register_vis(page_names(graph, all_vis, project))
    generator.register_index_sections(_index_sections(graph, all_vis, project))

    # Collect and copy icons
    print("[TIMING] Collecting VI icons...")
    t0 = time.time()
    icon_map = _collect_icons(graph, output_dir_obj, generator._vi_name_to_filename)
    generator.icon_map = icon_map
    print(
        f"[TIMING] Icon collection: {time.time() - t0:.2f}s"
        f" - Found {len(icon_map)} icons"
    )

    # Generate documentation for each VI
    print(f"[TIMING] Generating HTML pages for {total_loaded} VIs...")
    t0 = time.time()
    generated_count = 0

    for i, vi_name in enumerate(all_vis, 1):
        try:
            vi_data = _prepare_vi_documentation_data(
                vi_name,
                graph,
                poly_groups,
                icon_map,
            )
            generator.generate_vi_page(vi_data)
            generated_count += 1
            if i % 50 == 0:
                print(
                    f"[TIMING]   Generated {i}/{total_loaded} pages "
                    f"({time.time() - t0:.2f}s elapsed)"
                )
        except Exception as e:
            graph.record_problem(
                vi_name,
                problem_for_exception(
                    graph.key_label(vi_name), ProblemStage.DOCUMENT, e, vi_name
                ),
            )
    print(
        f"[TIMING] HTML generation: {time.time() - t0:.2f}s"
        f" - Generated {generated_count} pages"
    )

    # Generate class landing pages (must run before the index page, so the
    # index can link class group headers to their landing page).
    print("[TIMING] Generating class landing pages...")
    t0 = time.time()
    class_keys = graph.class_keys()
    # A class owns its private-data control: class key -> the control's key.
    private_data = {
        ref.path: info.key
        for info in typedef_infos
        for ref in info.owned_by
        if ref.node_type == NodeType.CLASS and ref.path is not None
    }
    for class_key in class_keys:
        hierarchy = graph.get_class_hierarchy(class_key)
        if hierarchy is None:
            continue
        method_access = {}
        for method_vi in hierarchy.methods:
            access = graph.get_method_access(method_vi)
            if access is not None:
                method_access[method_vi] = access
        generator.generate_class_page(
            hierarchy, method_access, private_data.get(class_key)
        )
    print(
        f"[TIMING] Class page generation: {time.time() - t0:.2f}s"
        f" - Generated {len(class_keys)} class pages"
    )

    # Type-definition pages (their Used By links to the VI / class pages above).
    _generate_typedef_pages(graph, generator, typedef_infos)
    print(f"[TIMING] Generated {len(typedef_infos)} type definition pages")

    # Generate index page - filter out poly variants (only show wrappers)
    print("[TIMING] Generating index page...")
    t0 = time.time()
    vis_for_index = [vi for vi in all_vis if vi not in poly_variant_to_wrapper]
    generator.generate_index_page(vis_for_index)
    print(f"[TIMING] Index generation: {time.time() - t0:.2f}s")

    # Write CSS assets
    print("[TIMING] Writing CSS assets...")
    t0 = time.time()
    generator.write_assets()
    print(f"[TIMING] CSS writing: {time.time() - t0:.2f}s")

    print(f"[TIMING] Total time: {time.time() - start_time:.2f}s")

    # Build summary message
    summary_parts = [
        f"Generated documentation for {doc_title} ({doc_type})",
        f"Output directory: {output_dir_obj.resolve()}",
        f"Total VIs documented: {generated_count}",
    ]
    if typedef_infos:
        summary_parts.append(f"Type definitions documented: {len(typedef_infos)}")
    summary_parts.append(f"Index page: {output_dir_obj / 'index.html'}")

    return "\n".join(summary_parts)
