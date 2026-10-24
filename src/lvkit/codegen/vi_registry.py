"""The module that lists the generated VIs, for the nodes that use VI references.

Open VI Reference finds a VI by the path it was loaded from or by its name at
run time, and Call By Reference and Start Asynchronous Call pass each argument
by the connector-pane index of the terminal it is wired to. ``_vi_registry.py``,
written at the root of the generated package, maps each generated VI's source
path and qualified name to its module and function, and each function to the
connector-pane index of every parameter and every result item (see
``lvkit.runtime.vi_server``). It lists modules, it does not import them: a VI is
imported when a reference to it is opened.
"""

from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from lvkit.graph import InMemoryVIGraph
from lvkit.graph.models import PrimitiveNode, VINode
from lvkit.graph.node_kinds import NodeType
from lvkit.parser.constants import NODE_CLASS_CALL_BY_REF

from .ast_utils import to_function_name
from .nodes.vi_server import OPEN_VI_REFERENCE_PRIM_ID

VI_REGISTRY_MODULE = "_vi_registry"

# The generation outcomes whose module defines the VI's function, and the one
# whose function takes its parameters and returns its results in connector-pane
# order.
_FUNCTION_MODULES = ("ast", "vilib", "stub")
_GENERATED_FROM_PANE = "ast"


@dataclass(frozen=True)
class RegisteredVI:
    """A generated VI: how Open VI Reference names it, where its function is, and
    the connector-pane index of each parameter and result item (None when the
    function was not generated from the VI's connector pane)."""

    names: tuple[str, ...]
    source_path: str | None
    module: str
    function: str
    inputs: tuple[int, ...] | None = None
    outputs: tuple[int, ...] | None = None


def uses_vi_references(graph: InMemoryVIGraph, keys: list[str]) -> bool:
    """True when some VI among ``keys`` opens a VI reference or calls through one."""
    return any(
        (isinstance(node, PrimitiveNode) and node.prim_id == OPEN_VI_REFERENCE_PRIM_ID)
        or (isinstance(node, VINode) and node.node_type == NODE_CLASS_CALL_BY_REF)
        for key in keys
        for node in graph.iter_nodes(key)
    )


def _pane_indices(terminals: list) -> tuple[int, ...]:
    """The connector-pane index of each terminal that is not an error cluster
    (an error is an exception, so it is no parameter and no result item) and is
    on the connector pane."""
    return tuple(
        t.index for t in terminals if not t.is_error_cluster and t.index is not None
    )


def registered_vis(
    graph: InMemoryVIGraph,
    output_dir: Path,
    generated: list[tuple[str, Path | None, str]],
    keys: list[str],
) -> list[RegisteredVI]:
    """The generated VIs among ``keys`` (the dependency nodes of the run), in a
    deterministic order."""
    found = []
    for key, path, status in generated:
        if (
            path is None
            or status not in _FUNCTION_MODULES
            or key not in keys
            or graph.node_type(key) != NodeType.VI
        ):
            continue
        name = graph.vi_display_name(key)
        metadata = graph._vi_metadata.get(key)  # noqa: SLF001
        chain = list(metadata.owning_libraries) if metadata else []
        source = graph.get_vi_source_path(key)
        from_pane = status == _GENERATED_FROM_PANE
        found.append(
            RegisteredVI(
                names=tuple(dict.fromkeys([name, ":".join([*chain, name])])),
                source_path=(
                    os.path.normcase(os.path.normpath(source)) if source else None
                ),
                module=".".join(path.relative_to(output_dir).with_suffix("").parts),
                function=to_function_name(name),
                inputs=_pane_indices(graph.get_inputs(key)) if from_pane else None,
                outputs=_pane_indices(graph.get_outputs(key)) if from_pane else None,
            )
        )
    return sorted(found, key=lambda vi: (vi.names, vi.source_path or ""))


def build_vi_registry(vis: list[RegisteredVI]) -> str:
    """The source of ``_vi_registry.py``. A name shared by two VIs does not name
    either: only their paths do."""
    shared = {
        name for name, n in Counter(n for vi in vis for n in vi.names).items() if n > 1
    }
    by_name = [(name, vi) for vi in vis for name in vi.names if name not in shared]
    by_path = [vi for vi in vis if vi.source_path is not None]
    laid_out = [vi for vi in vis if vi.inputs is not None and vi.outputs is not None]
    lines = [
        '"""The generated VIs the VI Server nodes use (written by lvkit)."""',
        "",
        "# Qualified VI name -> (module below this package, function).",
        "BY_NAME = {",
        *(f"    {name!r}: ({vi.module!r}, {vi.function!r})," for name, vi in by_name),
        "}",
        "",
        "# Source path of the VI -> (module below this package, function).",
        "BY_PATH = {",
        *(
            f"    {vi.source_path!r}: ({vi.module!r}, {vi.function!r}),"
            for vi in by_path
        ),
        "}",
        "",
        "# (module below this package, function) -> (connector-pane index of each",
        "# parameter, connector-pane index of each result item).",
        "LAYOUTS = {",
        *(
            f"    ({vi.module!r}, {vi.function!r}): ({vi.inputs!r}, {vi.outputs!r}),"
            for vi in laid_out
        ),
        "}",
        "",
    ]
    return "\n".join(lines)


def write_vi_registry(
    graph: InMemoryVIGraph,
    output_dir: Path,
    generated: list[tuple[str, Path | None, str]],
    keys: list[str],
) -> Path | None:
    """Write ``_vi_registry.py`` when some VI among ``keys`` uses VI references;
    return its path."""
    if not uses_vi_references(graph, keys):
        return None
    path = output_dir / f"{VI_REGISTRY_MODULE}.py"
    path.write_text(
        build_vi_registry(registered_vis(graph, output_dir, generated, keys)),
        encoding="utf-8",
    )
    return path
