"""AST-based Python code generation pipeline for LabVIEW VIs.

This module exposes the core generation logic as a library API.
Scripts and CLI commands delegate to :func:`generate_python`.
"""

from __future__ import annotations

import ast
import os
import shutil
import sys
import traceback
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from lvkit.codegen import build_module
from lvkit.codegen.ast_optimizer import (
    merge_variants_imports,
    remove_duplicate_imports,
    remove_unused_imports,
)
from lvkit.codegen.ast_utils import (
    build_type_checking_block,
    numbered_name,
    package_root_name,
    to_function_name,
    unique_names,
)
from lvkit.codegen.class_builder.shared_state import ModuleParts
from lvkit.codegen.classes_module import (
    CLASSES_MODULE_NAME,
    build_classes_module,
    imports_classes,
    package_class_entries,
)
from lvkit.codegen.error_path import is_error_wire_vi
from lvkit.codegen.errors import MissingVIError
from lvkit.codegen.errors_module import (
    ERRORS_MODULE_NAME,
    ERRORS_MODULE_SOURCE,
    LABVIEW_ERROR_NAME,
)
from lvkit.codegen.gaps import Gap, GapLog, gap_problem
from lvkit.codegen.grpc_server_module import (
    GRPC_SERVER_MODULE_NAME,
    GRPC_SERVER_MODULE_SOURCE,
)
from lvkit.codegen.import_resolver import ImportResolver, ModuleImport, NameImport
from lvkit.codegen.ini_module import (
    INI_CLASS_NAME,
    INI_MODULE_NAME,
    INI_MODULE_SOURCE,
    ini_import,
)
from lvkit.codegen.live_io_module import (
    LIVE_IO_MODULE_NAME,
    LIVE_IO_MODULE_SOURCE,
    LIVE_IO_NAME,
    NO_LIVE_IO_NAME,
)
from lvkit.codegen.local_time_module import (
    LOCAL_TIME_MODULE_NAME,
    LOCAL_TIME_MODULE_SOURCE,
)
from lvkit.codegen.notifiers_module import (
    NOTIFIER_NAME,
    NOTIFIERS_MODULE_NAME,
    NOTIFIERS_MODULE_SOURCE,
)
from lvkit.codegen.package_modules import PackageModules
from lvkit.codegen.panel_hooks import PanelHooks
from lvkit.codegen.panels_module import PANELS_MODULE_NAME, PANELS_MODULE_SOURCE
from lvkit.codegen.scan_module import (
    SCAN_FUNCTION_NAME,
    SCAN_MODULE_NAME,
    SCAN_MODULE_SOURCE,
    scan_import,
)
from lvkit.codegen.source_map import SourceMapBuild, SourceSpan, write_source_map
from lvkit.codegen.type_constants import share_type_constants
from lvkit.codegen.type_module import build_type_module
from lvkit.codegen.user_events_module import (
    USER_EVENT_CLASS,
    USER_EVENTS_MODULE_NAME,
    USER_EVENTS_MODULE_SOURCE,
)
from lvkit.codegen.variants_module import (
    VARIANTS_MODULE_NAME,
    VARIANTS_MODULE_SOURCE,
    variants_import,
)
from lvkit.conversion_gap import ConversionGap
from lvkit.graph import InMemoryVIGraph
from lvkit.graph.loading import LoadMode
from lvkit.graph.node_kinds import NodeType
from lvkit.instance_functions import (
    InstanceFunctions,
    InstanceHome,
    TrialBody,
    called_as_files,
    instance_homes,
    normalised_body,
    state_problem,
)
from lvkit.library_folders import Folders, SearchEntries
from lvkit.long_paths import display_path, extended_length, too_long_to_import
from lvkit.models import LVType
from lvkit.module_layout import ModuleLayout
from lvkit.package_copies import ModuleCopies, PackageCopies
from lvkit.panel import write_panel
from lvkit.polymorphic_variants import variants_to_generate
from lvkit.project_folders import project_root
from lvkit.project_store import find_project_store
from lvkit.run_report import (
    Outcome,
    Problem,
    ProblemKind,
    ProblemStage,
    RunProblems,
    RunReport,
    RunSettings,
    RunStopped,
    problem_for_exception,
)
from lvkit.type_names import derive_python_name
from lvkit.vilib_resolver import VILibResolver

# Increase recursion limit for deeply nested VIs
sys.setrecursionlimit(10000)


@dataclass
class GenerationResult:
    """Summary of a generation run."""

    vilib: int = 0
    ast: int = 0
    error: int = 0
    generated: list[tuple[str, Path | None, str]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Utility helpers (also used by generate_docs and other callers)
# ---------------------------------------------------------------------------


def _write_syntax_error(
    module_path: Path,
    code: str,
    error: SyntaxError,
    vi_name: str,
    generated: list[tuple[str, Path | None, str]],
    graph: InMemoryVIGraph,
) -> None:
    """Write a .error.py file beside the module for a SyntaxError during
    generation."""
    error_path = module_path.with_suffix(".error.py")
    error_path.write_text(f"# SYNTAX ERROR: {error}\n\n{code}", encoding="utf-8")
    print(f"         -> SYNTAX ERROR: {error_path.name}")
    _record_failure(graph, vi_name, error)
    generated.append((vi_name, error_path, "error"))


# The dependency nodes that have a generated module.
_MODULE_NODE_TYPES = (NodeType.VI, NodeType.CLASS, NodeType.TYPEDEF)


def _as_given(path: Path, written_dir: Path, given_dir: Path) -> Path:
    """``path``, a file under ``written_dir`` (the output folder in the form the
    files are written through), in the form the caller gave the output folder:
    ``given_dir`` joined with the part below it."""
    return given_dir / display_path(path).relative_to(display_path(written_dir))


def _ensure_packages(path: Path, output_dir: Path) -> None:
    """Create the package folders above ``path`` (each with an ``__init__.py``)."""
    folder = path.parent
    while folder != output_dir and output_dir in folder.parents:
        folder.mkdir(parents=True, exist_ok=True)
        init_path = folder / "__init__.py"
        if not init_path.exists():
            init_path.write_text(
                f'"""Package for {folder.name}."""\n', encoding="utf-8"
            )
        folder = folder.parent


def create_import_resolver(
    package_name: str,
    output_dir: Path,
    vi_paths: dict[str, Path],
    caller_path: Path,
    caller_key: str | None = None,
    graph: InMemoryVIGraph | None = None,
    vilib_resolver: VILibResolver | None = None,
    defined_names: Collection[str] = (),
    package_modules: PackageModules | None = None,
    layout: ModuleLayout | None = None,
    copies: ModuleCopies | None = None,
    module_names: set[str] | None = None,
    spellings: dict[str, str] | None = None,
    module_key: str | None = None,
    instance_functions: InstanceFunctions | None = None,
) -> ImportResolver:
    """Create an import resolver for a VI.

    Args:
        package_name: Name of the output package (e.g., "get_settings_path")
        output_dir: Root output directory
        vi_paths: Dict mapping fully qualified VI names to their output paths
        caller_path: Output file of the module being generated. Every import is
            relative to the package directory holding it.
        caller_key: Graph key (source path) of the VI, class or typedef being
            generated; the classes and typedefs it names are found among its own
            dependencies.
        graph: Memory graph for library metadata lookup
        vilib_resolver: VILib resolver for vilib membership check
        defined_names: Class names the module defines itself; an import of the
            same derived name gets an alias.
        package_modules: The package's shared state; with it, a VI that obtains a
            queue by a constant name, or uses a Shared Variable, imports it from
            the module that defines it at the output root.
        layout: Where every module lives; gives the package of an owner (a
            library or class) for generated code that imports a VI by a name it
            computes.
        copies: The files the module being generated names beside its VIs (a
            Call Library Function Node's library), copied into the package when
            the module is written; without it a module's text is generated and
            no file is copied.
        module_names: The top-level names of the module, shared by every
            resolver that writes into it (the variants of a polymorphic VI);
            each name an import is spelled as is added to it.
        spellings: The name each import of the module is spelled as, by its
            identity, shared like ``module_names``: every variant spells one
            import the same way, so the module imports it once.
        module_key: The file whose module ``caller_path`` is (a class, a
            polymorphic VI); ``caller_key`` when omitted.
        instance_functions: The functions of the instances saved in callers'
            files; a call of one imports the function its copy maps to.

    Returns:
        An ``ImportResolver``: ``function`` gives the import of a SubVI's
        function; ``module`` the import of a Global VI's module; ``type_import``
        the import of a class or typedef.
    """

    caller_dir = caller_path.parent

    def shown(key: str) -> str | None:
        """The path a message names the VI at ``key`` by: the one that places its
        module (project-relative, or the installation path its caller recorded);
        a missing VI with no recorded path (a class method no class lists) as
        ``key_label`` shows it."""
        if (
            graph is not None
            and graph.is_stub(key)
            and graph.recorded_path(key) is None
        ):
            return graph.key_label(key)
        if layout is not None:
            return layout.display_path(key)
        return graph.recorded_path(key) if graph is not None else None

    def missing(name: str, key: str) -> MissingVIError:
        """The gap for the VI at ``key`` that was not found. An instance saved
        inside its caller has no file of its own: the message names the VI as the
        caller labels it and says where it is kept, never the internal key."""
        holder = graph.embedding_vi(key) if graph is not None else None
        if holder is not None:
            where = shown(holder) or Path(holder).name
            return MissingVIError(
                name,
                None,
                f"it is saved inside {where} (an Express VI or other "
                "embedded instance) and has no file of its own",
            )
        return MissingVIError(
            name, shown(key), graph.stub_reason(key) if graph is not None else None
        )

    def locate_by_name(vi_name: str) -> Path:
        """The output file of a VI known only by name: a vi.lib VI, or a VI
        reference constant (which names its VI by name). A call of a project VI
        is never found this way -- it is found by its key, and a call that has
        none stops code generation first."""
        if vi_name in vi_paths:
            return found(vi_name, vi_name)
        raise missing(vi_name, vi_name)

    def found(key: str, name: str) -> Path:
        """The output file of the VI at ``key``; a VI the graph holds only as a
        stub, with no implementation of its own, was not found. A polymorphic VI
        with no implementation of its own has no function: only its variants
        do, so a use of it that records no variant is a gap."""
        implemented = (
            vilib_resolver is not None
            and graph is not None
            and vilib_resolver.has_python(graph.recorded_path(key))
        )
        if graph is not None and graph.is_stub(key) and not implemented:
            raise missing(name, key)
        variants = graph.get_poly_variants(key) if graph is not None else []
        if variants and not implemented:
            listed = ", ".join(shown(v) or Path(v).name for v in variants)
            raise ConversionGap(
                f"This use of the polymorphic VI {shown(key) or Path(key).name} "
                "records no variant, so which one it runs is not known; its "
                f"variants: {listed}"
            )
        return vi_paths[key]

    def locate(subvi_name: str, callee_key: str | None) -> Path:
        """The output file of the VI a call names: the one generated for
        ``callee_key``, else the one for ``subvi_name`` (see ``locate_by_name``)."""
        if callee_key is not None:
            if callee_key in vi_paths:
                return found(callee_key, subvi_name)
            if graph is not None and graph.is_stub(callee_key):
                raise missing(subvi_name, callee_key)
        return locate_by_name(subvi_name)

    def relative(dep_path: Path) -> tuple[str, str, str]:
        """``(dots, package, module)``: the relative import of ``dep_path`` from
        the package directory of the calling module, which sits ``depth``
        directories below the output root."""
        depth = len(caller_dir.relative_to(output_dir).parts)
        below_root = dep_path.relative_to(output_dir).with_suffix("").parts
        return "." * (depth + 1), ".".join(below_root[:-1]), below_root[-1]

    # The name each imported class, typedef or function is spelled as in this
    # module, by the identity of its node (its file path). Two with the same
    # derived name, or one with the name of what the module defines, are told
    # apart by an alias.
    spelled = spellings if spellings is not None else {}
    taken = module_names if module_names is not None else set()
    taken.update(defined_names)
    if caller_key is not None:
        taken.add(to_function_name(Path(caller_key).name))

    def spell(identity: str, derived: str) -> str:
        if identity not in spelled:
            spelled[identity] = unique_names([*sorted(taken), derived])[-1]
            taken.add(spelled[identity])
        return spelled[identity]

    def function_import(subvi_name: str, callee_key: str | None) -> NameImport:
        located = locate(subvi_name, callee_key)
        derived = to_function_name(subvi_name)
        if callee_key is not None and instance_functions is not None:
            derived = instance_functions.function_name(callee_key) or derived
        if located == caller_path:
            return NameImport("", derived)
        dots, package, module = relative(located)
        dotted = f"{package}.{module}" if package else module
        # A module can define several functions (the variants of a polymorphic
        # VI): a function is its module and its name.
        name = spell(f"function:{located}:{derived}", derived)
        alias = "" if name == derived else f" as {name}"
        return NameImport(f"from {dots}{dotted} import {derived}{alias}", name)

    def own_function_import(name: str) -> NameImport:
        dots, package, module = relative(caller_path)
        dotted = f"{package}.{module}" if package else module
        return NameImport(f"from {dots}{dotted} import {name}", name)

    def module_import(global_vi_name: str) -> ModuleImport:
        dots, package, module = relative(locate_by_name(global_vi_name))
        is_typedef = graph is not None and graph.is_typedef(global_vi_name)
        alias = f"{module}_typedef" if is_typedef else f"{module}_global"
        return ModuleImport(f"from {dots}{package} import {module} as {alias}", alias)

    def node_import(key: str) -> NameImport:
        derived = derive_python_name(Path(key).name)
        if vi_paths[key] == caller_path:
            return NameImport("", derived)
        dots, package, module = relative(vi_paths[key])
        dotted = f"{package}.{module}" if package else module
        name = spell(key, derived)
        alias = "" if name == derived else f" as {name}"
        return NameImport(f"from {dots}{dotted} import {derived}{alias}", name)

    def names_import(key: str, names: Collection[str]) -> str:
        """The statement importing ``names`` from the module generated for the
        class or VI at ``key``; empty for the module being generated."""
        if vi_paths[key] == caller_path:
            return ""
        dots, package, module = relative(vi_paths[key])
        dotted = f"{package}.{module}" if package else module
        return f"from {dots}{dotted} import {', '.join(sorted(names))}"

    def type_import(lv_type: LVType) -> NameImport | None:
        if graph is None:
            return None
        key = graph.type_key(lv_type)
        if key is None or key not in vi_paths:
            return None
        return node_import(key)

    def package_spec(key: str) -> str:
        """The start of the relative import spec of a module in the package that
        holds the file ``key``: the dots, then each package and a dot."""
        folder = output_dir.joinpath(*(layout.packages_of(key) if layout else ()))
        depth = len(caller_dir.relative_to(output_dir).parts)
        below_root = folder.relative_to(output_dir).parts
        return "." * (depth + 1) + "".join(f"{part}." for part in below_root)

    def beside_vi(
        vi_key: str, recorded: Sequence[str], below: Sequence[str]
    ) -> str | None:
        """Where a file at ``below`` in the folder of the file the VI ``vi_key``
        records relative to itself sits from the calling module's folder once
        copied into the package: in the package ``ModuleLayout.placed_beside``
        gives; None when the walk leaves the VI's tree."""
        placed = layout.placed_beside(vi_key, recorded, below) if layout else None
        if placed is None:
            return None
        target = output_dir.joinpath(*placed)
        return Path(os.path.relpath(target, caller_dir)).as_posix()

    def error_import() -> str:
        dots, package, module = relative(output_dir / f"{ERRORS_MODULE_NAME}.py")
        return f"from {dots}{module} import {LABVIEW_ERROR_NAME}"

    def notifier_import() -> str:
        dots, package, module = relative(output_dir / f"{NOTIFIERS_MODULE_NAME}.py")
        return f"from {dots}{module} import {NOTIFIER_NAME}"

    def variant_import(names: Sequence[str]) -> str:
        dots, package, module = relative(output_dir / f"{VARIANTS_MODULE_NAME}.py")
        return variants_import(dots, names)

    def live_io_import() -> str:
        dots, package, module = relative(output_dir / f"{LIVE_IO_MODULE_NAME}.py")
        return f"from {dots}{module} import {LIVE_IO_NAME}, {NO_LIVE_IO_NAME}"

    def panels_import(names: str) -> str:
        dots, package, module = relative(output_dir / f"{PANELS_MODULE_NAME}.py")
        return f"from {dots}{module} import {names}"

    def scan_import_statement() -> str:
        dots, package, module = relative(output_dir / f"{SCAN_MODULE_NAME}.py")
        return scan_import(dots)

    def ini_import_statement() -> str:
        dots, package, module = relative(output_dir / f"{INI_MODULE_NAME}.py")
        return ini_import(dots)

    def grpc_server_import(names: str) -> str:
        dots, package, module = relative(output_dir / f"{GRPC_SERVER_MODULE_NAME}.py")
        return f"from {dots}{module} import {names}"

    def root_module_import(stem: str, alias: str) -> ModuleImport:
        depth = len(caller_dir.relative_to(output_dir).parts)
        return ModuleImport(f"from {'.' * (depth + 1)} import {stem} as {alias}", alias)

    def root_names_import(stem: str, names: str) -> str:
        depth = len(caller_dir.relative_to(output_dir).parts)
        return f"from {'.' * (depth + 1)}{stem} import {names}"

    return ImportResolver(
        function_import,
        module_import,
        type_import,
        node_import,
        error_import,
        package_spec,
        package_modules,
        root_module_import,
        beside_vi,
        shown,
        names_import,
        copies.register if copies is not None else None,
        taken,
        own_function_import,
        module_key if module_key is not None else caller_key,
        notifier_import,
        live_io_import,
        panels_import,
        variant_import,
        grpc_server_import,
        scan_import_statement,
        ini_import_statement,
        root_names_import,
    )


def _type_definition_scope(graph: InMemoryVIGraph, key: str) -> str:
    """The node whose dependencies the types named in a class's or typedef's
    definition are found among: a typedef's own, and a class's private data
    control's (the class itself depends on its parent and its methods)."""
    if graph.is_class(key):
        return graph.class_private_data_key(key) or key
    return key


# ---------------------------------------------------------------------------
# Polymorphic module generation
# ---------------------------------------------------------------------------


def _write_support_module(
    package_root: Path, imported: str, name: str, source: str
) -> None:
    """Write the module ``name`` at the package root when a generated module
    contains the import text ``imported``."""
    if any(
        imported in module.read_text(encoding="utf-8")
        for module in sorted(package_root.rglob("*.py"))
    ):
        (package_root / f"{name}.py").write_text(source, encoding="utf-8")


def _write_notifiers_module(package_root: Path) -> None:
    """Write ``notifiers.py`` at the package root when a generated module imports
    ``Notifier`` from it."""
    _write_support_module(
        package_root,
        f"{NOTIFIERS_MODULE_NAME} import {NOTIFIER_NAME}",
        NOTIFIERS_MODULE_NAME,
        NOTIFIERS_MODULE_SOURCE,
    )


def _write_user_events_module(package_root: Path) -> None:
    """Write ``user_events.py`` at the package root when a generated module imports
    ``UserEvent`` from it."""
    _write_support_module(
        package_root,
        f"{USER_EVENTS_MODULE_NAME} import {USER_EVENT_CLASS}",
        USER_EVENTS_MODULE_NAME,
        USER_EVENTS_MODULE_SOURCE,
    )


def _write_grpc_server_module(package_root: Path) -> None:
    """Write ``grpc_server.py`` at the package root when a generated module imports
    from it."""
    _write_support_module(
        package_root,
        f".{GRPC_SERVER_MODULE_NAME} import",
        GRPC_SERVER_MODULE_NAME,
        GRPC_SERVER_MODULE_SOURCE,
    )


def _write_panels_module(package_root: Path) -> None:
    """Write ``panels.py`` at the package root when a generated module imports
    from it."""
    _write_support_module(
        package_root,
        f".{PANELS_MODULE_NAME} import",
        PANELS_MODULE_NAME,
        PANELS_MODULE_SOURCE,
    )


def _write_live_io_module(package_root: Path) -> None:
    """Write ``live_io.py`` at the package root when a generated module imports
    ``LiveIO`` from it: ``panels.py`` does (``PanelIO`` is a ``LiveIO``), so every
    package that has ``panels.py`` has it, written after ``panels.py``."""
    _write_support_module(
        package_root,
        f"{LIVE_IO_MODULE_NAME} import {LIVE_IO_NAME}",
        LIVE_IO_MODULE_NAME,
        LIVE_IO_MODULE_SOURCE,
    )


def _write_errors_module(package_root: Path) -> None:
    """Write ``errors.py`` at the package root when a generated module imports
    ``LabVIEWError`` from it."""
    _write_support_module(
        package_root,
        f"import {LABVIEW_ERROR_NAME}",
        ERRORS_MODULE_NAME,
        ERRORS_MODULE_SOURCE,
    )


def _write_scan_module(package_root: Path) -> None:
    """Write ``scan.py`` at the package root when a generated module imports from
    it."""
    _write_support_module(
        package_root,
        f".{SCAN_MODULE_NAME} import {SCAN_FUNCTION_NAME}",
        SCAN_MODULE_NAME,
        SCAN_MODULE_SOURCE,
    )


def _write_local_time_module(package_root: Path) -> None:
    """Write ``local_time.py`` at the package root when a generated module imports
    from it (``scan.py`` does for a time in local time, so it is written after it)."""
    _write_support_module(
        package_root,
        f".{LOCAL_TIME_MODULE_NAME} import",
        LOCAL_TIME_MODULE_NAME,
        LOCAL_TIME_MODULE_SOURCE,
    )


def _write_ini_module(package_root: Path) -> None:
    """Write ``ini.py`` at the package root when a generated module imports from
    it."""
    _write_support_module(
        package_root,
        f".{INI_MODULE_NAME} import {INI_CLASS_NAME}",
        INI_MODULE_NAME,
        INI_MODULE_SOURCE,
    )


def _write_classes_module(
    package_root: Path, graph: InMemoryVIGraph, layout: ModuleLayout
) -> None:
    """Write ``lv_classes.py`` at the package root when the package has a class or a
    generated module imports from it: the dict of the classes of the package by
    their qualified names."""

    def module_of(key: str) -> str | None:
        place = layout.places.get(key)
        if place is None:
            return None
        return ".".join([*place.packages, place.module])

    classes = package_class_entries(graph, module_of)
    if classes or any(
        imports_classes(module.read_text(encoding="utf-8"))
        for module in sorted(package_root.rglob("*.py"))
    ):
        (package_root / f"{CLASSES_MODULE_NAME}.py").write_text(
            build_classes_module(classes), encoding="utf-8"
        )


def _write_variants_module(package_root: Path) -> None:
    """Write ``variants.py`` at the package root when a generated module imports
    from it."""
    _write_support_module(
        package_root,
        f".{VARIANTS_MODULE_NAME} import",
        VARIANTS_MODULE_NAME,
        VARIANTS_MODULE_SOURCE,
    )


def _warn_unimportable_paths(package_root: Path) -> None:
    """Warn once when a written module is at a path Python cannot import on this
    machine (a path over 260 characters while Windows long paths are off)."""
    longest = too_long_to_import(sorted(package_root.rglob("*.py")))
    if longest:
        path = display_path(longest[0])
        print(
            f"warning: {len(longest)} generated modules are at paths over "
            f"Windows' 260-character limit (the longest is {len(str(path))} "
            f"characters: {path}). Python cannot import them from a normal "
            "path: enable Windows long paths, or generate into a shorter "
            "output folder.",
            file=sys.stderr,
        )


def _write_module_files(
    module_path: Path, code: str, data_files: dict[str, bytes], copies: ModuleCopies
) -> None:
    """Write a generated module: the data files it reads at run time first, so a
    module is never written without them, then its code; then keep the files it
    named beside its VIs (``ModuleCopies.commit``)."""
    _write_data_files(module_path.parent, data_files)
    module_path.write_text(code, encoding="utf-8")
    copies.commit()


def _write_data_files(folder: Path, data_files: dict[str, bytes]) -> None:
    """Write the files a generated module reads at run time, each at its path from
    the module's folder."""
    for name, content in data_files.items():
        target = Path(os.path.normpath(folder / name))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)


def _report_gaps(
    vi_gaps: list[Gap], all_gaps: list[Gap], graph: InMemoryVIGraph
) -> None:
    """Put every gap of a VI that was written on the VI's node (which announces
    its warning), and keep them."""
    if graph.run_settings.gaps_are_problems:
        for gap in vi_gaps:
            graph.record_problem(gap.vi, gap_problem(gap, graph))
    all_gaps.extend(vi_gaps)


def _record_failure(graph: InMemoryVIGraph, vi_name: str, exc: Exception) -> None:
    """Record that generating ``vi_name`` failed with ``exc``; an lvkit error also
    prints its traceback, the same in every command."""
    problem = problem_for_exception(
        graph.key_label(vi_name), ProblemStage.GENERATE, exc, vi_name
    )
    graph.record_problem(vi_name, problem)
    if problem.kind is ProblemKind.LVKIT_ERROR:
        traceback.print_exception(exc)


def _write_map(
    graph: InMemoryVIGraph,
    vi_name: str,
    module_path: Path,
    build: SourceMapBuild,
) -> None:
    """Write the source map of the module at ``module_path`` (already written).
    A failure is the VI's problem and leaves no map; the module stays."""
    try:
        write_source_map(
            module_path,
            graph.get_vi_source_path(vi_name),
            graph.key_label(vi_name),
            build,
        )
    except Exception as e:  # noqa: BLE001 — a map failure never removes the module
        _record_failure(graph, vi_name, e)
        print(f"         -> source map FAILED: {e}")


# What happened to a VI with no module, by the kind of its generate problem.
_FAILURE_PHRASES = {
    ProblemKind.UNWRITABLE: "could not be written",
    ProblemKind.LVKIT_ERROR: "failed with an lvkit error",
    ProblemKind.UNREADABLE: "could not be read",
    ProblemKind.ENVIRONMENT: "failed on an environment problem",
}


def run_stopped(report: RunReport, fail_fast_stop: bool) -> bool:
    """The run stopped: ``--fail-fast`` ended it, or a VI has no place in the
    package (it could not be written)."""
    return fail_fast_stop or any(
        p.kind is ProblemKind.UNWRITABLE for p in report.problems
    )


def summary_line(report: RunReport, stopped: bool, generated: int) -> str:
    """The closing line of ``generate``, read from the run's report (the same one
    the problem summary is): its outcome, how many VIs were generated, and the
    VIs each kind of failure left with no module, the gaps and any other
    problem."""
    outcome = report.outcome(stopped)
    if outcome is Outcome.COMPLETE:
        return f"Complete: {generated} VIs generated, no gaps"
    parts = [f"{generated} VIs generated"]
    counted = 0
    for kind, phrase in _FAILURE_PHRASES.items():
        failed = [
            p
            for p in report.problems
            if p.kind is kind and p.stage is ProblemStage.GENERATE
        ]
        if failed:
            parts.append(f"{len({p.vi for p in failed})} VI(s) {phrase}")
            counted += len(failed)
    gaps = [p for p in report.problems if p.kind is ProblemKind.GAP]
    if gaps:
        parts.append(f"{len({p.vi for p in gaps})} with gaps ({len(gaps)} gaps)")
    others = len(report.problems) - counted - len(gaps)
    if others:
        parts.append(f"{others} other problem(s)")
    return f"{outcome.value}: {', '.join(parts)} — see warnings"


def _is_type_checking_block(node: ast.stmt) -> bool:
    """Whether ``node`` is ``if TYPE_CHECKING:``."""
    return (
        isinstance(node, ast.If)
        and isinstance(node.test, ast.Name)
        and node.test.id == "TYPE_CHECKING"
    )


def _generate_polymorphic_module(
    wrapper_name: str,
    variants: list[str],
    graph: InMemoryVIGraph,
    vilib_resolver: VILibResolver | None,
    package_name: str,
    output_dir: Path,
    vi_paths: dict[str, Path],
    layout: ModuleLayout,
    data_files: dict[str, bytes] | None = None,
    package_modules: PackageModules | None = None,
    gaps: list[Gap] | None = None,
    copies: ModuleCopies | None = None,
    function_names: Mapping[str, str] | None = None,
    description: str | None = None,
    instance_functions: InstanceFunctions | None = None,
    source_map: SourceMapBuild | None = None,
) -> str:
    """The module of the polymorphic VI ``wrapper_name``: the functions of its
    ``variants``, each called directly by the calls that record it. Data files
    the variants read at run time are added to ``data_files``, the files they
    name beside them to ``copies``, and the gaps found in the variants to
    ``gaps``. A module of other functions (the saved copies of a ``.vim``,
    ``instance_functions.py``) names each by ``function_names`` (its key to its
    name) and is described by ``description``. When ``source_map`` is a list, the
    spans of the module's statements are added to it; an origin from a variant
    other than ``wrapper_name`` names that VI."""
    # repr() makes the VI path a valid string literal whatever it contains
    # (a Windows path holds backslashes).
    shown = layout.display_path(wrapper_name)
    names = function_names or {}
    lines = [
        repr(description or f"The variants of the polymorphic VI {shown}."),
        "from __future__ import annotations",
        "",
    ]
    # The header's imports end here; the variants' own imports go in at it.
    header_end = 2

    # Generate each variant
    variant_funcs: list[str] = []
    # Imports a variant body needs (e.g. the runtime helper for Index Array).
    # The variant bodies below drop their own import lines; collect them here so
    # the shared module header carries every one a variant references.
    _header = {ln for ln in lines if ln.startswith(("import ", "from "))}
    variant_imports: set[str] = set()
    variant_annotation_imports: set[str] = set()

    # One module holds every variant: their imports are spelled against one set
    # of the module's names, which starts with every function it defines.
    def function_of(variant_name: str) -> str:
        return names.get(variant_name) or to_function_name(Path(variant_name).name)

    module_names = {function_of(name) for name in variants}
    spellings: dict[str, str] = {}
    # Their module-level code (helpers, ctypes declarations, globals) is named
    # against one another, and each statement goes into the module once.
    shared = ModuleParts(module_stem=to_function_name(Path(wrapper_name).name))
    kept: list[ast.stmt] = []
    written: set[str] = set()
    for variant_name in variants:
        # build_module names the variant function from its DISPLAY name
        # (basename), or the name this module gives it.
        func_name = function_of(variant_name)
        vi_context = graph.get_vi_context(variant_name)
        if variant_name in names:
            vi_context = vi_context.model_copy(update={"name": func_name})
        variant_funcs.append(func_name)

        import_resolver = create_import_resolver(
            package_name,
            output_dir,
            vi_paths,
            vi_paths[wrapper_name],
            caller_key=variant_name,
            graph=graph,
            vilib_resolver=vilib_resolver,
            package_modules=package_modules,
            layout=layout,
            copies=copies,
            module_names=module_names,
            spellings=spellings,
            module_key=wrapper_name,
            instance_functions=instance_functions,
        )
        variant_spans = SourceMapBuild() if source_map is not None else None
        code = build_module(
            vi_context,
            vi_name=variant_name,
            import_resolver=import_resolver,
            graph=graph,
            data_files=data_files,
            gaps=gaps,
            shared=shared,
            share_types=False,
            source_map=variant_spans,
        )
        # Take the function and result class; collect imports the body needs
        # into the shared header rather than dropping them.
        tree = ast.parse(code)
        if source_map is not None and variant_spans is not None:
            if variant_spans.error is not None:
                source_map.error = source_map.error or variant_spans.error
            else:
                _attach_origins(
                    tree,
                    variant_spans.spans,
                    None
                    if variant_name == wrapper_name
                    else graph.key_label(variant_name),
                )
        for index, node in enumerate(tree.body):
            if index == 0 and ast.get_docstring(tree) is not None:
                continue  # the variant module's docstring
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imp = ast.unparse(node)
                if imp not in _header:
                    variant_imports.add(imp)
            elif _is_type_checking_block(node):
                assert isinstance(node, ast.If)
                variant_annotation_imports.update(
                    ast.unparse(stmt) for stmt in node.body
                )
            else:
                # Everything else the variant's module defines, in order: its
                # result class, its function, and any module-level state or
                # helpers (a stored-state global, Call Library Function code).
                text = ast.unparse(node)
                if text not in written:
                    written.add(text)
                    kept.append(node)

    # A variant that calls a SIBLING variant emits an import for it as a
    # separate module — but siblings are DEFINED inline in this same module, and
    # no standalone module for them exists (ModuleNotFoundError). Drop any import
    # whose bound name is one of this module's own variant functions.
    _inline = set(variant_funcs)

    def _imports_inline_sibling(imp: str) -> bool:
        try:
            node = ast.parse(imp).body[0]
        except (SyntaxError, IndexError):
            return False
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            return False
        return any((a.asname or a.name) in _inline for a in node.names)

    variant_imports = {i for i in variant_imports if not _imports_inline_sibling(i)}

    # Hoist any imports the variant bodies referenced into the shared header
    # (after `from __future__`, before the blank line separating header/body).
    # The annotation block carries its own `TYPE_CHECKING` import, which each
    # variant's module also had: it is written once.
    annotation_block = (
        [ast.unparse(s) for s in build_type_checking_block(variant_annotation_imports)]
        if variant_annotation_imports
        else []
    )
    variant_imports -= set(annotation_block)
    lines[header_end:header_end] = annotation_block + sorted(variant_imports)

    module = ast.parse("\n".join(lines))
    module.body.extend(kept)
    module = merge_variants_imports(
        remove_unused_imports(remove_duplicate_imports(module))
    )
    module = share_type_constants(module)
    ast.fix_missing_locations(module)
    source = ast.unparse(module) + "\n"
    if source_map is not None and source_map.error is None:
        source_map.read(module, source, shown)
    return source


def _attach_origins(tree: ast.Module, spans: list[SourceSpan], vi: str | None) -> None:
    """Put on each statement of ``tree`` (the parsed text a span list was read
    from) the origin of the span that covers its lines, naming ``vi`` when the
    statements belong to a VI other than the module's own."""
    by_lines = {
        (node.lineno, node.end_lineno): node
        for node in ast.walk(tree)
        if isinstance(node, ast.stmt)
    }
    for span in spans:
        statement = by_lines[(span.line, span.end_line)]
        origin = span.origin if vi is None else replace(span.origin, vi=vi)
        setattr(statement, "_lvkit_origin", origin)


# ---------------------------------------------------------------------------
# Main public API
# ---------------------------------------------------------------------------


def generate_python(
    input_path: Path | str,
    output_dir: Path | str,
    mode: LoadMode = LoadMode.FULL,
    vilib_root: Folders = None,
    userlib_root: Folders = None,
    instrlib_root: Folders = None,
    search_path: SearchEntries = None,
    run: RunProblems | None = None,
    panel: bool = False,
    source_map: bool = False,
) -> dict:
    """Generate Python from VI files.

    Args:
        input_path: Path to .vi, .lvlib, .lvclass, or directory
        output_dir: Output directory for generated Python
        mode: dependency depth (``LoadMode``). Codegen defaults to ``FULL`` (the
            whole SubVI/class-method tree); ``NONE`` generates this VI only.
        vilib_root: Path to LabVIEW vi.lib on disk for <vilib> resolution
        userlib_root: Path to LabVIEW user.lib on disk for <userlib> resolution
        instrlib_root: Path to LabVIEW instr.lib on disk for <instrlib> resolution
        run: The run's problems (``run_report.py``). Each gap and each VI
            that cannot be written is recorded on its VI's node and collected in
            it; with ``fail_fast`` on, the run ends at the first problem.
        panel: also write each VI's NiceGUI front panel next to its module
            (``lvkit.panel``); a control it has no widget for is a gap.
        source_map: Write a .py.map.json beside each module of block-diagram code.

    Returns:
        Summary dict with keys: vilib, ast, error, failed counts,
        ``stopped`` (the run stopped: a fail-fast stop, or a VI the package has
        no place for) and ``gaps``, the list of ``Gap`` records.
        ``output_dir``, ``vi_paths`` and ``generated`` are in the form the
        caller gave ``output_dir``. On Windows with long paths off, open a file
        deeper than 260 characters through ``lvkit.long_paths.extended_length``.
    """
    input_path = Path(input_path)
    output_dir_root = Path(output_dir)
    run = run or RunProblems(RunSettings(echo=True, root=project_root(input_path)))

    # The package, named after the input file, inside the output directory.
    vi_folder_name = package_root_name(input_path.stem)

    output_dir_given = output_dir_root / vi_folder_name
    output_dir_resolved = extended_length(output_dir_given)

    # Clean output directory
    if output_dir_resolved.exists():
        shutil.rmtree(output_dir_resolved)
    output_dir_resolved.mkdir(parents=True, exist_ok=True)

    print(f"Loading: {input_path}")

    graph = run.new_graph()
    if vilib_root or userlib_root or instrlib_root or search_path:
        graph.set_library_roots(
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
        )
    graph.set_catalog_stop(True)
    graph.set_generating(True)

    # Detect input type and load appropriately
    if input_path.suffix.lower() == ".lvclass":
        graph.load_lvclass(
            str(input_path),
            mode,
        )
    elif input_path.suffix.lower() == ".lvlib":
        graph.load_lvlib(
            str(input_path),
            mode,
        )
    elif input_path.suffix.lower() == ".ctl":
        graph.load_typedef(input_path)
    elif input_path.suffix.lower() == ".llb":
        graph.load_llb(
            str(input_path),
            mode,
        )
    elif input_path.is_dir():
        graph.load_directory(
            str(input_path),
            mode,
        )
    else:
        graph.load_vi(
            str(input_path),
            mode,
        )

    # Every command that parses a VI warms the index — generate parses the whole
    # hierarchy into `graph`, so upsert each loaded VI's facts (best-effort).
    from lvkit.index.build import warm_all_loaded

    warm_all_loaded(graph)

    vilib_resolver = graph.vilib_catalog
    catalog_gives_python = graph.catalog_gives_python

    # A library only scopes its members: it has no module, and nothing imports it.
    # Where the catalog gives Python for a VI, what only it calls is no part of
    # the output, except a VI the user asked for by naming its folder or file.
    reached = graph.keys_reached_without_entering(
        catalog_gives_python, graph.keys_loaded_from(input_path)
    )
    # A class's private-data control is written as the class itself (its
    # fields are the class's): it has no module of its own.
    conversion_order = graph.get_conversion_order()
    private_data = {
        control
        for key in conversion_order
        if graph.is_class(key) and (control := graph.class_private_data_key(key))
    }
    order = [
        key
        for key in conversion_order
        if graph.node_type(key) in _MODULE_NODE_TYPES
        and key in reached
        and key not in private_data
    ]
    print(f"\nConversion order ({len(order)} VIs):")

    # The VIs a class lists are methods of its one Python class, in the module of
    # the class file: they have no module of their own.
    class_of_member: dict[str, str] = {
        member: class_key
        for class_key in order
        if graph.node_type(class_key) is NodeType.CLASS and not graph.is_stub(class_key)
        for member in graph.class_member_keys(class_key)
    }

    # Identify polymorphic groups (from VI metadata, not heuristics). A group
    # whose polymorphic VI a class lists has no wrapper module: its variants are
    # members, or modules of their own.
    poly_groups = {
        wrapper: variants
        for wrapper, variants in graph.get_polymorphic_groups().items()
        if wrapper not in class_of_member
    }

    # A variant the catalog gives a module for (a full implementation) is that
    # module; every other variant (its own diagram, or a catalog inline template)
    # has no module of its own: a diagram is written in its wrapper's module, if
    # at all, and a template at its call sites.
    poly_variants: set[str] = {
        v
        for variants in poly_groups.values()
        for v in variants
        if not vilib_resolver.has_implementation(graph.recorded_path(v))
    }
    # The variants that get code are the ones the VIs written from their diagrams
    # use, which includes the variants those variants use.
    poly_groups = variants_to_generate(
        graph,
        vilib_resolver,
        poly_groups,
        written={
            key
            for key in order
            if graph.node_type(key) is NodeType.VI
            and not graph.is_stub(key)
            and not catalog_gives_python(key)
            and key not in poly_variants
            and key not in poly_groups
        },
    )

    # A copy of a malleable or Express VI saved in its caller's file is a function
    # of the module of its VI (``instance_functions.py``): it has no module of its
    # own.
    instance_keys = frozenset(
        key for key in order if graph.instance_holder(key) is not None
    )

    # Every module lives at the project-relative path of its file.
    layout = ModuleLayout(
        graph,
        order,
        project_root(input_path),
        shared=frozenset(poly_variants) | frozenset(class_of_member) | instance_keys,
        reserved=[
            ERRORS_MODULE_NAME,
            VARIANTS_MODULE_NAME,
            CLASSES_MODULE_NAME,
            NOTIFIERS_MODULE_NAME,
            USER_EVENTS_MODULE_NAME,
            LIVE_IO_MODULE_NAME,
            GRPC_SERVER_MODULE_NAME,
            PANELS_MODULE_NAME,
            SCAN_MODULE_NAME,
            INI_MODULE_NAME,
            LOCAL_TIME_MODULE_NAME,
        ],
    )
    package_modules = PackageModules.from_graph(
        graph,
        order,
        reserved={
            *layout.root_names,
            ERRORS_MODULE_NAME,
            VARIANTS_MODULE_NAME,
            CLASSES_MODULE_NAME,
            NOTIFIERS_MODULE_NAME,
            USER_EVENTS_MODULE_NAME,
            LIVE_IO_MODULE_NAME,
            GRPC_SERVER_MODULE_NAME,
            PANELS_MODULE_NAME,
            SCAN_MODULE_NAME,
            INI_MODULE_NAME,
            LOCAL_TIME_MODULE_NAME,
        },
    )
    homes = instance_homes(graph, instance_keys, lambda vim: vim in layout.places)
    for home in homes:
        if home.place_path is not None:
            layout.places[home.key] = layout.place_of_name(home.place_path)
        elif home.file_name is not None:
            layout.place_beside(home.key, list(home.copies), home.file_name)
    copies = PackageCopies(graph, layout, output_dir_resolved)
    vi_paths: dict[str, Path] = {
        key: output_dir_resolved.joinpath(*place.packages) / f"{place.module}.py"
        for key, place in layout.places.items()
    }

    # A method's module is its class's
    for member, class_key in class_of_member.items():
        if class_key in vi_paths:
            vi_paths[member] = vi_paths[class_key]

    # Redirect polymorphic variant paths to their wrapper's path
    for wrapper_name, variants in poly_groups.items():
        wrapper_path = vi_paths.get(wrapper_name)
        if wrapper_path:
            for variant_name in variants:
                vi_paths[variant_name] = wrapper_path

    for home in homes:
        for copy in home.copies:
            vi_paths[copy] = vi_paths[home.key]

    def trial(copy: str, function_name: str) -> TrialBody:
        """The body of the function written from the saved copy ``copy`` under
        ``function_name``, and what holds state in it (see ``InstanceFunctions``).
        A copy that cannot be built has a body of its own: the module that writes
        it reports why."""
        home = instance_functions.home_of(copy)
        assert home is not None
        parts = ModuleParts(module_stem=function_name)
        resolver = create_import_resolver(
            vi_folder_name,
            output_dir_resolved,
            vi_paths,
            vi_paths[home.key],
            caller_key=copy,
            graph=graph,
            vilib_resolver=vilib_resolver,
            defined_names=[function_name],
            package_modules=package_modules,
            layout=layout,
            module_key=home.key,
            instance_functions=instance_functions,
        )
        context = graph.get_vi_context(copy).model_copy(
            update={"name": function_name}
        )
        try:
            code = build_module(
                context,
                vi_name=copy,
                import_resolver=resolver,
                graph=graph,
                data_files={},
                gaps=[],
                shared=parts,
                share_types=False,
            )
        except Exception:  # noqa: BLE001 — the module that writes the copy reports it
            return f"<not built: {copy}>", ()
        body = normalised_body(code, function_name, [graph.key_label(copy)])
        return body, tuple(sorted(set(parts.state_holders.values())))

    instance_functions = InstanceFunctions(graph, homes, layout.display_path, trial)
    # The VI of a ``.vim`` module whose own source is written too: one a call
    # runs as itself (its copy could not be read) or the run was asked for.
    asked_for = graph.keys_loaded_from(input_path)
    sources_written = {
        home.key
        for home in homes
        if home.file_name is None
        and home.key in (called_as_files(graph, order) | asked_for)
    }
    vim_homes = {home.key: home for home in homes if home.file_name is None}

    def write_instance_module(home: InstanceHome) -> None:
        """Generate and write the module of ``home``: the functions of its saved
        copies, and the ``.vim``'s own source when it is called as itself."""
        module_path = vi_paths[home.key]
        current_gaps = GapLog(graph)
        code = ""
        try:
            _ensure_packages(module_path, output_dir_resolved)
            functions = instance_functions.functions(home)
            for function in functions:
                sites = instance_functions.call_sites(function)
                if function.state and len(sites) > 1:
                    graph.record_problem(
                        home.key,
                        state_problem(
                            graph,
                            home.key,
                            graph.vi_display_name(home.key)
                            if home.file_name is None
                            else home.file_name,
                            function,
                            sites,
                        ),
                    )
            members = [function.key for function in functions]
            names = {function.key: function.name for function in functions}
            if home.key in sources_written:
                used = set(names.values())
                names[home.key] = (
                    numbered_name(home.function, lambda n: n in used)
                    if home.function in used
                    else home.function
                )
                members.append(home.key)
            holder = graph.holding_file(home.copies[0]) or home.key
            what = (
                graph.vi_display_name(home.key)
                if home.file_name is None
                else home.file_name
            )
            data_files: dict[str, bytes] = {}
            module_copies = copies.module()
            spans = SourceMapBuild() if source_map else None
            code = _generate_polymorphic_module(
                home.key,
                members,
                graph,
                vilib_resolver,
                vi_folder_name,
                output_dir_resolved,
                vi_paths,
                layout,
                data_files=data_files,
                package_modules=package_modules,
                copies=module_copies,
                gaps=current_gaps,
                function_names=names,
                description=(
                    f"The functions of the copies of {what} saved in "
                    + (
                        f"{layout.display_path(holder)}."
                        if home.place_path is None and home.file_name is not None
                        else "its callers' files, one for each different copy."
                    )
                ),
                instance_functions=instance_functions,
                source_map=spans,
            )
            ast.parse(code)
            _write_module_files(module_path, code, data_files, module_copies)
            if spans is not None:
                _write_map(graph, home.key, module_path, spans)
            _report_gaps(current_gaps, all_gaps, graph)
            print(
                f"         -> saved copies: {module_path.name}"
                f" ({len(names)} functions)"
            )
            generated.append((home.key, module_path, "ast"))
        except SyntaxError as e:
            _write_syntax_error(module_path, code, e, home.key, generated, graph)
        except Exception as e:  # noqa: BLE001 — per-module; keep generating the rest
            _record_failure(graph, home.key, e)
            print(f"         -> FAILED: {e}")
            generated.append((home.key, None, "failed"))

    generated: list[tuple[str, Path | None, str]] = []
    all_gaps: list[Gap] = []
    fail_fast_stop = False
    current = ""  # the key of the VI being generated, for a fail-fast stop

    try:
        for i, vi_name in enumerate(order, 1):
            current = vi_name
            if vi_name in class_of_member:
                print(f"  [{i}/{len(order)}] {graph.key_label(vi_name)}")
                print("         -> (method of its class)")
                continue

            if vi_name in instance_keys:
                print(f"  [{i}/{len(order)}] {graph.key_label(vi_name)}")
                print("         -> (a function in the module of its VI)")
                continue

            # Skip variants - they'll be generated with their wrapper
            if vi_name in poly_variants:
                print(f"  [{i}/{len(order)}] {graph.key_label(vi_name)}")
                print("         -> (in the module of its polymorphic VI)")
                continue

            is_stub = graph.is_stub(vi_name)
            # The catalog decides from the path the callers record, whether or
            # not the VI's file is loaded: a VI it gives Python for is generated
            # from that, never from its diagram.
            recorded = graph.recorded_path(vi_name)
            has_vilib = vilib_resolver.has_python(recorded)
            has_inline = has_vilib and vilib_resolver.has_inline(recorded)

            print(f"  [{i}/{len(order)}] {graph.key_label(vi_name)}")

            if has_inline or is_error_wire_vi(recorded, vilib_resolver):
                # Skip - inlined at call sites by AST builder
                print("         -> (inlined at call sites)")
                continue

            # A polymorphic wrapper with no variant to generate has no module
            if vi_name in poly_groups and not poly_groups[vi_name]:
                print("         -> (polymorphic, no variant to generate)")
                continue

            if vi_name in layout.unplaced:
                graph.record_problem(
                    vi_name,
                    Problem(
                        vi=graph.key_label(vi_name),
                        key=vi_name,
                        stage=ProblemStage.GENERATE,
                        kind=ProblemKind.UNWRITABLE,
                        reason=str(layout.unplaced[vi_name]),
                    ),
                )
                print(f"         -> FAILED: {layout.unplaced[vi_name]}")
                generated.append((vi_name, None, "failed"))
                continue

            # Only create directory structure when we're actually going to write a file
            output_path = vi_paths[vi_name]
            vi_gaps = GapLog(graph)
            _ensure_packages(output_path, output_dir_resolved)

            if has_vilib:
                # Generate vilib/openg implementation
                code = vilib_resolver.get_implementation(recorded) or ""
                output_path.write_text(code, encoding="utf-8")
                print(f"         -> vilib: {output_path.name}")
                generated.append((vi_name, output_path, "vilib"))

            elif is_stub:
                # Not found: nothing to write. Each call of it is a gap.
                print("         -> (not found: no module)")
                continue

            elif graph.is_class(vi_name) or graph.is_typedef(vi_name):
                try:
                    data_files: dict[str, bytes] = {}
                    module_copies = copies.module()
                    code = build_type_module(
                        graph,
                        vi_name,
                        create_import_resolver(
                            vi_folder_name,
                            output_dir_resolved,
                            vi_paths,
                            output_path,
                            caller_key=_type_definition_scope(graph, vi_name),
                            graph=graph,
                            vilib_resolver=vilib_resolver,
                            defined_names=[derive_python_name(Path(vi_name).name)],
                            package_modules=package_modules,
                            layout=layout,
                            copies=module_copies,
                            module_key=vi_name,
                            instance_functions=instance_functions,
                        ),
                        gaps=vi_gaps,
                        data_files=data_files,
                    )
                    ast.parse(code)
                    _write_module_files(output_path, code, data_files, module_copies)
                    _report_gaps(vi_gaps, all_gaps, graph)
                    print(f"         -> type: {output_path.name}")
                    generated.append((vi_name, output_path, "ast"))
                except Exception as e:  # noqa: BLE001 — per-type; keep generating remaining modules
                    _record_failure(graph, vi_name, e)
                    error_path = output_path.with_suffix(".error.py")
                    error_path.write_text(f"# ERROR: {e}", encoding="utf-8")
                    print(f"         -> FAILED: {e}")
                    generated.append((vi_name, error_path, "error"))

            elif vi_name in vim_homes:
                write_instance_module(vim_homes[vi_name])

            elif vi_name in poly_groups:
                # Generate polymorphic module with all variants
                # (all_inlined was checked above; only reach here if not all inlined)
                variants = poly_groups[vi_name]
                code = ""
                try:
                    data_files: dict[str, bytes] = {}
                    module_copies = copies.module()
                    spans = SourceMapBuild() if source_map else None
                    code = _generate_polymorphic_module(
                        vi_name,
                        variants,
                        graph,
                        vilib_resolver,
                        vi_folder_name,
                        output_dir_resolved,
                        vi_paths,
                        layout,
                        data_files=data_files,
                        package_modules=package_modules,
                        copies=module_copies,
                        gaps=vi_gaps,
                        instance_functions=instance_functions,
                        source_map=spans,
                    )
                    ast.parse(code)  # Validate syntax
                    _write_module_files(output_path, code, data_files, module_copies)
                    if spans is not None:
                        _write_map(graph, vi_name, output_path, spans)
                    _report_gaps(vi_gaps, all_gaps, graph)
                    print(
                        f"         -> polymorphic: {output_path.name}"
                        f" ({len(variants)} variants)"
                    )
                    generated.append((vi_name, output_path, "ast"))
                except SyntaxError as e:
                    _write_syntax_error(output_path, code, e, vi_name, generated, graph)
                except Exception as e:  # noqa: BLE001 — per-VI; keep generating remaining VIs
                    _record_failure(graph, vi_name, e)
                    print(f"         -> FAILED: {e}")
                    generated.append((vi_name, None, "failed"))

            else:
                # Use AST builder for regular VIs
                vi_context = graph.get_vi_context(vi_name)
                code = ""

                try:
                    module_copies = copies.module()
                    import_resolver = create_import_resolver(
                        vi_folder_name,
                        output_dir_resolved,
                        vi_paths,
                        output_path,
                        caller_key=vi_name,
                        graph=graph,
                        vilib_resolver=vilib_resolver,
                        package_modules=package_modules,
                        layout=layout,
                        copies=module_copies,
                        instance_functions=instance_functions,
                    )
                    data_files: dict[str, bytes] = {}
                    hooks: list[PanelHooks] = []
                    spans: SourceMapBuild | None = (
                        SourceMapBuild()
                        if source_map and not vi_context.properties.is_global_vi
                        else None
                    )
                    code = build_module(
                        vi_context,
                        vi_name,
                        import_resolver=import_resolver,
                        graph=graph,
                        data_files=data_files,
                        gaps=vi_gaps,
                        hooks_out=hooks,
                        source_map=spans,
                    )

                    # Validate syntax
                    ast.parse(code)
                    _write_module_files(output_path, code, data_files, module_copies)
                    if spans is not None:
                        _write_map(graph, vi_name, output_path, spans)
                    if panel and not vi_context.properties.is_global_vi:
                        write_panel(
                            graph,
                            vi_name,
                            vi_context,
                            hooks[0] if hooks else None,
                            to_function_name(vi_context.name),
                            output_path,
                            output_dir_resolved,
                            vi_gaps,
                        )
                    _report_gaps(vi_gaps, all_gaps, graph)
                    print(f"         -> AST: {output_path.name}")
                    generated.append((vi_name, output_path, "ast"))

                except SyntaxError as e:
                    _write_syntax_error(output_path, code, e, vi_name, generated, graph)

                except Exception as e:  # noqa: BLE001 — per-VI; keep generating remaining VIs
                    _record_failure(graph, vi_name, e)
                    error_path = output_path.with_suffix(".error.py")
                    error_path.write_text(f"# ERROR: {e}", encoding="utf-8")
                    print(f"         -> FAILED: {e}")
                    generated.append((vi_name, error_path, "error"))

        # The modules of the copies that have no file of their VI to join
        for home in homes:
            if home.file_name is not None:
                current = home.key
                write_instance_module(home)

        # Generate the modules of the polymorphic VIs
        # whose wrapper VI wasn't in the conversion order
        for wrapper_name, variants in poly_groups.items():
            if not variants:
                continue
            current = wrapper_name
            wrapper_path = vi_paths.get(wrapper_name)
            if not wrapper_path:
                place = layout.place_beside(wrapper_name, variants)
                wrapper_path = output_dir_resolved.joinpath(*place.packages) / (
                    f"{place.module}.py"
                )
                vi_paths[wrapper_name] = wrapper_path
            if not wrapper_path.exists():
                try:
                    _ensure_packages(wrapper_path, output_dir_resolved)
                    data_files: dict[str, bytes] = {}
                    module_copies = copies.module()
                    wrapper_gaps = GapLog(graph)
                    spans = SourceMapBuild() if source_map else None
                    code = _generate_polymorphic_module(
                        wrapper_name,
                        variants,
                        graph,
                        vilib_resolver,
                        vi_folder_name,
                        output_dir_resolved,
                        vi_paths,
                        layout,
                        data_files=data_files,
                        package_modules=package_modules,
                        copies=module_copies,
                        gaps=wrapper_gaps,
                        instance_functions=instance_functions,
                        source_map=spans,
                    )
                    ast.parse(code)
                    _write_module_files(wrapper_path, code, data_files, module_copies)
                    if spans is not None:
                        _write_map(graph, wrapper_name, wrapper_path, spans)
                    _report_gaps(wrapper_gaps, all_gaps, graph)
                    generated.append((wrapper_name, wrapper_path, "ast"))
                except Exception as e:  # noqa: BLE001 — per-wrapper; continue to next
                    _record_failure(graph, wrapper_name, e)
                    print(f"  [poly wrapper] FAILED for {wrapper_name}: {e}")
                    generated.append((wrapper_name, None, "failed"))

        # Generate minimal __init__.py (just makes it a package)
        init_path = output_dir_resolved / "__init__.py"
        if not init_path.exists():
            init_path.write_text('"""Generated package."""\n', encoding="utf-8")

    except RunStopped:
        print("Stopped at the first problem (--fail-fast): the output is incomplete.")
        generated.append((current, None, "failed"))
        fail_fast_stop = True

    # What every written module needs, whether the run ended or stopped: the
    # errors module, the shared modules and the files copied beside its VIs.
    _write_notifiers_module(output_dir_resolved)
    _write_user_events_module(output_dir_resolved)
    _write_grpc_server_module(output_dir_resolved)
    _write_panels_module(output_dir_resolved)
    _write_errors_module(output_dir_resolved)
    _write_variants_module(output_dir_resolved)
    _write_classes_module(output_dir_resolved, graph, layout)
    _write_scan_module(output_dir_resolved)
    _write_local_time_module(output_dir_resolved)
    _write_ini_module(output_dir_resolved)
    _write_live_io_module(output_dir_resolved)
    for written in package_modules.write(output_dir_resolved):
        print(f"\nGenerated shared module: {written.name}")
    package_modules.requirements.add_imported(output_dir_resolved)
    package_modules.requirements.write(output_dir_resolved)
    copies.write()
    # Two different files for one place stop generation, the package written
    # whole.
    copies.check()

    _warn_unimportable_paths(output_dir_resolved)
    print(f"\nOutput: {display_path(output_dir_resolved)}")

    vilib_count = sum(1 for _, _, s in generated if s == "vilib")
    ast_count = sum(1 for _, _, s in generated if s == "ast")
    error_count = sum(1 for _, _, s in generated if s == "error")
    failed_count = sum(1 for _, _, s in generated if s == "failed")

    print(f"  vilib: {vilib_count}")
    print(f"  ast:   {ast_count}")
    report = run.report()
    stopped = run_stopped(report, fail_fast_stop)
    print(summary_line(report, stopped, ast_count))

    if error_count > 0:
        store = find_project_store()
        if store:
            print(f"\n  To resolve errors, add mappings to {store}/")
            print(f"  See {store / 'README.md'} for file formats and instructions.")
            print(
                "  AI agent skills can add these automatically"
                " — run `lvkit setup` if not installed."
            )
        else:
            print("\n  To resolve errors:")
            print(
                "  - Run `lvkit setup` to install AI agent skills"
                " that resolve unknowns automatically."
            )
            print(
                "  - Or run `lvkit setup --no-skills` to create a"
                " .lvkit/ store for manual mappings."
            )

    return {
        "vilib": vilib_count,
        "ast": ast_count,
        "error": error_count,
        "failed": failed_count,
        "stopped": stopped,
        "gaps": all_gaps,
        "generated": [
            (
                name,
                None
                if path is None
                else _as_given(path, output_dir_resolved, output_dir_given),
                status,
            )
            for name, path, status in generated
        ],
        "output_dir": output_dir_given,
        "graph": graph,
        "vilib_resolver": vilib_resolver,
        "vi_paths": {
            key: _as_given(path, output_dir_resolved, output_dir_given)
            for key, path in vi_paths.items()
        },
        "layout": layout,
        "vi_folder_name": vi_folder_name,
    }
