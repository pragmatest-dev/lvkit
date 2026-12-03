"""Load ONE ``.ctl`` typedef into a fresh graph -- the single-control
counterpart of ``load_vi_by_path``."""

from __future__ import annotations

from pathlib import Path

from lvkit.library_folders import Folders, SearchEntries

from ..run_report import UnreadableVIError
from .core import InMemoryVIGraph


def load_ctl_by_path(
    path: Path | str,
    *,
    graph: InMemoryVIGraph | None = None,
    vilib_root: Folders = None,
    userlib_root: Folders = None,
    instrlib_root: Folders = None,
    search_path: SearchEntries = None,
    original_path: Path | str | None = None,
) -> tuple[InMemoryVIGraph, str]:
    """Load the ``.ctl`` at ``path`` into ``graph`` (a fresh one when None) and return
    ``(graph, ctl_key)`` -- the control's path key. The library roots are
    forwarded to ``set_library_roots`` when given. Raises ``FileNotFoundError``
    when the file is absent and ``UnreadableVIError`` (with what was recorded on
    the control's node) when it can't be read as a control. ``original_path`` names
    the control ``path`` is a copy of (a git version written to a temporary
    folder), as ``load_vi_by_path`` takes it: the control is read from ``path``
    but is the one at ``original_path``, which is its identity and the folder its
    recorded paths start from."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Control not found: {path}")
    if graph is None:
        graph = InMemoryVIGraph()
    if vilib_root or userlib_root or instrlib_root or search_path:
        graph.set_library_roots(
            vilib_root=vilib_root,
            userlib_root=userlib_root,
            instrlib_root=instrlib_root,
            search_path=search_path,
        )
    if original_path is None:
        key = graph.load_typedef(path)
    else:
        key = graph.load_typedef(Path(original_path), source=path)
    if graph.is_stub(key):
        recorded = graph.problems([key])
        reason = recorded[0].reason if recorded else "could not be read as a control"
        detail = recorded[0].detail if recorded else ()
        raise UnreadableVIError(reason, detail, path)
    return graph, key
